"""Contract tests for poe_light.Light over a local TCP fake (no hardware)."""

from __future__ import annotations

import socket
import threading
import time
from typing import Callable

from poe_light import Light

HOST = "127.0.0.1"

# Channel 1 -> ASCII '0'. Brightness 50% -> wire PWM 512 -> "0512".
PWM_ON_ECHO = bytes.fromhex("02 30 57 30 35 31 32 03")
ON_ECHO = bytes.fromhex("02 30 4F 03")
OFF_ECHO = bytes.fromhex("02 30 46 03")
PWM_ON_NOECHO = bytes.fromhex("02 30 77 30 35 31 32 03")
ON_NOECHO = bytes.fromhex("02 30 6F 03")
OFF_NOECHO = bytes.fromhex("02 30 66 03")
PWM_CH4_50 = bytes.fromhex("02 33 57 30 35 31 32 03")
PWM_0 = bytes.fromhex("02 30 57 30 30 30 30 03")
PWM_100 = bytes.fromhex("02 30 57 31 30 32 33 03")


def _hx(data: bytes) -> str:
    return data.hex(" ")


def assert_bytes(actual: bytes, expected: bytes) -> None:
    assert actual == expected, f"expected {_hx(expected)} actual {_hx(actual)}"


def wire_pwm(percent: int) -> int:
    clamped = 0 if percent < 0 else 100 if percent > 100 else percent
    return (clamped * 1023 + 50) // 100


Handler = Callable[["Peer", socket.socket], None]


class Peer:
    """One-client TCP server on 127.0.0.1:0. Handler runs on the server thread."""

    def __init__(self, handler: Handler) -> None:
        self._handler = handler
        self.received = bytearray()
        self._lock = threading.Lock()
        self.accepted = threading.Event()
        self.disconnected = threading.Event()
        self.error: BaseException | None = None
        self._client: socket.socket | None = None
        self._srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._srv.bind((HOST, 0))
        self._srv.listen(1)
        self._srv.settimeout(5.0)
        self.port = self._srv.getsockname()[1]
        self._thread = threading.Thread(target=self._serve, name="poe-light-fake", daemon=True)
        self._thread.start()

    def snapshot(self) -> bytes:
        with self._lock:
            return bytes(self.received)

    def add(self, data: bytes) -> None:
        if not data:
            return
        with self._lock:
            self.received.extend(data)

    def _serve(self) -> None:
        try:
            conn, _addr = self._srv.accept()
        except OSError as exc:
            self.error = exc
            return
        self._client = conn
        self.accepted.set()
        try:
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        try:
            self._handler(self, conn)
        except Exception as exc:  # noqa: BLE001 — surfaced via Peer.error
            self.error = exc
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def close(self) -> None:
        try:
            self._srv.close()
        except OSError:
            pass
        client = self._client
        if client is not None:
            try:
                client.close()
            except OSError:
                pass
        self._thread.join(timeout=3.0)

    def check(self) -> None:
        if self.error is not None:
            raise self.error


def _mark_disconnect(peer: Peer) -> None:
    peer.disconnected.set()


def echo_until_close(peer: Peer, conn: socket.socket) -> None:
    """Echo every received chunk. Empty read means the client closed."""
    conn.settimeout(3.0)
    try:
        while True:
            data = conn.recv(4096)
            if not data:
                _mark_disconnect(peer)
                return
            peer.add(data)
            conn.sendall(data)
    except OSError:
        _mark_disconnect(peer)


def sink_until_close(peer: Peer, conn: socket.socket) -> None:
    """Read and keep bytes, never reply."""
    conn.settimeout(3.0)
    try:
        while True:
            data = conn.recv(4096)
            if not data:
                _mark_disconnect(peer)
                return
            peer.add(data)
    except OSError:
        _mark_disconnect(peer)


