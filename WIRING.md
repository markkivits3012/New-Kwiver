# Wiring: Pi, motor controller, radio bridge, GPS, power

What's wired to the Pi's header in the cart's enclosure. The 7" DSI screen
plugs into the Pi's display connector (power, picture and touch on one ribbon),
so the header carries only the Pi's 5 V, the motor controller, the bridge and the GPS. The bridge and GPS sit on pins 27-34, chosen when
the old 5" screen covered pins 1-26.

![Wiring diagram](wiring.svg)

## The Pi's power

From the enclosure's 5 V supply (MW MDR-40-5, 5 V 5 A), not USB-C:

| Pi | 5 V supply | |
|---|---|---|
| pin 2 (5V) | + | 18-20 AWG, short, crimped ends |
| pin 6 (GND) | - | the same |

A second pair, to another 5V and GND pin (such as pins 4 and 14), was added Dec 29
2026: one pair lost 0.19 V and the Pi kept reporting low voltage. Not in the diagram.

**Check the polarity before switching on:** these pins skip the fuse on the USB-C
socket, and don't feed the Pi from both at once.

**Low voltage?** With the map running, measure at the supply's terminals, then
between the ends at pins 2 and 6. Supply low: adjust or replace it. Supply fine but
the Pi end lower by more than 0.1-0.2 V: those two wires or their ends. Aim for
5.0-5.1 V at the Pi; it complains below about 4.6 V. A loose pin 6 also pushes the
Pi's current through the thin GPS and bridge grounds.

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

## Motor controller (ESP32-S3 DevKitC-1) on UART3

| Pi | Motor controller | |
|---|---|---|
| pin 7 (GPIO4, UART3 TX) | GPIO18 (RX) | Pi sends |
| pin 29 (GPIO5, UART3 RX) | GPIO17 (TX) | motor controller sends |
| pin 9 (GND) | GND | |
| | 5V, GND | from the 5 V supply |

No USB on either side: the same S3 pins as the bridge, but **its own board**. On the
Pi it's `/dev/golfmap-motor`, 115200 baud. Keep these three wires short, twisted
together, and away from the motors' thick phase wires. **Never let a motor board's
minus lead come loose with the battery on:** its current would return through
this ground and the Pi. The rest is in [motor/README.md](motor/README.md).

## GPS (Beitian BK-880) on UART5

| Pi | GPS | |
|---|---|---|
| pin 32 (GPIO12, UART5 TX) | RX | Pi sends (optional: the Pi only listens) |
| pin 33 (GPIO13, UART5 RX) | TX | GPS sends |
| pin 34 (GND) | GND | |
| | VCC, GND | from the 5 V supply |
| pin 3 (GPIO2, I2C SDA) | SDA | compass (Jan 2027) |
| pin 5 (GPIO3, I2C SCL) | SCL | compass |

**Before connecting SDA and SCL:** with the GPS powered and those two wires not on the
Pi, measure each to GND. Connect only if both read 3.3 V or less (5 V would harm the Pi).
The Pi has its own pull-ups on pins 3 and 5. **On Mark's BK-880 the SDA and SCL labels were swapped** (Jan 2): "No compass found" with nothing answering on the bus means swap the two wires. I2C is switched on by `pi/gpio-serial.sh`;
`python3 server/compass.py` says which chip it found and shows live readings.

**Where the GPS sits matters for the compass:** away from the wheel motors (strong magnets),
the battery's wires and steel, and level; which way it points doesn't matter (`--front` sets it). 30 cm or more
above the motors is a good start.

On the Pi it's `/dev/gps-uart`, **115200 baud** (gpsd is told the speed:
`pi/gpio-serial.sh`). Go by the labels on the GPS's connector, not the wire
colours.

## Touchscreen (7" DSI, Dec 2026)

800x480, on the Pi's DSI ribbon: nothing on the header. Touch is capacitive
(`generic ft5x06` on the display's own I2C). It replaced the Elecrow 5"
resistive screen, which sat on pins 1-26 with its touch on SPI0
(`dtoverlay=ads7846`); `pi/gpio-serial.sh` switches that overlay off when a
DSI screen is connected.

## Free pins

| Pin | | Pin | |
|---|---|---|---|
| 1 | 3V3 | 2 | in use: 5 V in |
| 3 | GPIO2 (I2C1 SDA) | 4 | 5V |
| 5 | GPIO3 (I2C1 SCL) | 6 | in use: ground |
| 7 | in use: motor controller | 8 | GPIO14 (UART0 TX) |
| 9 | in use: motor controller GND | 10 | GPIO15 (UART0 RX) |
| 11 | GPIO17 | 12 | GPIO18 |
| 13 | GPIO27 | 14 | GND |
| 15 | GPIO22 | 16 | GPIO23 |
| 17 | 3V3 | 18 | GPIO24 |
| 19 | GPIO10 (SPI0 MOSI) | 20 | GND |
| 21 | GPIO9 (SPI0 MISO) | 22 | GPIO25 |
| 23 | GPIO11 (SPI0 SCLK) | 24 | GPIO8 (SPI0 CE0) |
| 25 | GND | 26 | GPIO7 (SPI0 CE1) |
| 29 | in use: motor controller | 31 | GPIO6 |
| 35 | GPIO19 | 36 | GPIO16 |
| 37 | GPIO26 | 38 | GPIO20 |
| 39 | GND | 40 | GPIO21 |

SPI0 (pins 19-26) is on (`dtparam=spi=on`): use those pins for SPI or switch
it off. UART0 (pins 8/10) is the Bluetooth/console UART: leave it for now.
Pins 2 and 4 share the Pi's 5 V input; the screen's power also comes from
there, so don't hang heavy loads on them.

## Rules

- **All grounds joined**: Pi, motor controller, bridge, GPS and the 5 V supply. Without it no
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
- **The 5 V supply must also carry the screen.** The 7" DSI screen draws its
  power through the Pi: under load (Flyover, 3D) on Dec 11 the Pi read
  `0x50005` and ran at 600 MHz instead of 1500, fed on pins 2/6 through 30 AWG
  wire. **Use 18-20 AWG for the Pi's 5 V and ground**, short, with crimped
  ends; 30 AWG loses ~0.4 V at 2 A. With 18 AWG: `0x0` under the same load.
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
