# Handheld remote

A pocket remote for the cart. It shows its own GPS fix and whether it can
reach the cart, sends the golfer's position to the Pi every second, and has a
big **STOP** button for the trolley. Later the cart will use the position to
follow the golfer (not built yet; see [PROTOCOL.md](PROTOCOL.md)).

| Part | What |
|---|---|
| Board | Waveshare **ESP32-S3-Touch-LCD-1.69**: ESP32-S3, 240×280 ST7789V2 LCD, CST816T touch, LiPo charger |
| GPS | Beitian **BK-880**: u-blox chip (M10 on current units, M8 on older), NMEA over a 3.3 V UART |
| Link | ESP-NOW to the radio bridge, an ESP32 on the Pi's USB ([`../bridge`](../bridge/README.md)); signed with a pairing key (`pi/pair-remote.sh`) |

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
same) goes to the extension port's spare pins. Pushing it drives the cart (see
**Drive** under "Using it").

| Joystick | Board |
|---|---|
| GND | GND |
| +5V | **3V3** (never 5V: the board's pins take 3.3 V at most) |
| VRx | GPIO2 |
| VRy | GPIO3 |
| SW | GPIO17 |

The axes must be on GPIO2 and GPIO3: only GPIO1-10 can read a voltage while
the radio is on. GPIO18 is still free. To check the wiring, `JOY` on the serial
monitor prints one reading and `JOY 20` four a second for 20 s: about 1650 mV
on each axis at rest, 0 to about 3160 mV end to end, and `sw=PRESSED` on a
click. As mounted, forward takes X to 0 and left takes Y to its top. `v` and `w`
after them are what the cart is told (1 = full forward / right).

**Solder or lock these wires before a real cart is driven with it.** A broken
VRx, 3V3 or GND wire can read like a pushed stick, and the firmware can't tell
the difference.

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

The Pi makes a pairing key and the remote takes it from a `PAIR` line. Only a
remote with the key can talk to the cart: anything else is ignored, so nobody
else can stop the trolley, fake your position or (later) make the cart follow
them. The remote reaches the Pi through the **radio bridge**
([`../bridge/README.md`](../bridge/README.md)): set that up first.

1. **On the Pi**, with the USB stick in:

   ```bash
   sudo bash tashua-golf-map/pi/pair-remote.sh /media/fampi/7CC9-3CC7
   ```

   It makes the key (or keeps the one there), removes the old Wi-Fi link to the
   remote if it's still set up, says whether the bridge is plugged in, and writes
   one line to `golfmap-remote.txt` on the stick:

   ```
   PAIR <32-character key>
   ```

   Re-running it keeps the same key, so a paired remote stays paired. A remote
   paired before the bridge (`PAIR <name> <password> <key>`) keeps working: the
   key is the same.

2. **On the PC**, with the remote plugged in by USB:

   ```bash
   cd remote
   pio device monitor
   ```

   `pio device monitor` doesn't show what you type: add `--echo`. On Windows,
   paste with a right-click. Paste the whole `PAIR ...` line and press Enter.
   The remote answers `OK paired`. Type `STATUS` to see its state. Close the
   monitor with Ctrl+C.

3. Delete `golfmap-remote.txt` from the stick: it holds the key.

Within a few seconds the remote shows **Linked**, and the cart's
**Settings → Remote control** card shows **Connected** with the remote's GPS,
its distance from the cart and its battery.

To pair with a new key (a lost remote): on the Pi,
`sudo rm /var/lib/golf-map/remote.key && sudo bash tashua-golf-map/pi/pair-remote.sh <stick>`,
then pair the remote again. `UNPAIR` on the serial monitor wipes a remote.

**Stuck on *No cart*:** the bridge isn't acknowledging. The cart's
**Settings → Remote control** card says *Radio bridge not plugged in* if the Pi
can't find it. `STATUS` on the remote's serial monitor shows `bridge=` (the
bridge's address once it has answered, else `none`), `radio=` (1: the bridge
acknowledges what the remote sends), `txp=` (transmit power in quarter dBm),
and `up=` (seconds since the remote started) with `reset=` (why it last
restarted). The bridge prints a `# bridge ...` line every 10 s with the frames
it has heard; if that count doesn't grow with the remote on, the two can't hear
each other. Both lines' `ch=` is the channel the radio is really on; both must
show the same one (`espl::CHANNEL` in `include/espnow_link.h`, 1). If they do and
still hear nothing side by side, the channel is swamped where you are: channel
11 was (Dec 6). Change `CHANNEL` and flash both.

**Link drops now and then:** `LOG` on the serial monitor lists the remote's
last 64 link events, kept through restarts and power loss: each start (with
why: reset 1 is power on, 9 a brownout), the cart's radio heard or lost, the
link going or coming back, each with the time since that start and the battery
voltage. Plug the remote in after the drops and read it: new starts mean the
board lost power; the radio lost with the voltage falling points at the
battery; with it steady, at range. `LOG CLEAR` empties it. (Entries from the
Wi-Fi days show as "cart radio heard" / "lost" for the Pi joining and leaving.)

**Transmit power:** at full power (19.5–20 dBm) this board's radio stops being
heard within seconds, so the firmware runs it at 15 dBm (`txp=60`).
`TXP <quarter dBm>` tries another power until the next restart (34 = 8.5 dBm,
68 = 17 dBm).

## Using it

![The remote's screens: Home, Score, GPS, Next tee (here offering the green), Follow, the question when a spot is held on the cart's map, and Drive while driving and after STOP](screens.png)

(Drawn on a PC by the firmware's own screen code, pixel for pixel; the
screen's rounded corners are approximate.)

- **At power-on** the Kwiver logo shows for 6 seconds; tap to skip it. The
  radio and GPS start behind it, so linking isn't delayed, but there's no STOP
  button until it's gone. To change it, replace `logo/kwiver-boot-240x280.png` (240×280)
  and run `python remote/logo/make_logo.py`, which rewrites `src/logo.h`.
- **Top line, on Home only** (the other screens use the room): *Linked* (green) talks to the cart; *Finding
  cart* means the cart's radio bridge hears the remote but the Pi hasn't answered yet;
  *No cart* means the bridge doesn't (cart off, bridge unplugged, out of range); *Not paired*. Then the remote's battery. While the cart is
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
- **Drive** opens by itself the moment the joystick is pushed, over any screen,
  and the cart moves with that same push: forward, back, left and right, faster
  the further you push. The dot shows the stick. *Driving* is green once the
  cart confirms. Let go and the cart stops; 4 s later the screen you were on
  comes back (Home if it was asking a question). A push also takes over from a
  cart that is driving itself.
  After **STOP**, **BACK**, a lost link or the cart stopping itself, it says *Let go, then
  push again*: nothing moves until you do. The stick must also have been seen
  at rest once since power-on, and does nothing while the logo shows. *No
  trolley* means the Pi has no cart to drive.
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

The joystick's rules are in [`src/stick.h`](src/stick.h); test them with
`python remote/sim/test_stick.py` (needs ziglang too).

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

Checked on a real board with a BN-880 and the Pi, while the link was still
Wi-Fi: screen, touch, GPS fix, running on battery, pairing, the link and STOP
reaching the cart. **The ESP-NOW link: the remote's messages reach the radio
bridge on the PC; not yet tried with the bridge on the Pi.** Also not yet checked: STOP against a real
trolley (none is connected, so the remote shows *No trolley*), the battery
percentage against a real discharge, and range on the course.
