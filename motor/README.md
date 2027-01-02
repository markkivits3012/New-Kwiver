# Motor controller (ESP32-S3 + two ZS-X11H)

Drives the cart's two hoverboard wheels. An ESP32-S3 DevKitC-1 (the same board
as the radio bridge; the NodeMCU/ESP8266 it was first tested with still builds)
sits between the Pi and two ZS-X11H brushless motor boards, so the wheels stop on their own if
the Pi or the link fails: every drive command lasts 3 s at most unless it's
repeated (0.6 s from the Pi). The Pi drives it from the remote's joystick over
three wires on its header; the PC's serial monitor still works, for the bench.

**Milestone 1:** both wheels forward from the serial monitor, wheels off the
ground.

## Safety first

- **Wheels off the ground** (cart on blocks) until the code is trusted.
- **A fuse in each board's positive battery lead**: the boards have none. Not in
  the negative: if that one blows, the current returns through the signal ground,
  the ESP32 and the PC's USB. **Check the
  power polarity twice**: reversed, it destroys a board.
- A way to cut battery power by hand (switch or connector) within reach.
- The firmware caps the speed at 4 mph (`MAX_CMPH` in `src/pilink.h`), power typed in the
  monitor (`F`, `B`, `L`, `R`) at 30% (`BENCH_PCT`).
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

**The whole wiring on one page: [wiring.svg](wiring.svg)** (open it in a browser).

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

GPIO7 (left) and GPIO41 (right) count speed pulses from **one motor hall wire**
each: the thin yellow one, tapped on the breadboard and still connected to the
controller. The hall lines are 0-5 V, so each goes through a divider:

```
yellow hall wire --[10k]--[4.7k]--+-- GPIO7 / GPIO41      (or 15k, or three 4.7k)
                                  +--[22k]---- GND
                                  +--[100 nF]- GND        (1 to 100 nF; marked 102 to 104)
```

The junction must switch between about 0 and 3 V, never above 3.3 V: check before
connecting the S3. Left wired and checked Dec 28; the right isn't wired yet, so
ignore its count. The firmware counts a level only once it has held for 0.56 ms.
**15 pulses per wheel turn** (left, measured Dec 28).

### The battery reading

GPIO8 measures the cart's 40 V battery through a divider (S3 only):

```
battery + --[100k]--[100k]--[100k]--[100k]--+-- GPIO8
(after fuse and switch)                     +--[22k]---- GND
                                            +--[0.1 uF]- GND   (+ leg to GPIO8)
```

- 42 V gives 2.19 V at GPIO8, 30 V gives 1.56 V. **Never above 2.4 V: check with a meter
  before connecting GPIO8.** With the power off, the junction to GND should read about
  21k (22k beside the 400k string); much more means the 22k isn't connected, and the
  pin would get far too much.
- Four 100k, not fewer: if one shorts, the pin still gets only 2.9 V.
- The first 100k goes at the battery end of the wire, under heat shrink: a wire that
  then rubs through can only carry about 0.4 mA. The divider draws 0.1 mA from the battery.
- All values chosen from parts on hand (Jan 1; the first plan, four 22k + 4.7k, used a
  scarce 4.7k). The 0.1 uF (100 nF) keeps the reading steady at these resistances: a
  ceramic 104, or the 0.1 uF 50V electrolytic from the kit (+ leg to GPIO8, stripe to
  GND; its small leak is calibrated out, and 1 uF 50V is fine too if it reads jumpy).
- **Calibrate:** compare `STATUS` in the monitor with a meter on the battery, and multiply
  `BATT_SCALE` in `src/main.cpp` by meter / `STATUS`.
- With nothing connected, or under 20 V, there's no reading and the screen shows "–".
- The percent is worked out on the Pi (`BATT_CURVE` in `../server/motorlink.py`) from the
  voltage at rest, since it dips under load. It's a guide: a lithium pack's voltage is
  nearly flat in the middle.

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

## The link to the Pi

A UART on GPIO pins, no USB on either side:

| Pi | S3 | |
|---|---|---|
| pin 7 (GPIO4) | GPIO18 (RX) | Pi sends |
| pin 29 (GPIO5) | GPIO17 (TX) | S3 sends |
| pin 9 (GND) | GND | |

