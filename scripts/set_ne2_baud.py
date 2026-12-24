#!/usr/bin/env python3
"""Set or query NE2 serial baud via AT+UART (does not touch TCP port / light protocol).

NE2 is a transparent bridge: one serial baud applies to every attached controller.
  - lfine:   9600 8N1
  - mvision: 19200 8N1  (typical for MLP-2470)

How to enter AT mode
--------------------
Classic (serial-side sequence; some firmwares also accept it on the TCP link):

  1. Send ``+++`` with no newline.
  2. Within 3 seconds send ``AT`` with no newline.
  3. Expect ``+OK`` (or ``+OK=AT enable``).
  4. Send AT commands ending in ``\\r\\n``.
  5. Exit with ``AT+EXAT\\r\\n``.

Network AT (only if previously enabled with ``AT+NETAT=1,NETAT``):

  Send ``NETAT+UART=...\\r\\n`` over the same TCP socket (no +++ needed).

Docs: ``docs/NE2-series-AT-Command-Set.md`` sections 1.2, 1.3, 1.10, 1.25.

Examples::

  python3 scripts/set_ne2_baud.py 19200          # mvision
  python3 scripts/set_ne2_baud.py 9600           # lfine
  python3 scripts/set_ne2_baud.py --query
  python3 scripts/set_ne2_baud.py 19200 --netat  # if network AT is enabled
"""

from __future__ import annotations

import argparse
import re
import socket
import sys
import time

DEFAULT_HOST = "192.168.3.7"
DEFAULT_PORT = 8886
DEFAULT_TIMEOUT_S = 2.0
ALLOWED_BAUDS = (9600, 19200)
# Doc example defaults for 8N1 framing / packing (AT+UART set).
_DEFAULT_UART_TAIL = (8, 1, 0, 1, 1024)

_OK_RE = re.compile(rb"\+OK(?:=([^\r\n]*))?", re.IGNORECASE)
_UART_FIELDS_RE = re.compile(
    rb"^(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*$"
)


def _recv_until_ok(sock: socket.socket, timeout_s: float) -> bytes:
    """Read until +OK / +OK=... or deadline. Returns accumulated bytes."""
    deadline = time.monotonic() + timeout_s
    buf = bytearray()
    while time.monotonic() < deadline:
        remaining = deadline - time.monotonic()
        sock.settimeout(max(remaining, 0.05))
        try:
            chunk = sock.recv(4096)
        except (TimeoutError, socket.timeout, BlockingIOError):
            if _OK_RE.search(buf):
                break
            continue
        if not chunk:
            break
        buf.extend(chunk)
        if _OK_RE.search(buf):
            # Allow a short drain for trailing CR/LF after +OK.
            sock.settimeout(0.05)
            try:
                extra = sock.recv(4096)
                if extra:
                    buf.extend(extra)
            except (TimeoutError, socket.timeout, BlockingIOError, OSError):
                pass
            break
    return bytes(buf)


def _require_ok(label: str, raw: bytes) -> str | None:
    match = _OK_RE.search(raw)
    if not match:
        text = raw.decode("ascii", errors="replace").strip() or repr(raw)
        raise RuntimeError(f"{label}: expected +OK, got: {text}")
    value = match.group(1)
    return value.decode("ascii", errors="replace") if value is not None else None


def _send(sock: socket.socket, data: bytes) -> None:
    sock.sendall(data)


def enter_at_mode(sock: socket.socket, timeout_s: float) -> None:
    """Classic +++ then AT (no newlines), per AT command set 1.2."""
    # Quiet period before +++ is recommended on many serial servers.
    time.sleep(1.0)
    _send(sock, b"+++")
    time.sleep(0.5)
    _send(sock, b"AT")
    raw = _recv_until_ok(sock, timeout_s)
    _require_ok("enter AT (+++ / AT)", raw)


def exit_at_mode(sock: socket.socket, timeout_s: float) -> None:
    _send(sock, b"AT+EXAT\r\n")
    raw = _recv_until_ok(sock, timeout_s)
    _require_ok("AT+EXAT", raw)


def at_command(
    sock: socket.socket,
    cmd: str,
    timeout_s: float,
    *,
    netat: bool,
) -> str | None:
    """Send one AT command; return optional +OK= payload (or None for bare +OK)."""
    if netat:
        if not cmd.upper().startswith("AT+"):
            raise ValueError(f"NETAT expects AT+... command, got {cmd!r}")
        wire = ("NETAT" + cmd[2:] + "\r\n").encode("ascii")
        label = f"NETAT{cmd[2:]}"
    else:
        wire = (cmd + "\r\n").encode("ascii")
        label = cmd
    _send(sock, wire)
    raw = _recv_until_ok(sock, timeout_s)
    return _require_ok(label, raw)


