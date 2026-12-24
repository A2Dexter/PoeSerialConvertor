"""Shared interactive / one-shot / soak LED smoke test for NE2 + lfine poe_light."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from poe_light import Light

DEFAULT_HOST = "192.168.3.7"
DEFAULT_PORT = 8886
DEFAULT_TIMEOUT_S = 2.0
DEFAULT_CHANNEL = 1
DEFAULT_BRIGHTNESS = 50
DEFAULT_SOAK_S = 300.0
DEFAULT_REPEAT_CMD = 2
MAX_CONSECUTIVE_FAILS = 3

# NE2 serial baud is set on the converter, not by poe_light.
LFINE_NE2_BAUD = 9600


def _prompt_str(label: str, default: str) -> str:
    raw = input(f"{label} [{default}]: ").strip()
    return raw if raw else default


def _prompt_int(label: str, default: int) -> int:
    raw = input(f"{label} [{default}]: ").strip()
    if not raw:
        return default
    return int(raw)


def _prompt_float(label: str, default: float) -> float:
    raw = input(f"{label} [{default}]: ").strip()
    if not raw:
        return default
    return float(raw)


def timeout_s_to_ms(timeout_s: float) -> int:
    """Convert CLI echo timeout seconds to milliseconds for set_echo_timeout."""
    ms = int(round(timeout_s * 1000.0))
    if ms < 1:
        raise ValueError(f"timeout_s must be at least 0.001, got {timeout_s!r}")
    return ms


def valid_channel(channel: int) -> bool:
    return isinstance(channel, int) and not isinstance(channel, bool) and 1 <= channel <= 4


def valid_brightness(brightness: int) -> bool:
    return (
        isinstance(brightness, int)
        and not isinstance(brightness, bool)
        and 0 <= brightness <= 100
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Lfine LED smoke test via NE2 + poe_light"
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
        help=(
            f"echo timeout in seconds, applied via set_echo_timeout "
            f"(default: {DEFAULT_TIMEOUT_S})"
        ),
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="non-interactive: connect, led_pwm, led_on, led_off, print OK/FAIL, exit",
    )
    parser.add_argument(
        "--channel",
        type=int,
        default=DEFAULT_CHANNEL,
        help=f"channel for --once / --soak-s (default: {DEFAULT_CHANNEL})",
    )
    parser.add_argument(
        "--brightness",
        type=int,
        default=DEFAULT_BRIGHTNESS,
        help=f"brightness 0-100 for --once / --soak-s (default: {DEFAULT_BRIGHTNESS})",
    )
    parser.add_argument(
        "--soak-s",
        nargs="?",
        const=DEFAULT_SOAK_S,
        default=None,
        type=float,
        dest="soak_s",
        help=(
            f"loop led_pwm/led_on/led_off for N seconds "
            f"(default {int(DEFAULT_SOAK_S)} if flag given with no value)"
        ),
    )
    return parser


def ask_channel() -> int | None:
    raw = input("Channel (1-4): ").strip()
    try:
        channel = int(raw)
    except ValueError:
        print(f"Error: channel must be an integer 1-4, got {raw!r}")
        return None
    if not valid_channel(channel):
        print(f"Error: channel must be 1-4, got {channel}")
        return None
    return channel


def ask_brightness() -> int | None:
    raw = input("Brightness (0-100): ").strip()
    try:
        brightness = int(raw)
    except ValueError:
        print(f"Error: brightness must be an integer 0-100, got {raw!r}")
        return None
    if not valid_brightness(brightness):
        print(f"Error: brightness must be 0-100, got {brightness}")
        return None
    return brightness


def print_menu() -> None:
    print()
    print("Menu:")
    print("  1) LED PWM")
    print("  2) LED on")
    print("  3) LED off")
    print("  4) Quit")


def report_call(ok: bool, light: Light, label: str) -> bool:
    if ok:
        print(f"OK: {label}")
        return True
    err = light.last_error()
    print(f"FAIL: {label}: {err}")
    return False


def run_menu(light: Light) -> None:
    while True:
        print_menu()
        choice = input("Choice: ").strip()

        if choice == "1":
            channel = ask_channel()
            if channel is None:
                continue
            brightness = ask_brightness()
            if brightness is None:
                continue
            report_call(
                light.led_pwm(channel, brightness),
                light,
                f"led_pwm channel={channel} brightness={brightness}",
            )

        elif choice == "2":
            channel = ask_channel()
            if channel is None:
                continue
            report_call(
                light.led_on(channel),
                light,
                f"led_on channel={channel}",
            )

        elif choice == "3":
            channel = ask_channel()
            if channel is None:
                continue
            report_call(
                light.led_off(channel),
                light,
                f"led_off channel={channel}",
            )

        elif choice == "4":
            print("Closing connection...")
            break

        else:
            print(f"Error: unknown choice {choice!r}; enter 1, 2, 3, or 4")


def run_once(light: Light, channel: int, brightness: int) -> int:
    """Connect already done. led_pwm, led_on, led_off; return 0 on success."""
    ok = True
    ok = report_call(
        light.led_pwm(channel, brightness),
        light,
        f"led_pwm channel={channel} brightness={brightness}",
    ) and ok
    ok = report_call(
        light.led_on(channel),
        light,
        f"led_on channel={channel}",
    ) and ok
    ok = report_call(
        light.led_off(channel),
        light,
        f"led_off channel={channel}",
    ) and ok
    if ok:
        print("OK")
        return 0
    print("FAIL")
    return 1


def run_cycle(light: Light, channel: int, brightness: int, cycle: int) -> bool:
    """One soak cycle: led_pwm -> led_on -> led_off. True if all succeed."""
    ok = True
    if not light.led_pwm(channel, brightness):
        print(
            f"FAIL: cycle {cycle} led_pwm channel={channel} "
            f"brightness={brightness}: {light.last_error()}"
        )
        ok = False
    if not light.led_on(channel):
        print(f"FAIL: cycle {cycle} led_on channel={channel}: {light.last_error()}")
        ok = False
    if not light.led_off(channel):
        print(f"FAIL: cycle {cycle} led_off channel={channel}: {light.last_error()}")
        ok = False
    if ok:
        print(f"OK: cycle {cycle}")
    return ok


def run_soak(light: Light, channel: int, brightness: int, soak_s: float) -> int:
    """Loop cycles for soak_s seconds. Stop after consecutive failed cycles."""
    print(
        f"Soak: {soak_s:g}s channel={channel} brightness={brightness} "
        f"(stop after {MAX_CONSECUTIVE_FAILS} consecutive failed cycles)"
    )
    deadline = time.monotonic() + soak_s
    cycles = 0
    fail_count = 0
    consecutive_fails = 0
    stopped_early = False

    while time.monotonic() < deadline:
        cycles += 1
        if run_cycle(light, channel, brightness, cycles):
            consecutive_fails = 0
        else:
            fail_count += 1
            consecutive_fails += 1
            if consecutive_fails >= MAX_CONSECUTIVE_FAILS:
                print(
                    f"Stopping soak early after {consecutive_fails} consecutive "
                    f"failed cycles"
                )
                stopped_early = True
                break

    passed = fail_count == 0 and cycles > 0 and not stopped_early
    status = "PASS" if passed else "FAIL"
    extra = " (stopped early)" if stopped_early else ""
    print(
        f"{status}: soak cycles={cycles} fail_count={fail_count}{extra}"
    )
    return 0 if passed else 1


def print_baud_reminder() -> None:
    print(
        f"NE2 serial baud must be {LFINE_NE2_BAUD} 8N1 for lfine. "
        "poe_light does not set baud."
    )
    print("If needed, set baud first: python3 scripts/set_ne2_baud.py 9600")


def configure_light(light: Light, timeout_ms: int) -> bool:
    """Apply echo and retry settings after connect. False on first failure."""
    if not report_call(light.set_echo(True), light, "set_echo(True)"):
        return False
    if not report_call(
        light.set_echo_timeout(timeout_ms),
        light,
        f"set_echo_timeout({timeout_ms})",
    ):
        return False
    if not report_call(
        light.set_repeat_cmd(DEFAULT_REPEAT_CMD),
        light,
        f"set_repeat_cmd({DEFAULT_REPEAT_CMD})",
    ):
        return False
    if not report_call(
        light.set_failure_repeat_cmd(DEFAULT_REPEAT_CMD),
        light,
        f"set_failure_repeat_cmd({DEFAULT_REPEAT_CMD})",
    ):
        return False
    return True


def main() -> int:
    args = build_parser().parse_args()

    if args.once and args.soak_s is not None:
        print("FAIL: --once and --soak-s cannot be used together")
        return 1

    if not valid_channel(args.channel):
        print(f"FAIL: channel must be 1-4, got {args.channel}")
        return 1
    if not valid_brightness(args.brightness):
        print(f"FAIL: brightness must be 0-100, got {args.brightness}")
        return 1
    if args.timeout_s <= 0:
        print(f"FAIL: timeout_s must be positive, got {args.timeout_s}")
        return 1
    if args.soak_s is not None and args.soak_s <= 0:
        print(f"FAIL: soak_s must be positive, got {args.soak_s}")
        return 1

    non_interactive = args.once or args.soak_s is not None
    if not non_interactive:
        print("Connection settings (Enter accepts default):")
        host = _prompt_str("host", args.host)
        port = _prompt_int("port", args.port)
        timeout_s = _prompt_float("timeout_s", args.timeout_s)
    else:
        host = args.host
        port = args.port
        timeout_s = args.timeout_s

    try:
        timeout_ms = timeout_s_to_ms(timeout_s)
    except ValueError as exc:
        print(f"FAIL: {exc}")
        return 1

    print_baud_reminder()
    print(
        f"Connecting: host={host!r} port={port} "
        f"timeout_s={timeout_s} echo_timeout_ms={timeout_ms}"
    )
    light = Light(host=host, port=port)
    try:
        if not light.connect():
            print(f"FAIL: connect: {light.last_error()}")
            return 1

        print("OK: connected")
        if not configure_light(light, timeout_ms):
            return 1

        if args.once:
            return run_once(light, args.channel, args.brightness)
        if args.soak_s is not None:
            return run_soak(light, args.channel, args.brightness, args.soak_s)
        run_menu(light)
        return 0
    finally:
        light.close()
        print("Connection closed.")