def wrong_echo_until_close(peer: Peer, conn: socket.socket) -> None:
    """Reply with the same length, but not the exact transmitted frame."""
    conn.settimeout(3.0)
    try:
        while True:
            data = conn.recv(4096)
            if not data:
                _mark_disconnect(peer)
                return
            peer.add(data)
            conn.sendall(bytes(b ^ 0xFF for b in data))
    except OSError:
        _mark_disconnect(peer)


def withhold_n_then_echo(counter: dict[str, int]) -> Handler:
    """Withhold the next ``counter['n']`` complete frames, then echo later frames."""

    def handler(peer: Peer, conn: socket.socket) -> None:
        conn.settimeout(3.0)
        buf = bytearray()
        try:
            while True:
                data = conn.recv(4096)
                if not data:
                    _mark_disconnect(peer)
                    return
                peer.add(data)
                buf.extend(data)
                while True:
                    etx = buf.find(b"\x03")
                    if etx < 0:
                        break
                    frame = bytes(buf[: etx + 1])
                    del buf[: etx + 1]
                    if counter["n"] > 0:
                        counter["n"] -= 1
                    else:
                        conn.sendall(frame)
        except OSError:
            _mark_disconnect(peer)

    return handler


def _light(port: int, timeout_s: float = 0.5) -> Light:
    return Light(host=HOST, port=port, timeout_s=timeout_s)


def _connect(light: Light) -> None:
    ok = light.connect()
    assert ok is True, f"connect failed: {light.last_error()!r}"
    assert light.last_error() == ""


def _configure(
    light: Light,
    *,
    echo: bool = True,
    echo_timeout_ms: int = 500,
    repeat_cmd: int = 1,
    failure_repeat_cmd: int = 0,
) -> None:
    assert light.set_echo(echo) is True
    assert light.set_echo_timeout(echo_timeout_ms) is True
    assert light.set_repeat_cmd(repeat_cmd) is True
    assert light.set_failure_repeat_cmd(failure_repeat_cmd) is True
    assert light.last_error() == ""


def wait_received(peer: Peer, expected: bytes, timeout_s: float = 2.0) -> bytes:
    deadline = time.monotonic() + timeout_s
    got = peer.snapshot()
    while got != expected and time.monotonic() < deadline:
        time.sleep(0.01)
        got = peer.snapshot()
    return got


