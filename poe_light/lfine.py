"""LCP24100SS (lfine) frames over the NE2 TCP bridge.

Frame: STX 0x02 + channel ASCII + command + optional 4-digit PWM + ETX 0x03.
Public channels 1-4 are wire ASCII '0'-'3'. Uppercase commands are echoed
back as the ACK; the echo must match the transmitted frame exactly.
Lowercase commands are fire-and-forget: success is a successful write.
"""

from __future__ import annotations

from .transport import LightError, TcpTransport

_STX = 0x02
_ETX = 0x03


def clamp_percent(percent: int) -> int:
    if percent < 0:
        return 0
    if percent > 100:
        return 100
    return percent


def percent_to_wire_pwm(percent: int) -> int:
    """Map brightness 0-100 onto wire PWM 0-1023."""
    p = clamp_percent(percent)
    return (p * 1023 + 50) // 100


def build_frame(channel: int, command: str, data: bytes = b"") -> bytes:
    """Build one lfine frame. ``channel`` is the public channel, 1-4."""
    wire_channel = 0x30 + channel - 1
    return bytes((_STX, wire_channel)) + command.encode("ascii") + data + bytes((_ETX,))


class Lfine:
    """Lfine command session. ``connect`` is TCP only; it sends no light command."""

    def __init__(self, transport: TcpTransport) -> None:
        self._tp = transport
        self.echo = True
        self.echo_timeout_s = 0.5
        self.repeat_cmd = 1
        self.failure_repeat_cmd = 1

    def connect(self) -> None:
        self._tp.connect()

    def led_on(self, channel: int) -> None:
        cmd = "O" if self.echo else "o"
        self._send(build_frame(channel, cmd))

    def led_off(self, channel: int) -> None:
        cmd = "F" if self.echo else "f"
        self._send(build_frame(channel, cmd))

    def led_pwm(self, channel: int, brightness: int) -> None:
        wire = percent_to_wire_pwm(brightness)
        cmd = "W" if self.echo else "w"
        self._send(build_frame(channel, cmd, f"{wire:04d}".encode("ascii")))

    def _send(self, frame: bytes) -> None:
        for _ in range(self.repeat_cmd):
            self._one_transmission(frame)

    def _one_transmission(self, frame: bytes) -> None:
        # Echo off: one write; success is write-ok. Failure resend does not apply.
        if not self.echo:
            self._write(frame)
            return

        extra = self.failure_repeat_cmd
        last_error: LightError | None = None
        for _ in range(1 + extra):
            try:
                self._one_echo_attempt(frame)
                return
            except LightError as exc:
                last_error = exc
        assert last_error is not None
        raise last_error

    def _one_echo_attempt(self, frame: bytes) -> None:
        try:
            self._tp.drain_rx()
        except LightError as exc:
            raise LightError(f"drain failed: {exc}") from None
        self._write(frame)
        try:
            reply = self._tp.read_exact(len(frame), timeout_s=self.echo_timeout_s)
        except LightError as exc:
            message = str(exc)
            if message.startswith("timeout"):
                raise LightError("echo timeout") from None
            raise LightError(f"echo read failed: {exc}") from None
        if reply != frame:
            raise LightError("echo mismatch")

    def _write(self, frame: bytes) -> None:
        try:
            self._tp.write_all(frame)
        except LightError as exc:
            raise LightError(f"write failed: {exc}") from None
