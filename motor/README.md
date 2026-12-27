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

Our boards are **ZS-X11H V2**. **Nothing is soldered onto them**: since the
second pair (Dec 26) the speed goes to the **`0-5V` screw terminal**, smoothed
on the breadboard, and everything else to screw terminals. (The first pair used
the bottom-row **P** pin, which meant a wire soldered into its hole and a solder
blob across the "external PWM" pads; both boards died after more wires were
soldered on. Leave those pads open.)

`0-5V` wants a steady voltage: raw PWM on it only makes the motor hum. A
resistor and capacitor per board turn the S3's 10 kHz PWM into one:

```
S3 GPIO4 --[4.7k]--+-- left board 0-5V          (right: GPIO1 -> right board 0-5V)
                   |
                [10 uF]   electrolytic: stripe / - leg to GND
                   |
                  GND --- board GND and S3 GND
```

The board's input loads it: `0-5V` reads about **0.6 V at 30%** (0.4 V at 20,
0.2 V at 10), so the top speed is limited; fine for walking pace. Turn the
**blue speed knob fully anticlockwise** (minimum).

| ESP32-S3 | Left board | Right board |
|---|---|---|
| GPIO4 | **0-5V**, through 4.7k + 10 uF | |
| GPIO5 | DIR, through an NPN transistor (below) | |
| GPIO6 | BRAKE, through an NPN transistor + pull-up (below) | |
| GPIO1 | | **0-5V**, through 4.7k + 10 uF |
| GPIO2 | | DIR, through an NPN transistor |
| GPIO42 | | BRAKE, through an NPN transistor + pull-up |
| GND | GND | GND |

**DIR needs a transistor on these boards.** DIR is pulled up to 5 V on the board
and reads the S3's 3.3 V as low, so a direct wire leaves each wheel stuck in one
direction (measured Dec 26: DIR switched 3 V / 0 V, the wheel never changed; DIR
left open read 5 V and reversed it). Per board, an NPN (S8050, 2N2222, 2N3904,
BC547; flat face toward you, legs down: E B C):

```
S3 GPIO5 --[4.7k]-- B          (right: GPIO2)
board DIR ---------- C
GND ---------------- E         (board GND and S3 GND)
```

S3 high pulls DIR to 0 V; S3 low lets the board take it to 5 V. The firmware
inverts the pin for it (`DIR_VIA_TRANSISTOR`).

**BRAKE needs one too, plus a pull-up.** At the S3's ~3 V the brakes don't grip;
at 5 V they do (measured Dec 27, right board). Unlike DIR, BRAKE sits at 0 V when
left open, so it needs a resistor up to the board's own 5V terminal:

```
S3 GPIO6 --[4.7k]-- B          (right: GPIO42)
board BRAKE --+----- C
              +--[1k]---- board 5V      (or five 4.7k side by side)
GND ---------------- E         (board GND and S3 GND)
```

BRAKE should read about 4.4 V or more at rest. A single 4.7k pull-up is too weak:
it gave 3.1 V (Dec 27, left board; the board seems to load BRAKE with roughly
8k). With 1k it reads 4.47 V, and the left brake grips and releases (Dec 27). The collector goes to
**BRAKE, never straight to 5V**: that shorts the board's 5V when driving. S3 low, unpowered or resetting = braked (`BRAKE_VIA_TRANSISTOR`).
**Wiring and firmware must match on both boards:** with only one of the two
changed, the brakes release at rest and grip while driving.

GPIO7 and GPIO41 count speed pulses, but **nothing is wired to them yet**
(they pick up noise: ignore their counts). The board's **S** output is a
bottom-row hole too, so the plan is to read **one motor hall wire** instead,
from the breadboard, through a divider (the hall lines are 0-5 V): three 4.7k
in line and a 22k to GND gives ~3.1 V.

(The NodeMCU build, `-e nodemcu`, still uses D1/D5/D7 and D2/D6/D0 for speed,
direction and brake.)

On the S3 the left board's pins are on the left header (4, 5, 6) and the right
board's on the right one (1, 2, 42), seen from above with the USB sockets toward
you. They float
while the chip starts, so fit a **10k (or 4.7k) from GPIO4 and GPIO1 to GND**,
at the S3 side of the 4.7k, and the same from **GPIO6 and GPIO42 to GND** (they went
to 3V3 before the brake transistors): the wheels stay still and braked until the
firmware runs. The S3 runs from the 5 V supply on its **5V** pin; don't plug
its USB into a PC at the same time (the two supplies would feed each other):
unplug the 5 V to flash it.

The screw terminals on the control side are, top to bottom: 5V (an output:
only the BRAKE pull-up uses it), 0-5V (speed, through the 4.7k + 10 uF), GND, DIR, BRAKE (on at 5 V; 3 V isn't enough), STOP (active low;
leave it unconnected).

- **GND to each board's signal ground is required**, or nothing works.
- Hall wires (thin): the board's 5-wire plug to the motor's, name to name
  (5V, GND, Ha, Hb, Hc). Phases (thick): **MA green, MB blue, MC yellow**
  worked on the left motor, on both pairs of boards (yellow/green/blue in
  order needed a push to start). A bad hall contact stops a wheel dead: check
  those first. With the halls fixed, the right phase order starts the wheel on its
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