def unused_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind((HOST, 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def test_bool_returns_success_true_failure_false() -> None:
    peer = Peer(echo_until_close)
    light = _light(peer.port)
    try:
        ok = light.connect()
        assert ok is True
        assert light.last_error() == ""
        _configure(light)
        assert light.led_on(1) is True
        assert light.last_error() == ""
        assert light.led_pwm(1, 50) is True
        assert light.last_error() == ""
        assert light.led_off(1) is True
        assert light.last_error() == ""
        failed = light.led_on(0)
        assert failed is False
        assert light.last_error() != ""
    finally:
        light.close()
        peer.close()
        peer.check()


def test_led_pwm_writes_only_pwm() -> None:
    peer = Peer(echo_until_close)
    light = _light(peer.port)
    try:
        _connect(light)
        _configure(light)
        assert light.led_pwm(1, 50) is True
        assert_bytes(peer.snapshot(), PWM_ON_ECHO)
        assert ON_ECHO not in peer.snapshot()
    finally:
        light.close()
        peer.close()
        peer.check()


def test_led_on_writes_only_on() -> None:
    peer = Peer(echo_until_close)
    light = _light(peer.port)
    try:
        _connect(light)
        _configure(light)
        assert light.led_on(1) is True
        assert_bytes(peer.snapshot(), ON_ECHO)
        assert PWM_ON_ECHO not in peer.snapshot()
    finally:
        light.close()
        peer.close()
        peer.check()


def test_led_off_writes_only_off() -> None:
    peer = Peer(echo_until_close)
    light = _light(peer.port)
    try:
        _connect(light)
        _configure(light)
        assert light.led_off(1) is True
        assert_bytes(peer.snapshot(), OFF_ECHO)
    finally:
        light.close()
        peer.close()
        peer.check()


def test_echo_on_requires_exact_echo() -> None:
    peer = Peer(echo_until_close)
    light = _light(peer.port)
    try:
        _connect(light)
        _configure(light, echo=True)
        assert light.led_pwm(1, 50) is True
        assert light.led_on(1) is True
        assert light.led_off(1) is True
        assert_bytes(peer.snapshot(), PWM_ON_ECHO + ON_ECHO + OFF_ECHO)
        assert light.led_pwm(4, 50) is True
        assert peer.snapshot().endswith(PWM_CH4_50)
    finally:
        light.close()
        peer.close()
        peer.check()


def test_echo_on_mismatch_returns_false() -> None:
    peer = Peer(wrong_echo_until_close)
    light = _light(peer.port)
    try:
        _connect(light)
        _configure(light, echo=True, failure_repeat_cmd=0)
        ok = light.led_on(1)
        assert ok is False
        assert light.last_error() != ""
        assert_bytes(peer.snapshot(), ON_ECHO)
    finally:
        light.close()
        peer.close()
        peer.check()


def test_echo_off_lowercase_no_reply_required() -> None:
    peer = Peer(sink_until_close)
    light = _light(peer.port)
    try:
        _connect(light)
        _configure(light, echo=False)
        assert light.led_pwm(1, 50) is True
        assert light.led_on(1) is True
        assert light.led_off(1) is True
        expected = PWM_ON_NOECHO + ON_NOECHO + OFF_NOECHO
        assert_bytes(wait_received(peer, expected), expected)
        assert light.last_error() == ""
    finally:
        light.close()
        peer.close()
        peer.check()


def test_set_echo_timeout_short_timeout_returns_false() -> None:
    peer = Peer(sink_until_close)
    light = _light(peer.port, timeout_s=0.5)
    try:
        _connect(light)
        _configure(light, echo=True, echo_timeout_ms=80, failure_repeat_cmd=0)
        t0 = time.monotonic()
        ok = light.led_on(1)
        elapsed = time.monotonic() - t0
        assert ok is False
        assert light.last_error() != ""
        assert elapsed < 0.4, f"echo wait {elapsed:.3f}s did not use the short timeout"
        got = wait_received(peer, ON_ECHO)
        assert_bytes(got, ON_ECHO)
    finally:
        light.close()
        peer.close()
        peer.check()


def test_set_repeat_cmd_writes_same_frame_twice_on_success() -> None:
    peer = Peer(echo_until_close)
    light = _light(peer.port)
    try:
        _connect(light)
        _configure(light, echo=True, repeat_cmd=2)
        assert light.led_on(1) is True
        assert_bytes(peer.snapshot(), ON_ECHO + ON_ECHO)
        assert light.last_error() == ""
    finally:
        light.close()
        peer.close()
        peer.check()


def test_failure_repeat_resends_after_timeout() -> None:
    withhold = {"n": 1}
    peer = Peer(withhold_n_then_echo(withhold))
    light = _light(peer.port)
    try:
        _connect(light)
        _configure(light, echo=True, echo_timeout_ms=80, failure_repeat_cmd=0)
        assert light.led_on(1) is False
        assert light.last_error() != ""
        first = wait_received(peer, ON_ECHO)
        assert_bytes(first, ON_ECHO)

        withhold["n"] = 1
        assert light.set_failure_repeat_cmd(2) is True
        ok = light.led_on(1)
        assert ok is True
        assert light.last_error() == ""
        got = wait_received(peer, ON_ECHO + ON_ECHO + ON_ECHO)
        assert got.count(ON_ECHO) > 1
        assert len(got) > len(ON_ECHO)
    finally:
        light.close()
        peer.close()
        peer.check()


def test_bad_channel_and_brightness_send_nothing() -> None:
    peer = Peer(sink_until_close)
    light = _light(peer.port)
    try:
        _connect(light)
        _configure(light, echo=False)
        time.sleep(0.05)
        assert_bytes(peer.snapshot(), b"")
        cases = (
            ("led_on", (0,)),
            ("led_on", (5,)),
            ("led_on", (True,)),
            ("led_off", (0,)),
            ("led_off", (5,)),
            ("led_pwm", (0, 50)),
            ("led_pwm", (5, 50)),
            ("led_pwm", (1, "50")),
            ("led_pwm", (1, True)),
            ("led_pwm", (1, 50.0)),
            ("led_pwm", (1, None)),
        )
        for name, args in cases:
            ok = getattr(light, name)(*args)
            assert ok is False, f"{name}{args} returned {ok!r}"
            assert light.last_error() != ""
            time.sleep(0.02)
            got = peer.snapshot()
            assert got == b"", (
                f"expected no bytes after {name}{args} actual {_hx(got)}"
            )
    finally:
        light.close()
        peer.close()
        peer.check()


def test_brightness_clamped_0_to_100() -> None:
    assert wire_pwm(50) == 512
    assert wire_pwm(-10) == 0
    assert wire_pwm(150) == 1023
    peer = Peer(echo_until_close)
    light = _light(peer.port)
    try:
        _connect(light)
        _configure(light, echo=True)
        assert light.led_pwm(1, -10) is True
        assert light.led_pwm(1, 0) is True
        assert light.led_pwm(1, 150) is True
        assert light.led_pwm(1, 100) is True
        assert_bytes(peer.snapshot(), PWM_0 + PWM_0 + PWM_100 + PWM_100)
    finally:
        light.close()
        peer.close()
        peer.check()


def test_connect_fail_returns_false() -> None:
    light = _light(unused_port(), timeout_s=0.2)
    try:
        ok = light.connect()
        assert ok is False
        assert light.last_error() != ""
        assert light.led_on(1) is False
        assert light.last_error() != ""
    finally:
        light.close()


def test_context_manager_closes_socket() -> None:
    peer = Peer(sink_until_close)
    try:
        with _light(peer.port) as light:
            _connect(light)
            assert peer.accepted.wait(2.0)
        assert peer.disconnected.wait(2.0), "server did not see disconnect"
    finally:
        peer.close()
        peer.check()


def test_invalid_set_args_return_false() -> None:
    light = _light(1)
    try:
        cases = (
            ("set_echo", (1,)),
            ("set_echo", (0,)),
            ("set_echo", ("True",)),
            ("set_echo_timeout", (0,)),
            ("set_echo_timeout", (-1,)),
            ("set_echo_timeout", (True,)),
            ("set_repeat_cmd", (0,)),
            ("set_repeat_cmd", (True,)),
            ("set_repeat_cmd", (1.5,)),
            ("set_failure_repeat_cmd", (-1,)),
            ("set_failure_repeat_cmd", (True,)),
        )
        for name, args in cases:
            ok = getattr(light, name)(*args)
            assert ok is False, f"{name}{args} returned {ok!r}"
            assert light.last_error() != ""
        assert light.set_echo(True) is True
        assert light.set_echo(False) is True
        assert light.set_echo_timeout(500) is True
        assert light.set_repeat_cmd(2) is True
        assert light.set_failure_repeat_cmd(0) is True
        assert light.set_failure_repeat_cmd(2) is True
        assert light.last_error() == ""
    finally:
        light.close()


def test_last_error_nonempty_after_false() -> None:
    peer = Peer(sink_until_close)
    light = _light(peer.port)
    try:
        _connect(light)
        _configure(light, echo=True, echo_timeout_ms=80, failure_repeat_cmd=0)
        assert light.led_off(1) is False
        err = light.last_error()
        assert isinstance(err, str)
        assert err != ""
        assert light.set_repeat_cmd(0) is False
        assert light.last_error() != ""
        assert light.led_pwm(9, 50) is False
        assert light.last_error() != ""
    finally:
        light.close()
        peer.close()
        peer.check()
