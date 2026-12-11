# Handheld remote

A pocket remote for the cart. It shows its own GPS fix and whether it can
reach the cart, sends the golfer's position to the Pi every second, and has a
big **STOP** button for the trolley. Later the cart will use the position to
follow the golfer (not built yet; see [PROTOCOL.md](PROTOCOL.md)).

| Part | What |
|---|---|
| Board | Waveshare **ESP32-S3-Touch-LCD-1.69**: ESP32-S3, 240×280 ST7789V2 LCD, CST816T touch, LiPo charger |
| GPS | Beitian **BK-880**: u-blox chip (M10 on current units, M8 on older), NMEA over a 3.3 V UART |
| Link | The remote's own Wi-Fi network, which the Pi joins (`pi/hotspot.sh`); UDP, signed with a pairing key |

The firmware is Arduino C++ built with PlatformIO. [`src/main.cpp`](src/main.cpp)
has the GPS, the link and the pairing; [`src/ui.cpp`](src/ui.cpp) has the screens,
drawn with [LVGL](https://lvgl.io) 8.3 (anti-aliased fonts, gradients, shadows;
settings in [`include/lv_conf.h`](include/lv_conf.h)); the pins are in
[`src/board.h`](src/board.h).

## Wiring the GPS

The GPS lead goes to the board's extension header. A BN-880 has six wires:
leave SDA and SCL (its compass) unconnected.

| BK-880 | Board |
|---|---|
| TX | GPIO44 (U0RXD) |
| RX | GPIO43 (U0TXD) |
| VCC | 3V3 |
| GND | GND |

(Leads differ between batches; go by the labels on the module, not the colours.
Power it from 3V3, not 5V: it runs on either, but the ESP32's pins take 3.3 V at
most and 3V3 stays on when the remote runs on battery.) The firmware finds the GPS's baud rate by itself: it tries 38400, 9600
and 115200 until it sees good NMEA. Current M10 units ship at 38400, older ones
at 9600. Put the GPS where it sees the sky, not under the screen or a hand.

## Wiring the joystick

A two-axis thumb joystick with a click switch (KY-023 type; SainSmart's is the
same) goes to the extension port's spare pins. Nothing drives the cart from it
yet: so far it is only wired and checked.