def parse_uart_payload(payload: str | None) -> tuple[int, int, int, int, int, int]:
    if payload is None:
        raise RuntimeError("AT+UART query returned +OK without parameters")
    match = _UART_FIELDS_RE.match(payload.encode("ascii", errors="replace").strip())
    if not match:
        raise RuntimeError(f"unrecognized AT+UART payload: {payload!r}")
    vals = tuple(int(g) for g in match.groups())
    if len(vals) != 6:
        raise RuntimeError(f"unrecognized AT+UART payload: {payload!r}")
    return vals[0], vals[1], vals[2], vals[3], vals[4], vals[5]


def format_uart(fields: tuple[int, int, int, int, int, int]) -> str:
    return ",".join(str(x) for x in fields)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Query or set NE2 serial baud via AT+UART. "
            "One baud for the whole bridge: use 19200 for mvision, 9600 for lfine."
        )
    )
    parser.add_argument(
        "baud",
        nargs="?",
        type=int,
        choices=ALLOWED_BAUDS,
        help="serial baud to set (9600 or 19200); omit with --query",
    )
    parser.add_argument(
        "--query",
        action="store_true",
        help="only query current AT+UART settings",
    )
    parser.add_argument(
        "--host",
        default=DEFAULT_HOST,
        help=f"NE2 host (default: {DEFAULT_HOST})",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"NE2 TCP port (default: {DEFAULT_PORT})",
    )
    parser.add_argument(
        "--timeout-s",
        type=float,
        default=DEFAULT_TIMEOUT_S,
        dest="timeout_s",
        help=f"socket / response timeout seconds (default: {DEFAULT_TIMEOUT_S})",
    )
    parser.add_argument(
        "--netat",
        action="store_true",
        help=(
            "use network AT (NETAT+UART...) instead of +++ / AT. "
            "Requires AT+NETAT=1,NETAT already enabled on the device"
        ),
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.query and args.baud is not None:
        print("Error: pass either --query or a baud, not both", file=sys.stderr)
        return 2
    if not args.query and args.baud is None:
        print("Error: pass a baud (9600|19200) or --query", file=sys.stderr)
        return 2

    print(
        "WARNING: NE2 serial baud is shared. "
        "mvision typically needs 19200; lfine needs 9600."
    )
    print(
        f"Connecting to {args.host}:{args.port} "
        f"(mode={'NETAT' if args.netat else 'classic +++/AT'})..."
    )

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.settimeout(args.timeout_s)
        sock.connect((args.host, args.port))
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

        if not args.netat:
            try:
                enter_at_mode(sock, args.timeout_s)
            except RuntimeError as exc:
                print(f"FAIL: {exc}", file=sys.stderr)
                print(
                    "Hint: classic AT entry is documented for the serial side. "
                    "If +++ over TCP fails, use the Ebyte config tool / web UI, "
                    "a serial console, or enable network AT then pass --netat.",
                    file=sys.stderr,
                )
                return 1

        try:
            payload = at_command(sock, "AT+UART", args.timeout_s, netat=args.netat)
            fields = parse_uart_payload(payload)
        except RuntimeError as exc:
            print(f"FAIL: query UART: {exc}", file=sys.stderr)
            if not args.netat:
                try:
                    exit_at_mode(sock, args.timeout_s)
                except RuntimeError:
                    pass
            return 1

        print(f"Current UART: {format_uart(fields)}  (baud={fields[0]})")

        if args.query:
            if not args.netat:
                exit_at_mode(sock, args.timeout_s)
            print("OK: query done")
            return 0

        new_fields = (args.baud, *fields[1:]) if len(fields) == 6 else (
            args.baud,
            *_DEFAULT_UART_TAIL,
        )
        if new_fields == fields:
            print(f"OK: already at baud {args.baud}")
            if not args.netat:
                exit_at_mode(sock, args.timeout_s)
            return 0

        set_cmd = f"AT+UART={format_uart(new_fields)}"
        try:
            at_command(sock, set_cmd, args.timeout_s, netat=args.netat)
        except RuntimeError as exc:
            print(f"FAIL: set UART: {exc}", file=sys.stderr)
            if not args.netat:
                try:
                    exit_at_mode(sock, args.timeout_s)
                except RuntimeError:
                    pass
            return 1

        # Re-query when possible (baud change may briefly disrupt the link).
        try:
            payload = at_command(sock, "AT+UART", args.timeout_s, netat=args.netat)
            verify = parse_uart_payload(payload)
            print(f"Updated UART: {format_uart(verify)}  (baud={verify[0]})")
            if verify[0] != args.baud:
                print(
                    f"FAIL: baud is {verify[0]}, expected {args.baud}",
                    file=sys.stderr,
                )
                return 1
        except RuntimeError as exc:
            print(f"WARN: set appeared OK but re-query failed: {exc}")

        if not args.netat:
            exit_at_mode(sock, args.timeout_s)

        print(f"OK: NE2 serial baud set to {args.baud} 8N1")
        return 0
    except OSError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    finally:
        try:
            sock.close()
        except OSError:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