Switch the Pi's pins on once: `sudo bash pi/gpio-serial.sh && sudo reboot`. The map
server finds `/dev/golfmap-motor` when it starts. 115200 baud, one message a line,
each with a checksum (`$<text>*<CRC-16/CCITT, 4 hex digits>`); a line that isn't
whole and intact is ignored. [`src/pilink.h`](src/pilink.h) and
[`../server/motorlink.py`](../server/motorlink.py) must stay in step.

| Message | |
|---|---|
| `V <left> <right>` | Pi: each wheel's speed in 1/100 mph, -400 to 400, + forward; every 0.1 s while driving. `V 0 0` = let go: slow down, then brake |
| `S` | Pi: stop and brake now |
| `M <moving> <left %> <right %> <left mph> <right mph> <ms since start> <fault>` | S3, every 0.2 s: the real power, measured speeds; fault 1 = a powered wheel gave no pulses, and it won't move until let go |
| `B <1/100 V>` | S3, every second: the battery, only while there's a reading |
| `P <left mm> <right mm>` | S3, every 0.2 s: how far each wheel went since the S3 started, + forward (hall pulses signed by the direction the wheel was last driven; `STATUS` shows it too). An S3 or Pi without it ignores it |

- **It stops by itself 0.6 s after the Pi's last command**, whatever the reason. The
  Pi stops it 0.6 s after the remote's last command.
- The Pi says nothing at rest, so commands typed in the USB monitor work
  meanwhile. `STATUS` shows when the Pi last sent a command.
- **The top speed is set on the cart's screen** (Settings → Cart speed, 0.5 to 4 mph, 1.5
  to start with); the Pi scales the stick to it. Raising the limit itself means `MAX_CMPH`
  here and `SPEED_RANGE` in `../server/store.py`.
- The speed is held from the hall pulses, with up to `MAX_PCT` power. The slowest speed it can hold is 0.3 mph: a wheel asked for less goes
  at 0.3, or stops below 0.15. Until a wheel has turned, its power rises quickly (12% a
  second, up to 35%): starting on grass, or turning on the spot, takes far more than the
  bench figure; once it turns, half that extra comes off. It needs **both** hall wires: if
  a powered wheel gives no pulses for 3 s, both stop until the stick is let go.
- **Flash the S3 and update the Pi together.** Until Dec 31 2026 the Pi sent percents
  (`D`); each side ignores the other's old message, so a mismatched pair doesn't move.
- Back is half speed; the stick hard over turns the cart on the spot (left and
  right wheels opposite ways), never faster than 0.6 mph a wheel.
- **Hand driving only.** The cart doesn't know its heading and its GPS is metres
  off, so it can't drive itself, and **the map's keep-out areas don't stop it**: whoever
  holds the stick has to.

**The stick runs both wheels, so check both first** from the monitor (`V 1`; BRAKE about
4.4 V at rest on each), then try the stick with the wheels off the ground.

Test the whole link on a PC, the real firmware against the Pi's real code (needs
ziglang): `python motor/sim/test_link.py`.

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
| `V 1` | hold 1 mph on both wheels (S3 only; needs the hall wires) |
| `V 1 0`, `V 0 -0.5` | left only, right only (negative = backward) |
| `S` | stop and brake now |
| `STATUS` | each wheel's target and current power, its pulse count, speed in mph and the speed asked for; the battery voltage |
| `Z` | zero the pulse counts (then turn a wheel 10 times by hand and type `STATUS`) |

Start each wheel alone at 10% (`L 10`, then `R 10`). If one turns backward
for "forward", flip its `rev` in `src/main.cpp`. Speed ramps up and down
(1% every 20 ms: from 4 mph to a stop takes about 1.4 s), and a wheel only reverses after it has stopped.

`V` goes from 0.3 to 4 mph (`MAX_MPH`), and never past `MAX_PCT`
power. It starts from the measured pulses per percent and trims from there, quickly
until the wheel first turns (up to `START_MAX_PCT`, 35%). If a powered wheel gives no
pulses for 3 s (blocked, or a loose hall wire), both wheels slow to a stop. **Other wheels:** change `WHEEL_IN`, the distance around in inches
(20.25 now, about 31.4 for 10 in ones).

## Not done yet

- Distance travelled from the hall pulses (odometry).
- Speed control tuned with the cart's weight on the wheels.
- Power from the battery on the cart (needs a buck converter rated for 60 V in;
  the plan is in [`../WIRING.md`](../WIRING.md), "Power").
