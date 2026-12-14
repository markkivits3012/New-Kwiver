# Motor controller (ESP32-S3 + two ZS-X11H)

Drives the cart's two hoverboard wheels. An ESP32-S3 DevKitC-1 (the same board
as the radio bridge; the NodeMCU/ESP8266 it was first tested with still builds)
sits between the Pi and two ZS-X11H brushless motor boards, so the wheels stop on their own if
the Pi or the link fails: every drive command lasts 3 s at most unless it's
repeated. For now it's driven from the PC's serial monitor; the Pi comes later.

**Milestone 1:** both wheels forward from the serial monitor, wheels off the
ground.

## Safety first

- **Wheels off the ground** (cart on blocks) until the code is trusted.
- **A fuse in each board's positive battery lead**: the boards have none. Not in
  the negative: if that one blows, the current returns through the signal ground,
  the ESP32 and the PC's USB. **Check the
  power polarity twice**: reversed, it destroys a board.
- A way to cut battery power by hand (switch or connector) within reach.
- Speed is capped at 30% in the firmware (`MAX_PCT`) while testing.
- The battery is 40 V (up to about 42 V charged). LM2596 buck modules are rated
  40 V in: don't run one from it. On the bench the NodeMCU runs from USB.

## Wiring

Our boards are **ZS-X11H V2**. The speed signal is PWM, so it goes to the
**P** pin on the small row along the bottom edge (G S V P G, left to right),
**not** to the `0-5V` screw terminal: that one wants a steady voltage, and PWM
on it only makes the motor hum. P takes 2.5-5 V PWM at 50 Hz-20 kHz, so the
NodeMCU's 3.3 V works directly. Before P does anything:

- **Short the "external PWM" solder pads** under the heatsink (a blob of
  solder across the two empty pads; the maker's picture marks them "usually
  off, external PWM signal input short connected").
- Turn the **blue speed knob fully anticlockwise** (minimum). V2 has no
  jumper cap.

| ESP32-S3 | NodeMCU (old) | Left board | Right board |
|---|---|---|---|
| GPIO4 | D1 | **P** (bottom row, soldered) | |
| GPIO5 | D5 | DIR (screw terminal) | |
| GPIO6 | D7 | BRAKE | |
| GPIO1 | D2 | | **P** |
| GPIO2 | D6 | | DIR |
| GPIO42 | D0 | | BRAKE |
| GPIO7 | – | **S** (bottom row), through a divider | |
| GPIO41 | – | | **S**, through a divider |
| GND | GND | GND | GND |

**S** is the board's speed pulse output. It rests at about 5 V (measured 5.1 V on
the left board), which would damage the S3: put **10k in line and 20k (two 10k in
series) from the S3 pin to GND**, and check the S3 end reads 2.6-3.4 V before
connecting it.

On the S3 the left board's pins are on the left header (4, 5, 6) and the right
board's on the right one (1, 2, 42), seen from above with the USB sockets toward
you. They float
while the chip starts, so fit a **10k from each P line to GND** and a **10k
from each BRAKE line to 3V3**: the wheels stay still and braked until the
firmware runs. The S3 runs from the 5 V supply on its **5V** pin; don't plug
its USB into a PC at the same time (the two supplies would feed each other):
unplug the 5 V to flash it.

The screw terminals on the control side are, top to bottom: 5V (an output:
leave it), 0-5V (unused), GND, DIR, BRAKE (on at 2.5-5 V), STOP (active low;
leave it unconnected).

- **GND to each board's signal ground is required**, or nothing works.
- A 10k resistor from each speed line to GND keeps the wheels still while
  the NodeMCU boots or is unplugged.
- Hall wires (thin): the board's 5-wire plug to the motor's, name to name
  (5V, GND, Ha, Hb, Hc). Phases (thick): **MA green, MB blue, MC yellow**
  worked on the left motor (yellow/green/blue in order needed a push to
  start). With the halls fixed, the right phase order starts the wheel on its
  own, smooth and quiet at low current; try the 6 orders, power off between.
- Test with a supply that can give **5 A or more**: at 800 mA the motor only
  hummed.

## Build, flash, drive

Same PlatformIO setup as the remote (see WORKLOG.md for the Windows details).
On the S3 use the USB port marked **UART**:

```
cd motor
pio run -t upload
pio device monitor
```

That builds for the S3; for the NodeMCU, `pio run -e nodemcu -t upload`.
`pio device list` shows the COM port; add `--upload-port COMx` if there's
more than one board plugged in. Then type, one per line:

| Command | Does |
|---|---|
| `F 20` | both wheels forward at 20% (for 3 s, then slow to a stop) |
| `B 20` | both backward |
| `L 20`, `R -15` | one wheel (negative = backward) |
| `S` | stop and brake now |
| `STATUS` | each wheel's target and current power, its pulse count and pulses per second |
| `Z` | zero the pulse counts (then turn a wheel 10 times by hand and type `STATUS`) |

Start each wheel alone at 10% (`L 10`, then `R 10`). If one turns backward
for "forward", flip its `rev` in `src/main.cpp`. Speed ramps up and down
(0 to 30% in about 0.6 s), and a wheel only reverses after it has stopped.

## Not done yet

- Speed feedback from the boards' hall pulse output (odometry).
- The Pi sending commands over USB, and the remote's STOP stopping the wheels.
- Power from the battery on the cart (needs a buck converter rated for 60 V in;
  the plan is in [`../WIRING.md`](../WIRING.md), "Power").