| Joystick | Board |
|---|---|
| GND | GND |
| +5V | **3V3** (never 5V: the board's pins take 3.3 V at most) |
| VRx | GPIO2 |
| VRy | GPIO3 |
| SW | GPIO17 |

The axes must be on GPIO2 and GPIO3: only GPIO1-10 can read a voltage while
Wi-Fi is on. GPIO18 is still free. To check the wiring, `JOY` on the serial
monitor prints one reading and `JOY 20` four a second for 20 s: about 1650 mV
on each axis at rest, 0 to about 3160 mV end to end, and `sw=PRESSED` on a
click. As mounted, forward takes X to 0 and left takes Y to its top.

## Building and flashing (PC)

1. Install PlatformIO once (a Python tool; it downloads the ESP32 compiler on
   the first build, so do that with internet):

   ```bash
   python -m pip install platformio
   ```

2. Plug the board into the PC by USB-C, then build and flash:

   ```bash
   cd remote
   pio run -t upload
   ```

   If upload can't find the board: hold **BOOT**, tap **RESET**, let go of
   BOOT, and run it again. Windows: if the build fails on a long path, build
   somewhere shorter with `set PLATFORMIO_BUILD_DIR=C:\pb` (PowerShell:
   `$env:PLATFORMIO_BUILD_DIR="C:\pb"`) first.

3. The screen shows **Not paired**, the GPS line and the STOP button.

## Pairing

The Pi makes a network name, a password and a pairing key; the remote runs a
Wi-Fi network with that name and password, and the Pi joins it. Only a remote with the key can talk to the cart: anything else is
ignored, so nobody else can stop the trolley, fake your position or (later)
make the cart follow them.

1. **On the Pi**, with the USB stick in:

   ```bash
   sudo bash tashua-golf-map/pi/hotspot.sh /media/fampi/7CC9-3CC7
   ```

   It sets the Pi up to join the remote's network whenever it's in range (a
   timer checks every 20 s) and writes one line to `golfmap-remote.txt` on the
   stick:

   ```
   PAIR golfmap-ab12 <password> <32-character key>
   ```

   Re-running it keeps the same network, password and key, so a paired remote
   stays paired. With the remote off, the Pi keeps any other Wi-Fi it's on
   (home, office); while it's on the remote's network it has no other Wi-Fi.
   `sudo bash pi/hotspot.sh off` stops it joining the remote.

2. **On the PC**, with the remote plugged in by USB:

   ```bash
   cd remote
   pio device monitor
   ```

   `pio device monitor` doesn't show what you type: add `--echo`. On Windows,
   paste with a right-click. Paste the whole `PAIR ...` line and press Enter.
   The remote answers `OK paired with golfmap-ab12`. Type `STATUS` to see its
   state. Close the monitor with Ctrl+C.

3. Delete `golfmap-remote.txt` from the stick: it holds the key.

Within a few seconds the remote shows **Linked**, and the cart's
**Settings → Remote control** card shows **Connected** with the remote's GPS,
its distance from the cart and its battery.

To pair with a new key (a lost remote): on the Pi,
`sudo rm /var/lib/golf-map/remote.key && sudo bash tashua-golf-map/pi/hotspot.sh <stick>`,
then pair the remote again. `UNPAIR` on the serial monitor wipes a remote.

**Stuck on *No cart*:** the Pi hasn't joined the remote's network. Give it up
to a minute after switching the remote on. `STATUS` on the serial monitor shows
`ap=` (1: the Wi-Fi driver says the network is up; the remote checks every 5 s
and restarts it if not, counted in `ap_restarts=`), `txp=` (transmit power in
quarter dBm), `pi_joined=`, and `up=` (seconds since the remote started) with
`reset=` (why it last restarted). On the Pi, `nmcli connection show --active`
should list `golfmap-remote`, and `nmcli device wifi list` should show the
remote's network on channel 11. If it's listed but the Pi won't join, the remote
has a different password: run `sudo bash tashua-golf-map/pi/hotspot.sh` and send
the remote the `PAIR` line it prints. If the password is right and the signal strong but the
Pi still can't join, the channel may be crowded (two smart bulbs on channel 6
once locked the remote out of the Pi's old hotspot): set `AP_CHANNEL` in
`src/main.cpp` to 1 or 6 and flash the remote again.

**Link drops now and then:** `LOG` on the serial monitor lists the remote's
last 64 link events, kept through restarts and power loss: each start (with
why: reset 1 is power on, 9 a brownout), the Pi joining or leaving, the link
going or coming back, the network restarting, each with the time since that
start and the battery voltage. Plug the remote in after the drops and read
it: new starts mean the board lost power; the Pi leaving with the voltage
falling points at the battery; with it steady, at the Pi or range.
`LOG CLEAR` empties it.

**Network not listed anywhere (Pi or phone) though `ap=1`:** the radio has gone
quiet. At full power (19.5–20 dBm) this board stops being heard within seconds
while still receiving and reporting the network up, so the firmware runs it at
15 dBm (`txp=60`). `SCAN` shows what the remote can hear (if it hears other
networks, its receiver is fine); `TXP <quarter dBm>` tries another power until
the next restart (34 = 8.5 dBm, 68 = 17 dBm).

## Using it

![The remote's screens: Home, Score, GPS, Next tee (here offering the green), Follow](screens.png)

(Drawn on a PC by the firmware's own screen code, pixel for pixel; the
screen's rounded corners are approximate.)

- **At power-on** the Kwiver logo shows for 6 seconds; tap to skip it. The
  Wi-Fi and GPS start behind it, so linking isn't delayed, but there's no STOP
  button until it's gone. To change it, replace `logo/kwiver-boot-240x280.png` (240×280)
  and run `python remote/logo/make_logo.py`, which rewrites `src/logo.h`.
- **Top line, on Home only** (the other screens use the room): *Linked* (green) talks to the cart; *Finding
  cart* means the Pi has joined the remote's Wi-Fi but hasn't answered yet;
  *No cart* means the Pi hasn't joined (cart off, out of range); *Not paired*. Then the remote's battery. While the cart is
  driving itself it says *Cart on its way*.
- **STOP** is on every screen and acts the moment you touch it. On Home the
  top line shows *STOP sent*, then *Cart stopped* once the cart
  confirms.
- **Home** is four icon tiles with a STOP sign where they meet. Tap a tile and
  let go:
  - **Score** (scorecard and pencil): the round on the cart's screen, opening
    on the hole it shows. The bar at the top has a green and flag, the hole
    and its par, and the round so far (*+4 thru 6 (28)*: to par, holes
    played, strokes). The big number is the hole's score, with arrows round it
    for the swipes: **up** for one more stroke, **down** for one less, **left**
    for the next hole, **right** for the hole before. A hole with no score
    shows its par in grey: tap to enter par, or swipe from there. The number
    is gold for par, green under, orange for a bogey, red above. **BACK** goes
    home; STOP sits beside it.
    Scores go to the cart's screen, which saves them in the round as if
    entered there; the bar says so if one can't be sent. The tile shows
    the round to par.
  - **GPS:** yards from where you're standing to the front, center and back of
    the green the cart's screen is showing, how far you are from the cart, and
    your GPS (satellites and a rough accuracy, *No GPS fix* or *No GPS data*).
    The GPS tile (map pin) shows the center yards too.
  - **Next tee** (ball on a tee, *Tee 7*): asks *Send the cart to Hole 7
    tee?*; **GO** sends it, **Cancel** (or 8 s without an answer) doesn't. The
    cart's answer shows for a few seconds. The hole is the one after the hole
    on the cart's screen.
  - **Green** (the same tile, as a green and flag, *Green 6*): while the cart
    is more than 30 m from the middle of the green of the hole on its screen
    (out on the fairway, say), the tile sends it there instead: *Send the cart
    to Hole 6 green?* parks it beside that green. **Hole 7 tee instead** under
    GO sends it to the next tee after all.
  - **Follow** (walker): greyed out; not built yet.
- **PWR key:** hold 2 s to switch off (on battery).

## Changing the screens

Edit [`src/ui.cpp`](src/ui.cpp), then draw it on the PC without flashing. (The
Score screen's big digits are [`src/font_score.c`](src/font_score.c), made by
`python remote/fonts/make_score_font.py`, which needs Pillow.)

```bash
python -m pip install ziglang
```

```bash
python remote/sim/render.py
```

It compiles `ui.cpp` and LVGL for the PC (with stand-in GPS and link values:
linked, hole 6, 152 yd, the cart 140 m short of the green, a card scored through hole 6) and writes [`screens.png`](screens.png). It needs
LVGL downloaded once (`pio pkg install` in `remote/`, or any `pio run`). The
first run takes a minute; after that, a few seconds.

## Testing without the hardware

The PC simulator has a mock remote that speaks the same protocol:

```bash
python server/gps_server.py --sim --sim-rate 0.25 --mock-trolley --mock-remote
```

Open http://127.0.0.1:8080, then **Settings**: the Remote control card shows
*Mock (testing)* with a position walking beside the cart. The mock only sends
heartbeats; drive, next tee, green and scores were tested with a scripted client
against the mock trolley and the cart screen.

## What's only checked on real hardware

Checked on a real board with a BN-880 and the Pi, with the earlier firmware
(the Pi ran the hotspot then): screen, touch, GPS fix, running on battery,
pairing, the link and STOP reaching the cart. Not yet checked on hardware: the
remote running the Wi-Fi with the Pi joining it, the LVGL screens and swipes
(PC simulator only), STOP against a real trolley (none is connected, so the
remote shows *No trolley*), the battery percentage against a real discharge,
and range on the course.
