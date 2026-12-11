# Radio bridge

A small ESP32 in the cart's enclosure that carries the handheld remote's link
over **ESP-NOW**. The Pi's own Wi-Fi chip couldn't hold a link with the remote
either way round (as a hotspot its replies never went out; as a client its
joins timed out and the link dropped every few seconds), so the Pi's Wi-Fi
isn't used for the remote at all.

The bridge doesn't know the pairing key or the messages: it passes whole signed
messages between the radio and the Pi, one line each on serial
([`../remote/PROTOCOL.md`](../remote/PROTOCOL.md), "Radio"). The Pi checks every
message. The same lines go out on two ports, and the Pi (or a PC) may send on
either:

- a **GPIO UART wired to the Pi's UART2** (pins 27/28): the cart's link. USB
  next to the GPS drowned the GPS, so the bridge is wired, not plugged in.
- **USB**, for checks from a PC (plugging it into the Pi's USB also still works).

Everything on the Pi's header in one picture: [`../WIRING.md`](../WIRING.md).

## Board

**ESP32-S3-DevKitC-1** (the cart's board; an N16R8, or the -1U with an external
antenna): build `s3`. Its `Serial` is the board's **UART** USB port (CH343).
An **ESP32-C3 SuperMini** also works: build `c3`.

With the -1U, screw the antenna on before powering the board.

## Wiring to the Pi

The touchscreen covers the Pi's pins 1-26; pins 27-40 are free (the GPS uses
32/33/34, see [`../pi/gpio-serial.sh`](../pi/gpio-serial.sh)).

| Pi | S3 DevKitC-1 | C3 SuperMini |
|---|---|---|
| pin 27 (GPIO0, UART2 TX) | GPIO18 (RX) | GPIO20 (RX) |
| pin 28 (GPIO1, UART2 RX) | GPIO17 (TX) | GPIO21 (TX) |
| pin 30 (GND) | GND | GND |
| power module 5 V / GND | 5V / GND | 5V / GND |

- **All grounds joined**: Pi, bridge and power module. Without it the data lines
  don't work and can be damaged.
- The data pins are 3.3 V on both sides: wire them straight.
- **Unplug the power module's 5 V before plugging the bridge into a PC's USB**:
  two supplies would feed each other.
- On the S3, GPIO35-37 belong to its octal PSRAM; don't wire anything there.

## Flashing

```bash
cd bridge
pio run -e s3 -t upload        # ESP32-S3-DevKitC-1, by its UART port (the default)
pio run -e c3 -t upload        # or an ESP32-C3
pio device monitor
```

The S3 flashes by itself through the UART port. A C3 may need BOOT held while
plugging in, and may then sit silent in its bootloader after flashing: tap RESET
(BOOT not held). The monitor shows a line every 10 seconds:

```
# bridge 30:30:F9:xx:xx:xx ch=1 frames=120 sent=118 delivered=118
```

`frames` counts radio frames heard from the remote, `sent` / `delivered` the
replies sent and acknowledged by it, `ch` the channel the radio is really on
(the remote's `STATUS` must show the same). Type `?` for the line straight away.

To test the radio from the Pi or a PC, `T <remote's MAC, 12 hex> test` sends it a
frame: the remote discards it, but its radio acknowledges it, so `delivered`
grows if the two can hear each other.

## On the cart

1. Wire it to the Pi as above.
2. Update the Pi as usual (`pi/update.sh`), then switch on its UARTs and reboot:
   `sudo bash pi/gpio-serial.sh && sudo reboot` (UART2 for the bridge, UART5 for
   the GPS, `/dev/golfmap-bridge` and `/dev/gps-uart`). The map server finds the
   bridge by itself: first wired, then on USB.
3. Pair the remote if it isn't yet: [`../remote/README.md`](../remote/README.md),
   "Pairing" (`sudo bash pi/pair-remote.sh`).

The cart's **Settings → Remote control** card says *Radio bridge not connected*
until lines come from the bridge (it notes every 10 s; 25 s of silence counts as
not connected), then *Waiting for the remote*, then *Connected*.

## Status

- C3 SuperMini, over USB: the remote's messages reach it over ESP-NOW and come
  out on USB (Nov 25).
- S3 DevKitC-1 (Dec 4): flashed with the UART build, runs, prints its note line on
  its UART port. Not yet heard the remote; the GPIO UART not yet checked.
- Pi side written (Dec 4): `pi/gpio-serial.sh` (UART2, `force_eeprom_read=0`,
  `/dev/golfmap-bridge`), the server reading it, the service allowing `ttyAMA`.
  Run on the Pi Dec 5.
- Dec 6: the full link works on the Pi (S3 wired to UART2, remote *Linked*),
  after moving to channel 1 (nothing got through on 11). The S3 needs a steady
  5 V: on a weak supply it restarts over and over.
