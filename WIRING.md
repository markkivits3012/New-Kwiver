# Wiring: Pi, radio bridge, GPS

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
