# Work log

Where things stand, so work can pick up on another computer. Newest first.
Update it at the end of a working session (what changed, what's untested,
what's next). Details belong in the docs it links to; keep this short.

## Wheel motors (NodeMCU + two ZS-X11H), started Nov 9 2026

- Decision: the wheels are driven by a NodeMCU (ESP8266), not the Pi's GPIO,
  so they stop on their own if the Pi or the link fails (commands time out
  after 3 s). The Pi will send the same serial commands over USB later.
- Hardware: two "6-60V 400W" ZS-X11H boards, hoverboard motors, 40 V battery.
  No level shifter yet: trying 3.3 V signals direct first.
- **Left wheel works** (Nov 9, 12 V 5 A bench supply, off the ground): `L 10`
  to `L 30` start it on its own and change speed; `S` stops it. Took: speed
  on the board's **P** pin (not 0-5V) with the PWM pads shorted (V2 board),
  phases MA green / MB blue / MC yellow, a 5 A supply. All in motor/README.md.
- Next: which way is forward (flip `rev` if needed), wire the right board the
  same way, then `F` drives both. Then the Pi sending commands over USB.
- The Pi is reachable at home over Ethernet (`ssh fampi@192.168.6.65`, or
  `kwiver.local`); the hotspot only uses Wi-Fi, so both work at once.

## Handheld remote (ESP32-S3), Nov 6–16 2026

### Where it stands

- **Nov 20: new screen layout, flashed on the board** (c10314f). Score: header
  bar (green and flag, hole, par, "+4 thru 6 (28)"), a big score between
  triangle arrows, BACK and STOP at the bottom. The link/battery line is on
  Home only; GPS, Next tee and Follow also have BACK and STOP at the bottom.
  Checked in the PC render; swipes and buttons not yet tried on the board.
  Flashing: `pio run -t upload` fails at 460800 baud here; esptool at 115200
  works, and the board often needs BOOT+RESET before and a RESET tap after.
- **Nov 16: two lines of remote work were merged.** This computer's line won
  where they overlapped: the **remote runs the Wi-Fi network (WPA2, channel
  11, remote 10.42.0.2) and the Pi joins it** (`pi/hotspot.sh` now sets up the
  Pi as a client), LVGL screens (Home tiles, Score, GPS, Next tee, power-on
  logo), and the Pi works out the remote's yards itself (`ack` fields `yd`,
  `cart`, `card`). The other line's yards screen, `/api/remote/yards`, SCAN,
  join retries and random MAC were dropped: they were for joining the Pi's
  hotspot.
- Hardware: Waveshare ESP32-S3 1.69" touch board, 1000 mAh LiPo, BN-880 GPS
  (TX→GPIO44, RX→GPIO43, VCC→3V3, SDA/SCL unused). See [remote/README.md](remote/README.md).
- **Worked on the real board with the earlier firmware (Pi ran the hotspot):**
  screen, touch, GPS fix, battery, pairing, the link, STOP reaching the cart
  (shows *No trolley*: none connected yet).
- **Not yet on the board:** the merged firmware as a whole: the remote's own
  Wi-Fi with the Pi joining it, the LVGL screens and swipes.

### Next

1. Flash `main` to the remote, update the Pi from USB, then
   `sudo bash tashua-golf-map/pi/hotspot.sh <stick>` (keeps name, password and
   key, so no re-pair) and check *Linked*, STOP, Score and GPS screens.
2. At the course: a range test (how far from the cart before it drops from
   *Linked*).
3. Not yet tested: STOP against a real trolley, battery % against a real
   discharge, range.

### Lessons (so they aren't relearned)

- **Remote refused by the Pi's old hotspot with reason 202 / 2, strong signal,
  right password, phone gets in:** a crowded channel (two smart bulbs on 6).
  The remote's own network is on channel 11 (`AP_CHANNEL` in
  `remote/src/main.cpp`); change it if the Pi can't join on a busy channel.
- **Running `hotspot.sh` drops a Wi-Fi SSH session** (the Pi leaves the home
  Wi-Fi). Use the Pi's keyboard or Ethernet; `sudo bash pi/hotspot.sh off`
  undoes it. Alt+F4 leaves the kiosk; `setsid /opt/tashua-golf-map/kiosk.sh
  >/dev/null 2>&1 &` brings the map back without a reboot.
- `rmmod brcmfmac` to reset the Pi's Wi-Fi chip left it without Wi-Fi until a
  reboot. Don't.
- `pio device monitor` doesn't echo typing: use `--echo`; paste with a
  right-click.

### Windows PC setup for flashing (ws10-prod99)

That PC's Anaconda Python (3.8) is broken (`unknown opcode` errors) and a
stray `PYTHONPATH` points at another Python, so PlatformIO lives in its own
Python 3.12 venv at `C:\pio`. In a plain Command Prompt, every new window:

```
set PYTHONPATH=
set PLATFORMIO_BUILD_DIR=C:\pb
C:\pio\Scripts\activate
cd C:\Python\New-Kwiver\New-Kwiver\remote
pio run -t upload --upload-port COM25
```

Builds there sometimes stop at a random step with no error (security
software, probably): just run it again. The USB package also needs that
Python: `python tools\make_update.py D:\` from the repo root. The Pi mounts
that stick as `/media/fampi/CC72006E72006016` (Tab-complete it).

Another computer needs its own setup: `python -m pip install platformio`,
then `pio run -t upload` in `remote/`; `pio device list` shows the port.
