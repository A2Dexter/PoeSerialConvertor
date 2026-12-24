# Lfine PoE LAN to serial converter

Python control for an **lfine** light controller over an NE2 PoE LAN-to-serial
bridge (RS-232 / RS-485). The Python package is `poe_light` at the repo root
and uses the standard library only.

NE2 defaults: host `192.168.3.7`, TCP port `8886`. The converter is a
transparent bridge: one serial baud for the whole NE2. Lfine needs
**9600 8N1**. Set baud on the device before use — `poe_light` cannot change
it over the light TCP session.

Helper (`set_ne2_baud.py` can still set 9600 or 19200; lfine needs 9600.
See the script docstring for AT / NETAT entry):

```bash
python3 scripts/set_ne2_baud.py 9600    # required before lfine
python3 scripts/set_ne2_baud.py --query
```

## NE2 restart

The NE2 has a restart AT command:

```text
AT+REBT<CR><LF>
```

It replies `+OK`, then the device reboots. Settings are kept.

After changing configuration, restart the converter or press the Reload button on the device.

Related commands:

| Command | Effect |
|---|---|
| `AT+REBT` | Restart only |
| `AT+RESTORE` | Factory reset, then restart |
| `AT+TMORST=<seconds>` | Auto-restart after idle timeout (`0` disables) |

`AT+REBT` only works in AT mode. On the serial side that is `+++` then `AT`. Over the network, network AT must already be enabled (`NETAT+REBT`). The web UI or Ebyte config tool can also restart the device after a parameter save.

`poe_light` does not send a restart command. It only uses the transparent TCP light session.

## Usage

```python
from poe_light import Light

light = Light(host="192.168.3.7", port=8886)
ok = light.connect()
ok = light.set_echo(True)
ok = light.set_echo_timeout(500)          # milliseconds
ok = light.set_repeat_cmd(2)
ok = light.set_failure_repeat_cmd(2)

ok = light.led_pwm(1, 50)                 # channel, brightness 0-100
ok = light.led_on(1)
ok = light.led_off(1)

if not ok:
    print(light.last_error())

light.close()
```

Public methods return `True` or `False`. On `False`, call `last_error()` for
the failure text.

Brightness for `led_pwm` is 0-100. `led_on` and `led_off` switch the channel
without changing the stored PWM. Channels are 1-4.

`set_echo`, `set_echo_timeout`, `set_repeat_cmd`, and `set_failure_repeat_cmd`
configure how commands wait for the controller echo and how many times a
command is retried.

## Hardware smoke tests

Remind: NE2 serial baud must be **9600 8N1**. `poe_light` does not set baud.

Interactive menu (LED PWM / LED on / LED off / quit). Defaults: host
`192.168.3.7`, port `8886`, echo timeout 2s, channel 1, brightness 50.

```bash
python3 scripts/smoke_lfine.py
```

Non-interactive one-shot (connect, `led_pwm`, `led_on`, `led_off`, print OK/FAIL):

```bash
python3 scripts/smoke_lfine.py --once --channel 1 --brightness 50
```

Five-minute soak (loop `led_pwm` -> `led_on` -> `led_off`, print PASS/FAIL
with cycle count and fail count):

```bash
python3 scripts/smoke_lfine.py --soak-s 300 --channel 1 --brightness 50
```

Other flags: `--host`, `--port`, `--timeout-s` (echo timeout in seconds).
`--soak-s` with no value defaults to 300 seconds.
