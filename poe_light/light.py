"""lfine light controller over an NE2 TCP bridge.

NE2 serial must already be 9600 8N1. This library cannot change baud.
Public methods return True/False and never raise on I/O or protocol failure.
"""

from __future__ import annotations

from types import TracebackType

from .lfine import Lfine
from .transport import LightError, TcpTransport


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


class Light:
    """Connected lfine light controller.

    ``timeout_s`` is the TCP connect deadline. Echo wait defaults to 500 ms
    and is changed with ``set_echo_timeout``.
    """

    def __init__(
        self,
        host: str = "192.168.3.7",
        port: int = 8886,
        timeout_s: float = 0.5,
    ) -> None:
        if not isinstance(host, str) or host == "":
            raise LightError(f"host must be a non-empty string, got {host!r}")
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise LightError(f"port must be an int in 1..65535, got {port!r}")
        if (
            isinstance(timeout_s, bool)
            or not isinstance(timeout_s, (int, float))
            or not timeout_s > 0
        ):
            raise LightError(
                f"timeout_s must be a positive number of seconds, got {timeout_s!r}"
            )

        self.host = host
        self.port = port
        self.timeout_s = float(timeout_s)
        self._transport = TcpTransport(host, port, self.timeout_s)
        self._driver = Lfine(self._transport)
        self._last_error = ""

    def connect(self) -> bool:
        """Open TCP. Returns True on success."""
        try:
            self._driver.connect()
        except (LightError, OSError) as exc:
            return self._fail(str(exc) or "connect failed")
        return self._ok()

    def set_echo(self, enabled: bool) -> bool:
        """Enable uppercase echo commands (True) or lowercase fire-and-forget (False)."""
        if type(enabled) is not bool:
            return self._fail("echo must be a bool")
        self._driver.echo = enabled
        return self._ok()

    def set_echo_timeout(self, time_ms: int) -> bool:
        """Set the echo wait in milliseconds. Must be > 0. Used only when echo is on."""
        if isinstance(time_ms, bool) or not isinstance(time_ms, (int, float)):
            return self._fail("echo timeout must be a number of milliseconds")
        if not time_ms > 0:
            return self._fail("echo timeout must be > 0")
        self._driver.echo_timeout_s = float(time_ms) / 1000.0
        return self._ok()

    def set_repeat_cmd(self, n: int) -> bool:
        """Send each command ``n`` times, even on success. ``n`` must be int >= 1."""
        if not _is_int(n) or n < 1:
            return self._fail("repeat count must be an int >= 1")
        self._driver.repeat_cmd = n
        return self._ok()

    def set_failure_repeat_cmd(self, n: int) -> bool:
        """On failure, resend the same frame up to ``n`` extra times. ``n`` int >= 0."""
        if not _is_int(n) or n < 0:
            return self._fail("failure repeat count must be an int >= 0")
        self._driver.failure_repeat_cmd = n
        return self._ok()

    def led_pwm(self, channel: int, brightness: int) -> bool:
        """Set PWM brightness. ``channel`` 1-4, ``brightness`` 0-100 (clamped)."""
        if not self._check_channel(channel):
            return False
        if not _is_int(brightness):
            return self._fail("brightness must be an int")
        if not self._require_connected():
            return False
        return self._run(self._driver.led_pwm, channel, brightness)

    def led_on(self, channel: int) -> bool:
        """Turn ``channel`` on. ON only; brightness is unchanged."""
        if not self._check_channel(channel):
            return False
        if not self._require_connected():
            return False
        return self._run(self._driver.led_on, channel)

    def led_off(self, channel: int) -> bool:
        """Turn ``channel`` off. OFF only."""
        if not self._check_channel(channel):
            return False
        if not self._require_connected():
            return False
        return self._run(self._driver.led_off, channel)

    def last_error(self) -> str:
        """Short error from the last call. Empty string after success."""
        return self._last_error

    def close(self) -> None:
        self._transport.close()

    def __enter__(self) -> "Light":
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def _check_channel(self, channel: object) -> bool:
        if not _is_int(channel) or not 1 <= channel <= 4:
            self._fail("channel must be an int in 1..4")
            return False
        return True

    def _require_connected(self) -> bool:
        if not self._transport.connected:
            self._fail("not connected")
            return False
        return True

    def _run(self, fn, *args) -> bool:
        try:
            fn(*args)
        except (LightError, OSError) as exc:
            return self._fail(str(exc) or "command failed")
        return self._ok()

    def _ok(self) -> bool:
        self._last_error = ""
        return True

    def _fail(self, message: str) -> bool:
        self._last_error = message
        return False
