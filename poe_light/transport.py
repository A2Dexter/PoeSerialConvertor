"""TCP client for an NE2 transparent LAN-to-serial bridge.

Serial baud is configured on the NE2 (not here). lfine uses 9600 8N1.
This module only opens a TCP socket and transfers bytes.
"""

from __future__ import annotations

import socket
import time


class LightError(Exception):
    """Failure while talking to a light controller over the NE2."""


class TcpTransport:
    """Blocking TCP connection. Each read has its own ``timeout_s`` deadline."""

    def __init__(self, host: str, port: int, timeout_s: float = 0.5) -> None:
        self.host = host
        self.port = port
        self.timeout_s = float(timeout_s)
        self._sock: socket.socket | None = None

    @property
    def connected(self) -> bool:
        return self._sock is not None

    def connect(self) -> None:
        """Open a TCP connection. Closes any previous socket first."""
        self.close()
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.settimeout(self.timeout_s)
            sock.connect((self.host, self.port))
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError as exc:
            sock.close()
            raise LightError(
                f"connect to {self.host}:{self.port} failed: {exc}"
            ) from None
        self._sock = sock

    def close(self) -> None:
        sock = self._sock
        self._sock = None
        if sock is None:
            return
        try:
            sock.close()
        except OSError:
            pass

    def write_all(self, data: bytes) -> None:
        sock = self._require()
        try:
            sock.settimeout(self.timeout_s)
            sock.sendall(data)
        except OSError as exc:
            raise LightError(f"write failed: {exc}") from None

    def drain_rx(self) -> None:
        """Discard any bytes already sitting in the RX buffer."""
        sock = self._require()
        previous = sock.gettimeout()
        try:
            sock.setblocking(False)
            while True:
                try:
                    chunk = sock.recv(4096)
                except BlockingIOError:
                    return
                except OSError as exc:
                    if isinstance(exc, (TimeoutError, socket.timeout, BlockingIOError)):
                        return
                    raise LightError(f"drain failed: {exc}") from None
                if not chunk:
                    raise LightError("drain failed: connection closed")
        finally:
            sock.settimeout(previous if previous is not None else self.timeout_s)

    def read_exact(self, n: int, timeout_s: float | None = None) -> bytes:
        """Read exactly ``n`` bytes, or raise ``LightError`` when the deadline passes.

        A peer close before ``n`` bytes is also ``LightError`` (short read).
        """
        if isinstance(n, bool) or not isinstance(n, int) or n < 0:
            raise LightError(f"invalid read length: {n!r}")
        if n == 0:
            return b""
        sock = self._require()
        timeout = self.timeout_s if timeout_s is None else float(timeout_s)
        deadline = time.monotonic() + timeout
        buf = bytearray()
        while len(buf) < n:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise self._timeout(n, len(buf), timeout)
            sock.settimeout(remaining)
            try:
                chunk = sock.recv(n - len(buf))
            except OSError as exc:
                # settimeout(0) is non-blocking; a tiny remainder can surface
                # as BlockingIOError instead of TimeoutError.
                if isinstance(exc, (TimeoutError, socket.timeout, BlockingIOError)):
                    raise self._timeout(n, len(buf), timeout) from None
                raise LightError(f"read failed: {exc}") from None
            if not chunk:
                raise LightError(
                    f"short read: connection closed after {len(buf)} of {n} bytes"
                )
            buf.extend(chunk)
        return bytes(buf)

    def _timeout(self, n: int, got: int, timeout_s: float) -> LightError:
        return LightError(
            f"timeout after {timeout_s}s waiting for {n} bytes (got {got})"
        )

    def _require(self) -> socket.socket:
        if self._sock is None:
            raise LightError("not connected")
        return self._sock
