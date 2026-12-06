# Wiring: Pi, radio bridge, GPS, power

What's wired to the Pi's header in the cart's enclosure. The touchscreen covers
pins 1-26, so everything else is on pins 27-40.

![Wiring diagram](wiring.svg)

## Radio bridge (ESP32-S3 DevKitC-1) on UART2

| Pi | Bridge | |
|---|---|---|
| pin 27 (GPIO0, UART2 TX) | GPIO18 (RX) | Pi sends |
| pin 28 (GPIO1, UART2 RX) | GPIO17 (TX) | bridge sends |
| pin 30 (GND) | GND | |
| | 5V, GND | from the 5 V supply |

An ESP32-C3 SuperMini instead: pin 27 to GPIO20 (RX), pin 28 to GPIO21 (TX).
On the Pi it's `/dev/golfmap-bridge`, 115200 baud. More in
[bridge/README.md](bridge/README.md).

## GPS (Beitian BK-880) on UART5

| Pi | GPS | |
|---|---|---|
| pin 32 (GPIO12, UART5 TX) | RX | Pi sends (optional: the Pi only listens) |
| pin 33 (GPIO13, UART5 RX) | TX | GPS sends |
| pin 34 (GND) | GND | |
| | VCC, GND | from the 5 V supply |
| | SDA, SCL | compass: not connected, ends insulated |

On the Pi it's `/dev/gps-uart`, **115200 baud** (gpsd is told the speed:
`pi/gpio-serial.sh`). Go by the labels on the GPS's connector, not the wire
colours.

## Touchscreen (Elecrow 5", pins 1-26)

Plugs onto the header; nothing to wire. Its touch controller uses SPI0 with
chip select CE1 (GPIO7, pin 26) and the pen line on GPIO25 (pin 22):
`dtoverlay=ads7846,cs=1,penirq=25,...` in `/boot/firmware/config.txt`.

## Free pins

29 (GPIO5), 31 (GPIO6), 35 (GPIO19), 36 (GPIO16), 37 (GPIO26), 38 (GPIO20),
39 (GND), 40 (GPIO21).

## Rules

- **All grounds joined**: Pi, bridge, GPS and the 5 V supply. Without it no
  data gets through (Dec 6: a bridge on its own supply, silent until its ground
  met the Pi's).
- **TX goes to RX.** Swapping a pair back is harmless.
- Data pins are 3.3 V on every board: no resistors, no level shifter.
- On the S3, use the pins marked 17 and 18, not TX/RX (GPIO43/44, the USB
  chip's), and nothing on GPIO35-37 (its memory).
- **The 5 V supply must hold up.** An S3 on a weak one restarts over and over
  (red LED on, green flickering); a Pi on one reports under-voltage
  (`vcgencmd get_throttled`, anything but `0x0`).
- Unplug a board's 5 V before plugging it into a PC's USB.
- Switch the pins on once, on the Pi: `sudo bash pi/gpio-serial.sh && sudo reboot`.

The diagram is drawn by a script; to change it, edit the pin list in
`tools/make_wiring.py` and run `python tools/make_wiring.py wiring.svg`.

## Power (plan, not built yet)

One battery for the whole cart: a Ryobi 40 V, 8 Ah pack (or similar).

![Power diagram](power.svg)

| Part | What to buy | Why |
|---|---|---|
| Main fuse | 40 A, close to the battery | protects the wiring from a short |
| Master switch | battery disconnect or big rocker, 60 V DC, 40 A or more | cuts everything by hand; off in storage |
| Motor relay | 5 V coil, contacts rated **DC** 60 V, 40 A (or a MOSFET switch module of that rating) | the motor boards only get power while the 5 V is up |
| Motor fuses | 20 A, one per motor board | the boards have none |
| 5 V converter | in up to 50 V or more, out 5 V at 5 A or more, with an on/off (enable) input: a Pololu D36V50F5 (5.5-50 V in, 5.5 A, EN pin) fits | 42 V is too much for a 40 V LM2596 module; the Pi, screen, bridge, GPS and motor controller take about 2.5 A, 4.5 A at worst |
| 5 V fuse | 5 A, on the converter's input | |

- **No 36 V converter.** A "40 V" pack is a 36 V battery: 42 V full, about 30 V
  empty. The ZS-X11H boards take 6-60 V, and hoverboard motors are built for
  exactly this battery. A step-down to 36 V couldn't hold 36 V once the pack
  drops below it, would have to carry both motors' current (tens of amps), and
  has nowhere to put the current a braking motor sends back.
- **The button switches a signal, not the power**: it goes to the 5 V
  converter's on/off input. A small button's contacts won't survive 42 V DC
  with the converter's inrush. The enclosure's button is a latching one (stays
  in), which is what this needs. Check which way the converter's input works
  (many are on when left open and off when pulled to ground) and use the
  button's contact that makes "in" mean on. A converter without an on/off
  input (the sealed 36/48 V to 5 V golf-cart ones) needs a small 60 V DC relay
  or MOSFET module on its input, worked by the button.
- **Switching off:** the button drops the 5 V, the relay opens, the motors lose
  power. The Pi loses power without a shutdown; the app is built for that
  (write-tmp, fsync, replace). The converter still draws a little with the
  button off: the master switch is for storage.
- **Relay coil:** a diode across it (stripe to +), and it takes 5 V from the
  rail, not from a Pi pin.
- **Grounds:** each motor board's and the converter's minus go back to the
  battery's minus by their own wires and meet at one point, so motor current
  doesn't flow through the Pi's ground. The data grounds stay joined as above.
- **Check before buying:** whether the pack switches itself off when empty.
  Tool batteries often leave that to the tool; if this one does, add a
  low-voltage cut-off (about 30 V) so the cart can't run it flat.
- **5 V must hold up** under the Pi, screen, bridge and GPS together (Dec 6:
  under-voltage on the old module). Short, thick leads; `vcgencmd
  get_throttled` should stay `0x0`.

Drawn by `tools/make_power.py` (`python tools/make_power.py power.svg`).
