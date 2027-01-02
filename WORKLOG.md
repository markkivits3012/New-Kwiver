# Work log

Where things stand, so work can pick up on another computer. Newest first.
Update it at the end of a working session (what changed, what's untested,
what's next). Details belong in the docs it links to; keep this short.

## Self-driving, step 1: the compass, Jan 2 2027 (wired and calibrated on the cart)

- Mark chose the compass first (heading standing still); target "within a few metres",
  so today's GPS, no RTK yet. Still missing before it drives itself: a hardware emergency
  stop, wheel pulses to the Pi, the steering code, then obstacle sensing.
- `server/compass.py`: finds the BK-880's chip (QMC5883L / QMC5883P / IST8310 / HMC5883L),
  live readings, `--calibrate` (turn right, two circles, 60 s), `--front DEG`; saves
  `/var/lib/golf-map/compass.json`. Not in the server yet. `pi/gpio-serial.sh` switches
  I2C on. Wiring: SDA pin 3, SCL pin 5, check both are 3.3 V first ([WIRING.md](WIRING.md)).
  `wiring.svg` not updated.
- Tested on the PC with a simulated chip only (both mounting ways: under 1 deg error).
- **On the cart, Jan 2:** QMC5883L at 0x0D. The GPS's SDA/SCL labels were swapped.
  Calibrated: offsets 400 / -376, axes 590 / 596 (0.99), sign -1, front set at 180.
  Mark checked N/E/S/W against his phone: "looks good". Standing still the heading holds
  within 1 deg; **driving swings it about +-25 deg** (motor current, GPS only 30 cm from
  the wheels; the real cart mounts it higher). So: trust the compass only when stopped,
  GPS track and wheel pulses while moving. Re-calibrate after moving the GPS.
- Progress line can show a wild figure in the first 2 s (fit on a small arc); harmless.
- **In the map server (Jan 2, on the Pi, a9235d5):** indoors `/api/trolley` gives a heading
  when stopped, `null` while driving, and it follows turns (Mark: "everything looks good").
  The arrow on the map still to be seen outside with a GPS fix.
  Details: `compass.Reader` reads it 5x a second
  in the background (re-reads compass.json after --calibrate/--front, retries if the chip
  goes missing); `MotorTrolley` reports `heading` only when the S3 says not moving and
  1 s after (`STILL_S`). Blue arrow on the GPS dot. Service: `DeviceAllow=char-i2c`,
  group `i2c` (update.sh/install.sh make sure it exists, load i2c-dev). Tested on the PC:
  reader and the still-only rule with a fake chip, the arrow at 800x480 with a faked
  stream (45 deg on hole 1, up = 252: points down-right, correct).
- `motor/sim/test_link.py`: 4 battery-percent checks fail, also before this change
  (expectations older than the Jan 1 BATT_SCALE / curve). Fix the test or the numbers.
- **Next:** wheel pulses to the Pi, then steering in the simulator.

## Self-drive: no 30 m limit, Jan 2 2027

- Mark: hard to zoom in enough to pick a spot under 30 m, and at 1 mph it's easy to
  stop. `SELF_MAX_GOAL_M` removed: the gate's `MAX_GOAL_M` (800 m) applies. Speed cap
  (1 mph) and all stop reasons unchanged. test_selfdrive: 120 m allowed, 900 m refused.

## First self-drive try on the course: "a wheel isn't turning", Jan 2 2027 (fixed, PC only)

- Mark at Tashua, self-drive `course`: hold, Send cart, GO all worked; then a faint buzz
  and "a wheel isn't turning"; the remote still drove. Cause: the drive began by turning
  on the spot at 0.6 mph a wheel; the S3 starts from the bench's PPS_PER_PCT (about 10%)
  and trimmed 3%/s after 0.5 s, so on grass, tyres scrubbing, the wheels never turned and
  the 2 s no-pulse stop fired. (The remote's own spin is also 0.6 mph; Mark drove forward.)
- S3: until a wheel has given 2 pulses, trim +12%/s up to 35% power (`START_STEP`,
  `START_MAX_PCT`; capped since a loose hall wire looks the same and the wheel really
  turns); once it turns, half the extra comes off; trim down up to 10%/s when well over;
  `NO_PULSE_MS` 3 s. test_link: simulated sticking wheels (argv 4, % to break away): 25%
  stick, spin at 0.6 and creep at 0.3 both get going (old firmware: both "a wheel isn't
  turning", as on the course); hall wire off still stops, power never over 35%.
- Pi: steer.py turns in a forward arc (outer wheel at the top speed, inner 0.4 mph).
  test_steer all pass (one 3% slip seed 7.0 m: GPS 3.8 m off as it stopped);
  test_selfdrive all pass.
- **Needs both:** flash the S3 and update the Pi. Then try again on grass.

## Course list didn't show a newly installed course, Jan 2 2027 (fixed, PC only)

- Mark: TPC River Highlands "installed" but wasn't in the course selector. The screen
  loaded the list at start and refreshed it only while Settings > Course updates was open
  and caught a checking -> done change; a quick check, or one the cart made by itself,
  was missed until the map restarted. Now `listInstalled()` in menus.js refreshes on any
  new install (its time), from the Settings poll and the 20 s background watch. Tested
  with a stand-in site: menu 7 -> 8 courses with no restart. If TPC still isn't listed
  after a reboot, it's something else (check downloads.json, /api/courses on the Pi).

## Self-driving, step 4: connected to the real cart, behind a switch, Jan 2 2027 (PC only)

- `pi/self-drive.sh field|course|off` writes `/var/lib/golf-map/self-drive` and restarts
  the server; default off (every go-to refused, as before). `field`: no keep-out map, only
  the distance. `course`: KeepOut for the course showing; the spot legal and the straight
  line clear (`k.clear`), since steer.py drives straight.
- `MotorTrolley(self_drive=True)`: goto starts `steer.Steer` at 1 mph max
  (`SELF_MAX_MPH`, Settings can only lower it), 30 m max (`max_goal_m`); a `_steering`
  thread at 10 Hz. Stops: STOP, the stick (hand takes over), screen heartbeat gone 3 s
  (`BEAT_S`), no wheel distances, steering silent 0.6 s, motor restart/fault, and all of
  steer.py's. Refuses to start without P lines (old S3 firmware). Status has `self`,
  `goal`, `label`.
- Gate: `max_goal_m`, `straight_only` (named targets refused), no keep-out map = distance
  only; the real cart's gate now knows whether the remote is linked.
- Screen: hold-to-send when `trolley.self`; goal ring for the real cart; speed note.
- Tested on the PC: `motor/sim/test_selfdrive.py` (real gate + MotorTrolley + steer.py,
  simulated cart, real time): off refuses; held spot + GO drives, arrives 2.0 m off at
  1.00 mph max with Settings at 3; 45 m / Next tee / no GPS refused; STOP (brakes),
  screen quiet, stick takeover, GPS lost all stop it. Screen at 800x480 (faked stream):
  Send cart only with self-drive on, STOP "Driving" and the goal ring while driving.
  test_steer all pass; test_link the same 4 old battery failures.
- `course` mode: the straight-line check starts 4 m out (`START_FREE_M`: the cart often
  stands by a tee or green, GPS a metre or two off); a keep-out map that fails to load
  turns self-drive off, the map still starts. Tashua KeepOut builds in 0.2 s on the PC;
  from fairway spots on holes 1-6, 5-12 of 12 directions 20 m out are allowed; tee box
  and green refused.
- Mark is testing on the course without a PC: `course` mode switched on at home.
- **First field test (not done):** empty area, `sudo bash tashua-golf-map/pi/self-drive.sh
  field`, good GPS (the screen's "±N yds" small), compass calibrated where the GPS sits,
  spots 10-20 m away, Mark beside it with the remote; power switch as the last resort
  (cuts the brakes too: it rolls). `off` afterwards.

## Self-driving, step 3: drive to a point, in the simulator, Jan 2 2027 (PC only)

- `server/steer.py` (pure logic, not connected: the real cart still refuses every
  go-to). Pose: wheels' path between fixes, pulled 15% toward each GPS fix; heading =
  compass at standstill, then the wheels' heading turned to fit the GPS path of the
  last 4 m (chord angle; takes out slip, uneven tyres, a wrong wheel spacing). Steer:
  settle 1.5 s, read compass, turn on the spot (0.6 mph a wheel) to within 12 deg,
  drive (slows inside 6 m, no wheel over the speed setting), re-turn if 50 deg off;
  arrived within 1 m, or within 3 m once past or no closer for 4 s.
  Stops with a reason: GPS lost (2 s), too rough (> 5 m), jumps (> 8 m), not closer
  by 1 m in 12 s, driven > 1.5x the distance + 10 m, no compass, couldn't face it.
- First tries (GPS track correcting the wheels' heading, then learning a drift)
  failed with slip; the chord fit is what works.
- `motor/sim/test_steer.py` (+ `--plot`): 40 seeded runs per case, all pass. GPS
  wandering 1.5 m: median 2-2.7 m from the goal, worst 5.5; 3% / 5% slip, compass
  20 deg off, spacing +-15%, 3 mph, 150 m: all arrive within 6 m. GPS wandering 3 m:
  worst 11.6 m. The misses are the GPS's own error, not the steering.
- Wheel spacing (`TRACK_M`): **0.50 m on the test rig** (Mark, Jan 2); re-measure on the
  real cart.
- **Next:** connect it: `MotorTrolley.goto` runs Steer at 10 Hz behind the gate, off
  unless switched on (a setting or a flag), first field test in an empty area.

## Self-driving, step 2: wheel distances to the Pi, Jan 2 2027 (on the cart, 21cedb6)

- S3 sends `P <left mm> <right mm>` every 0.2 s, a line of its own (S3 and Pi can be
  updated separately). Pulses are signed by the direction each wheel was last driven
  (it only reverses after standing still); pushed backward by hand unpowered, it counts
  wrong. `motorlink` puts metres in the status as `"odo": [left, right]`, None when stale.
- `motor/sim/test_link.py`: new checks pass (3 s forward at 1.5 mph: 1.99 / 1.99 m;
  back at half speed: -1.0 / -0.96; spin right: +0.79 / -0.79; still: no change). The
  same 4 old battery checks still fail.
- **On the cart, Jan 2:** S3 flashed, Pi updated. Driven over a 7 m mark (a little past
  it): odo 7.544 / 7.51 m, wheels within 0.5% of each other. Read with
  `curl -sN --max-time 3 http://localhost:8080/api/trolley | grep -o '"odo": \[[^]]*\]'`.
  A stopped-exactly-at-the-mark run would check WHEEL_IN; not needed for now.

## GPS accuracy on the home screen, Jan 2 2027 (simulator only)

- Under the GPS dot: "No fix yet", or "±N yds" from gpsd's `eph` once there's a fix.
  Checked at 800x480 with the simulator and with no GPS; real accuracy only on the Pi.

## Cart checks for course updates by itself, Jan 2 2027 (simulator only)

- Mark asked for course edits on the admin site (e.g. cart stops) to reach a paired cart.
  Still a pull: publish on the admin site; the cart now checks by itself (1 min after
  start, then every 15 min, every 5 while unreachable) and installs. If the course on
  screen changed, a "Course updated" banner offers Restart (asks first) / Not now.
  Never switches on its own. Details: [DELIVERY.md](DELIVERY.md) section 4.
- Code: `Updater.start_auto()` in `server/updates.py` (quiet when nothing new or no
  Wi-Fi), `#updbanner` in `app/index.html`, `watchUpdates()` in `app/menus.js`.
- **Tested on the PC** with a stand-in site: installs v1 then v2 by itself, quiet when
  nothing new or unreachable, manual check still works, banner at 800x480 clear of
  Flyover and the hole header, Not now stays dismissed, Restart reloads the course.
- **Untested:** on the Pi against admin.kwivergolf.com (publish a course, wait ≤15 min).

## Cart battery reading, Dec 31 2026 (works: 96% on the Pi, Jan 1)

- **Four 100k + 22k** + 0.1 uF (the kit's electrolytic, + to GPIO8) into **GPIO8** on the motor S3 (changed Jan 1 from four
  22k + 4.7k to keep the few 4.7k; `BATT_SCALE` to match): wiring, the checks before
  connecting it and calibration are in [motor/README.md](motor/README.md), "The battery reading".
- The S3 sends volts in a message of its own, so S3 and Pi needn't be updated together.
- **Jan 1: wired, flashed, calibrated, on the Pi.** Junction read 2.18 V on a full pack
  (meter 41.6 V) before GPIO8 was connected. The S3 first said 41.05 V; `BATT_SCALE`
  corrected to **19.44** (a5786f8), now 41.62 V. The Pi's home page shows **96%**.
- **Updating the Pi over SSH works** (home network, no USB stick). On the PC:
  `python tools\make_update.py %TEMP%` then `scp %TEMP%\golfmap-update.tgz fampi@kwiver.local:`;
  on the Pi: `rm -rf tashua-golf-map && tar xzf golfmap-update.tgz`, check with
  `grep -c BATT_CURVE tashua-golf-map/server/motorlink.py` (or any new name) that it's the
  new code, then `sudo bash tashua-golf-map/pi/update.sh && sudo reboot`. The first try
  installed an old unpacked copy: always `rm -rf` before `tar`, and keep PC commands out of
  the SSH window. Check what the Pi hears: `curl -sN --max-time 3
  http://localhost:8080/api/trolley | head -2` (`"volts"`, `"battery"`).

## New home page, Dec 31 2026 (on the Pi and working)

- From Mark's marked-up screenshot. The cart bar over the map is gone: **STOP takes the
  Score button's place while the cart moves** and for 3 s after, and stays if contact is
  lost on the move. If the cart stops by itself, a message says why.
- Score button shows to par, holes played, gross and net. GPS / cart / remote dots with
  icons and batteries; map credits on Menu and Settings; Flyover and 3D the same size.
- On the cart: looks right, and the new on-screen STOP stops the wheels (Dec 31).
- Added to the mockup: **From tee** when there's no position; the stroke index under the hole number.
- **Next tee, Green side and Come to me are off the screen** (they only ever worked with the
  mock trolley; the server still takes them). Hold the map, or Next tee on the remote.

## Cart speed setting, Dec 31 2026 (on the Pi and the S3; driven at 3 mph)

- **Settings → Cart speed:** top speed with the joystick (0.5 to 4 mph) and driving itself
  (0.5 to 3), in steps of 0.5; both start at 1.5. Saved in `player.json` (`"speeds"`), used at once.
- Self-drive's is only used by the mock trolley until the real cart can drive itself.
- The Pi now sends mph (`V`), not percent (`D`): **flash the S3 and update the Pi
  together**, a mismatched pair doesn't move. The S3 itself refuses more than 4 mph;
  power cap 90% when holding a speed (was 30%), 30% for typed `F`/`B`/`L`/`R`.
- Turning on the spot stays at 0.6 mph a wheel at any setting.
- The cart drove well on the ground at 1.5 mph (Dec 31). Bench, wheels off the
  ground, pulses per 3 s run, left / right: `V 2` 76 / 76, `V 3` 116 / 114, `V 4` 157 / 155
  (78 / 117 / 156 expected).
- **Stopping at 3 mph is smooth**, on the ground and off it (Dec 31): the brake isn't
  strong, so STOP needs no softening.
- **Next:** measure the stopping distance at 3 mph, and see on a gentle slope whether the
  brake holds the cart still, and slows it going down. Then 3.5 and 4 mph.

## Pi to motor controller link, Dec 31 2026 (works: the remote drives the cart)

- **Three wires, no USB:** Pi pin 7 -> S3 GPIO18, pin 29 <- S3 GPIO17, pin 9 = GND
  (UART3, `/dev/golfmap-motor`). [WIRING.md](WIRING.md), messages in
  [motor/README.md](motor/README.md).
- The remote's joystick drives both wheels: `server/motorlink.py` behind the usual gate.
  Checksummed lines; the S3 stops 0.6 s after the Pi's last command, the Pi 0.6 s
  after the remote's. STOP brakes at once. Hand driving only: every go-to is
  refused, and the keep-out map does **not** stop it.
- **Full stick = 1.5 mph, held** (now a setting, see above); half that in reverse,
  0.6 mph each way turning on the spot. A light push gives 0.3 mph, the slowest it can hold.
- **Dec 31: wired, on the Pi and the S3, and driven with the remote's stick.** At first
  the Pi heard the S3 but couldn't send: pin 7 read 0 V even with its pull-up on
  (`pinctrl get 4`; at rest it should be `hi`). It was a loose connection.
- Tested on the PC: the real firmware against the Pi's real code
  (`motor/sim/test_link.py`), the screen; the serial code on the Pi with a fake port.
- **Bench, Dec 29 (wheels off the ground, from the S3's monitor):**
  - **Right brake works** with its S8050 in (the S8550 is out): BRAKE 4.4 V at
    rest, 0 V while driving, grips at rest. Both brakes done.
  - **Right hall feedback in** (same divider as the left, into GPIO41).
  - **Speed control on both wheels:** pulses per 3 s run, left / right: `V 0.5`
    15 / 15, `V 1` 36 / 35, `V 1.5` 55 / 55 (about 20 / 39 / 59 at full speed
    for 3 s; the ramp takes some). Both within one pulse of each other.
- **Stops checked on the real cart, Dec 31:** STOP, the Pi's wire pulled and the remote
  switched off, each while driving: it stopped every time. The three wires are secured.

## Hold the map to send the cart, Dec 29 2026

- Hold 1 s -> pin and **Send cart** -> the remote asks -> GO on the remote starts it.
  The Pi holds the request (`TrolleyGate`: `check`, `ask`, `unask`, `answer`) and
  refuses a map point any other way; the old **To marker** button is gone.
- Also fixed: a STOP that came while a route was being planned (Next tee and Green
  too) was overridden when the planning finished. Now STOP wins.
- Tested on the PC only: the screen with the mock trolley and remote, the rules, the
  remote's screen code. On the Pi since 11:13 (b8a4e66; the remote
  still links), but it has no trolley, so there the hold stays hidden until a real
  one is connected. The remote has the new firmware
  (flashed Dec 29, links fine); its question is untested on the real screen, as
  only a cart can bring it up.
- The remote doesn't buzz: no buzzer pin is set up in `remote/src/board.h`.
- Before a real cart drives itself: Pi -> motor speed commands, better positioning
  (RTK), a heading at standstill, obstacle sensing, a physical emergency stop.
  First drives: straight lines in an empty field, someone beside it on STOP.

## Pinch to zoom, Dec 29 2026

- Map: pinch zooms (0.5x the whole hole to 6 px/m), one finger drags once zoomed,
  the recenter button resets; so do 10 s untouched (`RECENTER_MS`), a hole change,
  a flyover and 3D. A tap still measures.
- The screen tracks 10 fingers, but Raspberry Pi OS makes labwc turn its touches
  into mouse clicks. `pi/multitouch.sh` overrides that in the desktop user's
  `rc.xml`; no sudo, works at once, `--undo`.
- Tested with simulated fingers at 800x480, and the script on a copy of the Pi's
  settings. All of it is on the Pi since 10:45 and working there.

## Map style: satellite or drawn, Dec 29 2026

- **Settings → Map**: Satellite (photo) or Drawn (the shapes shown before the photo
  loads), saved in `player.json` (`"map"`). 3D view and 3D flyovers keep the photo.
- On the Pi since 09:36 and working there.
- To judge outside in the sun; if it's too dark, brighten `STYLE` in `app/app.js`.

## Kwiver logo at startup, Dec 29 2026 (done; in use on the Pi)

- `pi/boot-splash.sh`: rainbow and Plymouth off, our logo painted by
  `pi/splash/hold.py`, wallpaper, and a cover (`pi/splash/cover.py`, started by
  `kiosk.sh`) until Chromium opens. No internet needed.
- **The first version (596fe46) stopped the Pi from starting.** It dropped
  `console=tty1`, as Raspberry Pi's own tool does; the serial port is off here
  (`8250.nr_uarts=0`, no ttyS0), so that left no console, and the initramfs hands
  over through `/dev/console`. Repaired by hand on the card (Pi runs again, on a
  plain `cmdline.txt` with startup text showing). Never remove `console=tty1`.
- Now it's a **trial first**: run it, `sudo reboot "0 tryboot"`, and only after a
  good start `--keep`. A failed trial is undone by unplugging. `--undo` reverses
  it all.
- **First trial (07:12): started fine, but the logo came late.** From the video:
  blank lit screen until 33 s, with file-check, cloud-init and low-voltage text,
  then the logo for 10 s, a white flash, and the map at 46 s. Two causes:
  - The Pi's kernel (6.18.50, Sep 11) hides the logo when `quiet` is on; Raspberry
    Pi changed that on Oct 23. Now `quiet loglevel=5`, which gets past it.
  - The display driver wipes the screen at ~7.4 s. `pi/splash/hold.py`
    (`golfmap-splash.service`) now paints the logo until the desktop has the screen.
- **Second trial (07:30): stuck on the logo, the desktop never opened.** `hold.py`
  put the text screen in graphics mode, and the kernel ignores screen switches in
  that mode. Now it makes the text navy and repaints instead; checked on the Pi's
  real screen (text and a full reset leave the logo untouched).
- **Third trial (07:35): nothing on the screen, unplugged.** It left no log, so the
  cause isn't proven. Suspect: the kernel's own logo (`fullscreen_logo=1`), which
  `loglevel=5` had made it draw for the first time; before Raspberry Pi's Oct 18
  2026 fixes it draws from freed memory. Dropped: `hold.py` paints earlier instead.
- **Fourth trial (07:42): works.** A line or two of text, the logo from ~7 s after
  Linux starts, a couple of flashes, the map. Log is clean, nothing failed. The
  flashes: the display driver starting (0.5 s dark), the desktop taking over, and
  Chromium's white first page.
- **Permanent since 07:46** (`--keep`); an ordinary restart and a start from
  fully powered off both show the logo and open the map. If the Pi ever won't
  start: SD card in a PC, `cmdline.txt.before-splash` over `cmdline.txt`, with
  ` plymouth.enable=0` added to its line.
- **Low voltage: much better, still borderline** (Dec 29, 10:18). Measured 5.1 V at
  the supply, 4.91 V at the Pi: the loss was in the wires and their ends. Redoing
  the ends didn't help (all four cores busy: low about 2/3 of a minute, slowed to
  600 MHz). A **second pair of wires** did: no dip at startup, four short dips in
  2 minutes of full load, mostly at 1500 MHz.
- **Next for the voltage:** measure under load at the supply and at the Pi's second
  pair. Supply under 5.0 V: it sags. Pi more than 0.1 V lower: still a poor joint.
  Both fine: turn the supply up to 5.2 V, no higher. To load the Pi:
  `for i in 1 2 3 4; do timeout 300 sh -c 'while :; do :; done' & done`
- **GPS was silent: its wire had come loose**, reseated, data again (no satellites
  indoors). Quick test for a dead line: `pinctrl set 13 pd; pinctrl get 13` (`lo` =
  nothing connected or no power), then `pinctrl set 13 pu`. Bridge and remote fine.
- `wiring.svg` redrawn: the Pi's 5 V on pins 2/6, pin positions, where to measure.
- Motors wait for the S8050s and 10 uF capacitors (not here yet).

## PICK UP HERE (motors): both wheels running on the new boards, Dec 26 2026

- **Two new ZS-X11H V2 boards, nothing soldered on them.** Speed goes to each
  board's **`0-5V` screw terminal** through **4.7k in line + 10 uF to GND** on
  the breadboard (smooths the S3's PWM into a steady voltage; raw PWM there only
  hums). DIR, BRAKE, GND on screw terminals; "external PWM" pads left open.
  Wiring in [motor/README.md](motor/README.md). No firmware change.
- **Both wheels respond** to `L`/`R` 10, 20, 30 and run together on `F 10/20/30`
  (40 V Ryobi, wheels off the ground).
- `0-5V` reads ~**0.6 V at 30%** (0.4 at 20, 0.2 at 10): the board's input
  loads the 4.7k, so top speed is limited (fine for walking pace).
- At `L 10` the wheel can be **stopped by hand**: the board sets voltage, not
  speed. Speed control (planned `V` in mph) fixes this. Don't hold a driven
  wheel: these boards' stall protection can cut it until the battery is
  power-cycled (that was first suspected when the left went dead; it turned
  out to be a **bad hall-wire contact**, fixed by rewiring).
- Seen once: a **quarter turn of the left wheel when the S3's USB was
  plugged in**. The startup resistors (GPIO4/1 to GND, GPIO6/42 to 3V3) are
  meant to stop that: **check it's gone** (battery on, plug USB / tap RESET).
- **Brakes don't feel stiff** at rest on the new boards, though the firmware
  reports "braked": measure BRAKE to GND at rest (~3.2 V expected). These may
  only brake hard while moving.
- Monitor: from the repo root PlatformIO opens at 9600: add `--baud 115200
  --echo` (or run it from `motor/`), plus `--rts 0 --dtr 0`. S3 was on COM31.
- **DIR doesn't work from the S3 on these boards:** each wheel turned one way
  whatever the command (left clockwise, right anticlockwise). DIR measured 3 V /
  0 V from the S3 as intended, but the board pulls DIR to 5 V and reads 3 V as
  low; DIR left open read 5 V and reversed the wheel. Fix: an **S8050 NPN per
  board** (S3 pin via 4.7k to base, collector to DIR, emitter to GND), and the
  firmware inverts the DIR pin (`DIR_VIA_TRANSISTOR`). The "right runs backward"
  seen first was this. With the transistors in, **DIR at 0 V = forward on both
  boards**, so both wheels' `rev` is true (with the inverted pin). The `B` mix-up (left forward, right
  backward) was the same cause. Check BRAKE the same way (it may want 5 V too).
- **Confirmed on the boards (7554b56, Dec 26):** `L 10` / `R 10` forward,
  `F 10` both forward, `B 10` both backward, `S` stops mid-run. Directions
  change reliably when each wheel stops between commands.
- **Pick up tomorrow (Dec 27), in this order:**
  1. **Brakes: BRAKE needs 5 V** (Dec 27: right wheel much stiffer with BRAKE
     jumpered to the board's 5V; the S3 gives it ~3 V). Left open it sits at
     0 V, so it needs an NPN **and** a pull-up to the board's 5V: circuit in
     [motor/README.md](motor/README.md). The 10k on GPIO6 / 42 moves from 3V3
     to GND. Firmware inverts the pin (`BRAKE_VIA_TRANSISTOR`): transistors wired
     and firmware flashed Dec 27. **Left
     brake works: grips at rest (BRAKE 4.47 V, 1k pull-up), releases when
     driven** (wheels off the ground). **Right: 1.12 V, because its transistor is an S8550 (PNP)**, not
     an S8050: same look, wrong type. S8050s and 10 uF caps (speed lines
     have 1 uF now) ordered Dec 27; leave the S8550 out meanwhile. No `R` or `F` commands until right BRAKE reads ~4.4 V at rest.
     Never change one without the other: the brakes would release at rest and
     grip while driving.
  2. Startup twitch: battery on, plug the S3's USB / tap RESET a few times;
     neither wheel may move.
     **Left passed Dec 27** (RESET, and S3 USB unplugged / replugged with the
     battery on). Right: repeat once its S8050 is in.
  3. **Speed feedback** (next item), then speed control in mph.
- **Then a PCB for the motor controller (decided Dec 26)**, once the brake
  and hall-feedback circuits are proven on the breadboard:
  - two-layer, **surface-mount** parts fitted by the board maker (JLCPCB /
    PCBWay); through-hole only for headers and screw terminals; no size limit
  - the **ESP32-S3 DevKitC-1 plugs into female headers** (still swappable,
    flashed over USB)
  - **powered from the 40 V battery**: fuse, reverse-polarity protection, and
    an **on-board 5 V buck regulator rated 60 V+ in** (instead of a module) to
    the S3's 5V pin; a diode or a printed warning so the PC's USB and the board
    don't feed each other
  - per controller: 0-5V speed filter (4.7k + 10 uF), DIR via an NPN, BRAKE via
    an NPN + pull-up to the controller's 5V, startup resistors to GND; per motor a hall-feedback
    input (divider + ~1 nF); screw terminals for battery, controllers and hall
    taps
  - deliverables: schematic first for review, then the layout and the
    maker's manufacturing files
- **Next: speed feedback** from one hall wire per motor (divider in
  [motor/README.md](motor/README.md)). Left divider wired, switches 0 / 3 V
  (Dec 28), noise filter flashed. **15 pulses per wheel turn** (150 over 10
  turns by hand), and the count holds with the motor running (`L 10`: 16 pulses,
  ~1.1 turns seen). That's 1.35 in per pulse on today's wheels (20.25 in
  around), ~2.09 in on 10 in ones. `L 10` turned 2.6 times on the old boards, so
  old speed figures don't carry over. Left, unloaded:
  about 8 / 16 / 24 pulses/s at `L 10` / `20` / `30` (read in steps of 4).
  **Speed control in mph (`V`) works on the left wheel, unloaded (Dec 28):** asked
  0.5 / 1 / 1.5 / -1, got 0.53 / 0.95 / 1.50 / 0.99 mph at 11 / 17 / 25 / 17%.
  Backspace in the monitor used to reach the S3 as part of the command (a
  corrected `V` ran as 0): fixed and flashed. Next: right
  S8050 and divider, then tuning under load on the ground.

## Kwiver website, Dec 22 2026 (built, not on the server yet)

`website/`: public page for kwivergolf.com and the owner area (carts, course
requests, pairing codes; staff make invite and reset links). Setup is
`deploy/setup-website.sh`; steps in [HOSTING.md](HOSTING.md), "The Kwiver website".

- **Decided:** full website replacing GoDaddy's Coming Soon page; owners by
  invitation only; no email from the site at first.
- **Tested on the PC** against a scratch admin site: accounts, invites, resets,
  lockout, owners kept apart, request › approve › pair › decline, and the pages
  in Chrome at desktop and phone width.
- **Not tested:** `setup-website.sh` and the service on the Ubuntu machine
  (syntax and key handling only), through the tunnel, with a real cart.
- **Next (at home):** run the setup, try it at `new.kwivergolf.com`, then
  switch kwivergolf.com over. Mark to check the public page's wording (a
  draft written from the README) and supply photos of the cart if wanted.

## Admin site going public: admin.kwivergolf.com via Cloudflare Tunnel, Dec 21-22 2026

The admin server moved home: Ubuntu machine at **192.168.4.186** (home
network; from the office it's only reachable once the tunnel is up). Plan:
`https://admin.kwivergolf.com` through a **Cloudflare Tunnel** (cloudflared on
the machine connects out to Cloudflare: no router ports, home IP hidden,
HTTPS from Cloudflare). Steps in [HOSTING.md](HOSTING.md), "At home without
opening ports: Cloudflare Tunnel".

- **Code (5641c4a), tested on a local copy only:** builder.py takes a
  visitor's address from `CF-Connecting-IP` (so the 10-wrong-passwords
  lockout is per visitor, not everyone behind the tunnel) and marks the
  session cookie Secure only for HTTPS visitors (`X-Forwarded-Proto`), so
  sign-in works through the tunnel and at home over http. setup-admin.sh
  (`lan`): Caddy strips `CF-Connecting-IP`.
- **Server updated to 5641c4a (Dec 22):** SSH user `kwiver`, host
  `kwiver-course-manager` (192.168.4.186). Copied with `git archive` + `scp`,
  then `sudo bash kwiver/deploy/setup-admin.sh lan`; `CF-Connecting-IP` is in
  `/opt/kwiver-admin/builder/builder.py` and `/etc/caddy/Caddyfile`.
- **Tunnel up (Dec 22):** Cloudflare Zero Trust tunnel `kwiver-admin`,
  **Healthy**, one replica on `kwiver-course-manager`. `cloudflared` came from
  Cloudflare's .deb (Ubuntu "resolute" has no apt package without Cloudflare's
  repo): `curl -L -o cloudflared.deb
  https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64.deb
  && sudo dpkg -i cloudflared.deb`, then the dashboard's `sudo cloudflared
  service install <token>` (runs at boot as `cloudflared.service`). The first
  tunnel's token got pasted into a chat: that tunnel was to be deleted and a
  fresh one made. Confirmed Dec 22: only the new tunnel exists.
- **DNS moved from GoDaddy to Cloudflare (Dec 22):** domain still registered
  at GoDaddy; nameservers changed to Cloudflare's. Cloudflare's zone has all
  17 records, all **DNS only** (grey cloud), checked against GoDaddy's:
  - website (GoDaddy Website Builder): `A @ 76.223.105.230` and
    `A @ 13.248.243.5` (GoDaddy's "WebsiteBuilder Site" shortcut doesn't
    carry over; these are what it resolved to), `CNAME www -> kwivergolf.com`
  - email is **Microsoft 365 via GoDaddy**: MX `kwivergolf-com.mail.protection.outlook.com`
    (0), TXT `NETORGFT21335114.onmicrosoft.com`, SPF `v=spf1 include:secureserver.net -all`,
    `_dmarc`, DKIM `selector1/2._domainkey`, autodiscover, msoid, lyncdiscover,
    sip, SRV `_sip._tls` and `_sipfederationtls._tcp` (priority 100), `email`,
    `_domainconnect`. Email records must stay grey: proxied breaks Outlook/DKIM.
- **Domain active on Cloudflare** (Dec 22, dashboard: "Your domain is now
  protected by Cloudflare").
- **Next:**
  1. (done, Dec 22: the website loads, email sends and receives)
  2. (done: tunnel)
  3. (done: route added; https://admin.kwivergolf.com answers from the
     office, Dec 22)
  4. From a phone off Wi-Fi: `https://admin.kwivergolf.com` shows the
     sign-in page and signing in works.
  5. (done, Dec 22) The Pi (192.168.1.97, office) points at
     https://admin.kwivergolf.com, still paired, and downloaded Fairchild Red
     (7.3 MB) through it. Needed a fix: Cloudflare refuses Python's default
     `User-Agent` (403, error 1010), so `server/updates.py` sends
     `Kwiver-Cart/1.0`. Only that file was copied to the Pi (old one in
     `~/golfmap-backups/updates.py.before-cloudflare`): **USB packages from
     before this fix would undo it.** Not tried: over the phone hotspot.
     The Kwiver website's API uses the same address.
  Free plan: uploads up to 100 MB through the tunnel; import bigger course
  files at home.

## Both controllers dead, new ones ordered, Dec 17 2026 (replaced: see Dec 26)

**Where it stands:** after the S dividers went in (Dec 16), **neither wheel
drives**. Two new ZS-X11H boards are on order; wait for them.

- **Firmware is fine:** the pulse-counting version is flashed and answers.
  `R 30` gives 0.95 V on GPIO1 *and* on the right board's P pin, and the left
  BRAKE pin reads 3.18 V when braked. The S3 counts when GPIO7 is tapped to 3V3.
- **Right board:** powered (40.9 V), brakes and releases on command, gets P,
  but **won't drive**, even with its divider snipped off. Hall supply 5 V;
  hall wires read ~1.4 V while turning (the still-wheel check, 0 or 5 V at each
  stop, wasn't done).
- **Left board:** powered (40.9 V), gets the brake signal, **doesn't brake**.
- **S stayed at 5 V** on both boards when turning by hand, brake on or off.
- The user thinks **both boards were damaged at the P contact**. The divider
  wires were **soldered onto the boards**.
- **40 V pack** held 40.9 V at both boards this time, but nothing drew current.

**With the new boards:**

1. **No soldering on the controllers.** Use their header pins/plugs only. Build
   both dividers on the bench **breadboard**, not hanging in the air: bare joints
   next to the 40 V and phase wires could put that voltage on the S3.
2. First run each new board with **only P/DIR/BRAKE/GND** (the Dec 14 wiring)
   and check `L 10`/`R 10`. Only then add S.
3. **Dividers (no 10k on hand):** three 4.7k in line, one 22k to GND, ~3.1 V:

   ```
   S --4.7k--4.7k--4.7k--+-- GPIO7 (right: GPIO41)
                         |
                        22k
                         |
                        GND
   ```

   Check the joint reads 2.6-3.4 V before joining it to the S3.
4. **Noise:** with the right S disconnected, GPIO41 counted **17,757 "pulses"**
   during one 3 s `R 20` run: the 10 kHz drive picked up by the loose divider
   wiring. Before trusting counts, add a small capacitor (~1 nF) from each pulse
   pin to GND and have the firmware ignore pulses closer together than a wheel
   could make.
5. **S may only pulse while the board drives** (unconfirmed): if a hand turn
   gives no count, try `Z`, `L 10`, `STATUS`.
6. Then the pulse count and speed control steps below.

**Wheel size: build for a change.** The cart will get **10 in diameter wheels**
(~31.4 in around, vs 20.25 in now). Speed control will work in mph, from two
numbers at the top of `motor/src/main.cpp`: **wheel distance around** and
**pulses per turn**. Changing wheels means changing those two and re-measuring
pulses per turn (10 turns by hand): a bigger hub motor may have a different
number of magnets. At the same rpm the 10 in wheel goes ~1.55x as fast, so on
40 V ~0.3 mph per 1 % and walking pace at ~10 %; it also needs ~1.55x the
torque for the same push. Speed control in mph hides all this from the Pi.

## Admin site self-hosted on the Ubuntu machine, Dec 21 2026

- **Running at http://192.168.1.125** (Ubuntu 26.04, 7 GB RAM, login `kwiver`,
  user types sudo): instead of a VPS. Installed with `setup-admin.sh lan`
  (new: plain http, local network only; `builder.py --http`). Starts at boot.
- The PC's 10 courses and accounts were copied there Dec 21. **Work on that
  site now, not the PC's `builder/work`**: they don't sync.
- Checked from the PC: page and API answer through Caddy, sign-up closed, port
  8090 not reachable, sign-in works, all 10 courses open. A course build works
  there (Short Beach, 9 holes, about a minute; then moved to the site's
  trash). Not yet: a reboot.
- **First real course download works** (Dec 21, over the local network): the
  Pi (then 192.168.1.97) points at the site (`set-update-server.sh`), cart
  `KW-MTFW-98VG` is paired as "Mark Test", New Haven (4.6 MB) downloaded from
  Check for updates. All 17 files match the PC's copy, and it's the course
  showing on the cart. Great River is published but not assigned.
- **Not tried:** publishing a newer version of a course the cart has, a
  download over a phone hotspot (needs the domain), a power cut mid-install.
- **For carts elsewhere: PICK UP AT HOME.** The machine moves to the user's
  home network; follow "At home" in HOSTING.md. Planned address
  `admin.kwivergolf.com` (GoDaddy DNS; no such record yet). The domain also
  has a website and Microsoft 365 email: only add the A record, don't change
  its nameservers or other records. The carts still point at
  http://192.168.1.125 until then.
- Ready for the move: address is automatic (DHCP, `enp1s0`), so it will get a
  new one at home; the current code is in `~/kwiver-update/kwiver` there, so
  the HTTPS step is
  `sudo bash ~/kwiver-update/kwiver/deploy/setup-admin.sh admin.kwivergolf.com`.
- `tester` and `tester2` are removed (new `builder.py --remove-user NAME`);
  only `markkivits` is left.
- **Scorecard API key:** the old one expires Dec 22 2026; the new one lasts ~6
  months (to about June 2027). It's set in two places: the PC's user
  environment (`ANTHROPIC_API_KEY`) and, for the server,
  `deploy/set-api-key.sh`. Both set Dec 21; Anthropic accepts both. Not yet
  tried: reading a card photo on the server (SDK in `/opt/kwiver-admin-sdk`).
- **Before it's on the internet:** its firewall (ufw) is off; allow 22, 80 and
  443, then enable it. Ubuntu's Caddy is old (2.6.2, 2022): consider Caddy's
  own package source.

## GolfKit API: looked at, shelved, Dec 18 2026

GolfKit (api.golfkit.dev) was tested on Tashua Knolls: its ratings, slopes, pars
and stroke indexes agree with ours. Its terms allow live display only; keeping
data for the offline Pi needs a registered app (likely the US$990/year Ship
Plan). **Not worth paying; shelved.** Don't store its output in repo files.
Free alternative for elevation if wanted: USGS 3DEP lidar (public domain).
Worth checking against the current card at the course: **hole 13's yardage**
on the Back, Middle and Forward tees may be out of date in our scorecard.

## Speed control plan, Dec 14 2026

**Why:** the percentage sets voltage, not speed, so the cart would slow uphill,
run on downhill and be weak at low settings. Plan: count each controller's speed
pulses and let the S3 adjust the power to hold a set speed.

**Measured Dec 14** (wheel off the ground, 20 V supply):

- `L 10` for its 3 s turns the wheel **945 degrees** (2.63 turns), about 53 in of
  travel: **~1.0 mph** (~52 rpm).
- `L 20` turns it **1920 degrees** (5.33 turns), about 108 in: **~2.0 mph**
  (~107 rpm). Twice the power, twice the speed: it's linear, ~0.5 mph per volt.
- Wheel **20.25 in around** the outside (6.45 in across, a standard 6.5 in
  hoverboard wheel).
- So on 40 V 10 % should be ~2 mph and **walking (3 mph)
  only ~15 %** with no load, plus whatever the load needs. An earlier guess of
  25-35 % was too high. Not yet measured on 40 V or under load.
- At ~0.2 mph per 1 % on 40 V, whole-percent steps are coarse: speed control
  should use the PWM's finer steps (10 bits).

**Known:** the left board's **S** pin (bottom row, next to P) rests at 5.1 V and
drops to about 0.1 V as the wheel turns: usable pulses. Right board not checked.
Pulses per turn not known (about 90 expected, from a sister board).

**Firmware:** `motor/` now counts pulses (`STATUS` shows count and pulses per
second, `Z` zeroes the count). Builds, **not flashed or tested**: the board still
has the version before it.

**Do next** (needs six 10k resistors, on top of the four already fitted):

1. **Flash it:** 20 V off, monitor closed, then in `motor/`
   `pio run -t upload --upload-port COMxx` (COM21 on the work PC; it may differ
   elsewhere, look for "CH343"). Use a data USB-C cable in the COM/UART socket.
2. **Wire S through a divider, power off.** 5 V straight in would damage the S3.
   Left S to GPIO7, right S to GPIO41, each with its own three resistors:

   ```
   controller S --[10k]--+-- S3 GPIO7 (right: GPIO41)
                         |
                       [10k]
                         |
                       [10k]
                         |
                        GND
   ```

3. **Check before joining it to the S3:** power on, wheel still, joint to GND
   must read **2.6-3.4 V** (near 0 V means it stopped on a low pulse: nudge the
   wheel). Outside that, don't connect it. Right board: first check its S also
   rests at about 5 V.
4. **Count pulses:** tape on the tyre, `Z`, turn the wheel 10 whole turns by hand
   one way, `STATUS`, note the count. Both wheels.
5. **Speed at each setting:** `L 10`, `L 20`, `L 30`, each with `STATUS` about 2 s
   in; same for `R`. Find the lowest setting that starts each wheel.

**Then, in the firmware:** show mph; add `V 3` (hold 3 mph) correcting each wheel
about 20 times a second; stop if a wheel has power but sends no pulses (a loose S
wire would otherwise wind the power up). Keep the power cap and the 3 s timeout.
Test wheels up, then with light drag on the tyre, flat ground, a gentle slope.
Won't hold the cart back on a steep downhill by itself: test braking separately.
The 40 V pack (below) has to work before testing under load: the 20 V supply is
only 3 A.

## Both wheels running from the S3, Dec 14 2026

- **Both motors run and answer every command** (`F`/`B`/`L`/`R`/`S`) on the
  bench, wheels off the ground, on a **20 V 3 A wall supply**. The left wheel
  runs from 2 % to 30 %. Both go forward on a positive command: `rev` is true
  for the left, false for the right.
- **Right motor's pins moved** to the S3's right header, to suit the layout
  (S3 between the two boards): **GPIO1 = P, GPIO2 = DIR, GPIO42 = BRAKE**.
  Left stays on 4/5/6. 10k pull-downs on 1 and 4, 10k pull-ups to 3V3 on 6
  and 42. This replaces the pins in the Dec 12 table below.
- **Timed stop is gentler:** when a command's 3 s run out the wheels ramp down,
  then brake (`S` still stops at once). Meant to avoid current surging back
  into the battery. For a longer bench run, build once with
  `PLATFORMIO_BUILD_FLAGS=-DRUN_SECS=30`; never leave that on the cart.
- **40 V Ryobi pack: not solved.** On Dec 13 both wheels ran briefly on it,
  then it read 39 V open but 2.1 V with either controller connected. Controllers
  aren't shorted, wires since replaced. Suspects: the pack's protection tripping
  (hard brake or the boards' inrush) or a bad connection. Not retried.
- **Lessons:** fuses go in the **positive** leads. Dud USB-C cables cost a
  morning (no data, or no power): the S3 shows up as a CH343 (COM21 here) on
  its COM/UART socket. A loose signal wire stopped the left motor.
- **Still to do:** retry the 40 V pack with one controller, checking its
  voltage before and after each run.

## Wheel motors on the ESP32-S3, Dec 12 2026

- **Test rig built:** both hoverboard motors on a platform, two ZS-X11H
  boards, a separate 5 V supply, a 40 V Ryobi battery for the boards.
- **Motor controller moved from the NodeMCU to an ESP32-S3 DevKitC-1** (same
  board as the radio bridge, on a screw-terminal breakout). `motor/` builds
  for the S3 by default (`pio run`); `pio run -e nodemcu` keeps the ESP8266.
  Wiring and resistors in [motor/README.md](motor/README.md):

  | S3 | Left board | Right board |
  |---|---|---|
  | GPIO4 / GPIO7 | P (speed, PWM) | P |
  | GPIO5 / GPIO15 | DIR | DIR |
  | GPIO6 / GPIO16 | BRAKE | BRAKE |
  | GND | GND | GND |

  10k pull-downs on GPIO4/7 and 10k pull-ups to 3V3 on GPIO6/16 (the S3's
  pins float at reset). Left wheel's `rev` stays true; right's is a guess.
- **Firmware flashed and answering** on the S3 (da88c71). Needed one compile
  fix: the S3's compiler (C++11) rejects brace-init of a struct with `= 0`
  member defaults.
- **Flashing and talking to the S3 on the Windows PC:** usual setup lines
  (below), then `pio run -t upload --upload-port COMxx` in `motor/`. Use the
  socket marked **UART** for the monitor: the other one (USB) flashes but the
  firmware doesn't talk on it, and it drops out on every reset. Monitor with
  `pio device monitor --port COMxx --rts 0 --dtr 0` (otherwise the port can
  hold the chip in reset), then tap RESET and type `STATUS`. Exit with
  Ctrl+T then Q if Ctrl+C doesn't respond. Don't power the S3 from the 5 V
  supply and the PC's USB at once.
- **Next (motors not yet run on the S3 or on 40 V):** battery on with a fuse
  per board and wheels off the ground; `L 10` (left forward), `R 20` from a
  standstill three times (if it needs a push, change its phases: try green /
  blue / yellow on MA / MB / MC first, as on the left), tell which way `R 10`
  turns and set the right wheel's `rev`, then `F 20` and `S`. On 40 V a
  percentage is about 3x the speed it was on 12 V: start at 10. Right board
  first needs its PWM pads shorted and its knob fully anticlockwise.

## Screen and power, Dec 11 2026

- **New screen: 7" DSI, 800x480, capacitive touch** (`generic ft5x06`),
  power, picture and touch on one ribbon. Works. The header is free now
  (WIRING.md lists the pins). The Dec 6 "touchscreen dead" item below is
  closed by the swap. `pi/gpio-serial.sh` now switches off the old 5"
  screen's `ads7846` overlay when a DSI screen is connected (frees GPIO25 and
  SPI CE1); **not yet run on the Pi**: `sudo bash pi/gpio-serial.sh && sudo reboot`
  once the change is there.
- **Load test (Flyover + 3D, 2 min, over SSH):** CPU 40-50 %, 2.9 GB memory
  free throughout, GPU at its 500 MHz, 55-59 °C. But `get_throttled` read
  **0x50005 nearly the whole time**: under-voltage, CPU held at 600 MHz (of
  1500). No need for a Pi 5 or more memory; **fix the 5 V supply** (the
  screen now draws through the Pi). Check: `vcgencmd get_throttled` during a
  Flyover should stay `0x0`.
- **Fixed the same day:** the Pi was fed from the MW MDR-40-5 (5 V 5 A) on
  pins 2/6 through **30 AWG** leads, which lose ~0.4 V at 2 A. Rewired with
  **18 AWG**: the same 2-min Flyover/3D test read `0x0` throughout, CPU at
  1500 MHz, 15-30 % used, 47-56 °C, 2.9 GB free. Plenty of headroom on the
  Pi 4; no upgrade needed.

## Now (Dec 10 2026, end of day)

- `main` = GitHub `main` at 935dab9; the `course-delivery` branch is merged
  and deleted. Only untracked: `courses/tashua-knolls/` (not part of this work).
- **Pi:** runs 89fc3c4 (course updates + Wi-Fi). Hotspot join works there.
  Since then only admin-site work and `pi/set-update-server.sh` changed;
  send a new package once the admin site is hosted.
- **Admin site:** hosting code and guide done ([HOSTING.md](HOSTING.md)),
  never run on a real server. The Kwiver website's request API is done too
  (935dab9; DELIVERY.md section 6), tested on the PC only. Waiting on the user: rent a VPS (Ubuntu 24.04 /
  Debian 12, 2 GB), point the subdomain at it.
- **Next, in order:** set up the VPS (`deploy/setup-admin.sh`), move the
  library up, add an account; package to the Pi and
  `set-update-server.sh https://<subdomain>`; pair the cart and download a
  course over the hotspot. Also: a wrong Wi-Fi password once on the Pi.
  Then make the website key (HOSTING.md step 5).
- **Later:** the Kwiver website itself (owner accounts, pages that call the
  API); nothing decided about it yet (where it runs, how owners sign up).

## Course delivery over Wi-Fi (merged into `main`), Dec 10 2026

### Where it stands

- **Merged into `main`** on GitHub (PR #1, merge commit 563b41f, Dec 10):
  d2050ad (cart id, pairing, check for updates, admin cart API), d5572bf
  (admin Carts page), 89fc3c4 (Wi-Fi from the touch screen), ba78fb5
  (worklog). Pull `main` on each PC.
- **The Pi runs 89fc3c4** since Dec 10, updated over SSH (`kwiver.local`
  reached from the work PC; backup `~/golfmap-backups/20261210-084425`). Its
  code is all in `main` now, so packages from `main` keep it. The same
  package is on the stick (E: on the work PC; D: there is a fixed disk).
- **Checked on the Pi over SSH:** `golf-map-wifi.path` active,
  `/run/golf-map` made by the service; a scan through `/api/wifi` ran the
  root helper and nmcli and came back with the real networks (on "PG Wi-Fi",
  internet yes, saved and new networks marked). The cart made its id
  (`KW-MTFW-98VG`); no update server set.
- **Dec 10: joining the phone hotspot from the touch screen works on the Pi**
  (tested by the user; NetworkManager: "Marks iPhone" added and activated by
  the helper as root, 08:51). At 08:56 the helper deleted the office "PG
  Wi-Fi" profile with no join around it, i.e. Forget on the screen; to use
  the office Wi-Fi again, join it there with its password. Not yet tried on
  the Pi: a wrong password.
- Design and decisions: [DELIVERY.md](DELIVERY.md) (admin site on a cloud
  server with HTTPS; owners get accounts on a separate Kwiver website; carts
  pair with a one-time 6-digit code; Check for updates only adds or updates).
- Everything so far is **tested on the PC only** (simulator, browser at
  800x480, an end-to-end script against a scratch admin library in
  `builder/work/delivery-test` and cart state in `logs/delivery-test`;
  `--mock-wifi` for Wi-Fi).

### What's built

- **Cart, course updates** (`server/updates.py`): id `KW-XXXX-XXXX` + secret
  in `/var/lib/golf-map/cart.json`; pair with a code; Check for updates
  downloads assigned, published courses (size and SHA-256 checked) into
  `/var/lib/golf-map/courses/<id>/`, fsynced and swapped whole; a swap cut by
  a power cut is undone at start. Downloaded courses win over USB ones
  (`coursedir.use_downloads()`). Settings → **Updates** page; "Restart now"
  only when the course on screen was updated. Needs `GOLFMAP_UPDATES_URL`
  (commented in `golf-map.service`); unset, the page says no update server.
- **Cart, Wi-Fi** (`server/wifi.py`, `pi/wifi_helper.py`,
  `pi/golf-map-wifi.path/.service`): Settings → **Wi-Fi** (scan, join with a
  password keyboard, rejoin saved, forget). The sandboxed server writes a
  request in `/run/golf-map` (in memory); the root helper runs nmcli and
  answers. `install.sh`/`update.sh` install and enable it.
- **Admin site** (`builder/`): publish a course for carts
  (`work/published/`), Carts page (paired carts with each course's state on
  the cart, pairing codes, edit courses, unpair), Publish panel on each
  course's Manage tab, and the cart API (`/api/cart/pair`, `/updates`,
  `/courses/<id>.zip`). `coursepack.py` moved to `server/`.

### Next: on the Pi

1. (Done Dec 10 08:46: rebooted after the update; map server, kiosk and
   Wi-Fi helper up, power 0x0, the Wi-Fi page was opened on the screen.)
2. Settings → Wi-Fi: (done: list, phone hotspot joined.) Try a wrong
   password once (the "wrong password?" message matches nmcli's English error
   text, never seen for real). If nothing answers:
   `systemctl status golf-map-wifi.path golf-map-wifi.service`,
   `journalctl -u golf-map-wifi`.
3. Course updates can't be tried on the Pi until the admin site is reachable
   from it: either host it, or for a home test run `builder.py --bind 0.0.0.0`
   on the PC and set `GOLFMAP_UPDATES_URL=http://<pc-ip>:8090` in a
   `golf-map.service` drop-in (the work PC can't reach the Pi's network).
   Watch: DNS/internet from the sandboxed service
   (`RestrictAddressFamilies=AF_INET AF_INET6`), SD card space, download time
   over a hotspot.

### Not yet tested anywhere

- HTTPS; a real power cut mid-install; the Wi-Fi helper's sandbox and
  NetworkManager letting it act as root without a session (it should).
- Known: after an admin unpairs a cart, the cart says "Paired" until its next
  check fails with "Pair it first".

### Hosting the admin site (Dec 10, ceb64e2, pushed)

- Decided: a Linux VPS (provider not picked yet), a subdomain the user owns,
  courses built on the server (one library). Guide: [HOSTING.md](HOSTING.md).
- `builder.py --hosted`: no sign-up (`--add-user NAME` makes or resets an
  account from the server's shell), `Secure` cookie, 10 wrong passwords per
  address per 15 min, client address from Caddy's `X-Forwarded-For` (last
  entry only), no "copy into repo", X-Frame-Options; course packages are now
  streamed, not read into memory.
- `deploy/setup-admin.sh <domain>` (apt python3, python3-pil, caddy; code to
  `/opt/kwiver-admin`; sandboxed `kwiver-admin.service` as `kwiveradmin`,
  state `/var/lib/kwiver-admin`; Caddyfile with automatic HTTPS; re-run to
  update). `pi/set-update-server.sh <url>|off` writes the cart's drop-in.
- Tested on the PC: hosted-mode checks (sign-up refused, cookie flags, lockout,
  spoofed X-Forwarded-For ignored, --add-user) and the delivery end-to-end
  script with streamed downloads. **Not tested:** setup-admin.sh and the
  service unit on a real Debian/Ubuntu (no WSL/Docker on the work PC; syntax
  only), Caddy/Let's Encrypt, set-update-server.sh on the Pi, course builds
  under the service's sandbox.
- Next: rent the VPS, point the subdomain at it, follow HOSTING.md.

### Kwiver website request API (Dec 10, 935dab9, pushed)

- The admin site has the API the separate Kwiver website calls (server to
  server, `Kwiver-Site` key from `--new-site-key`): published courses, make /
  list / cancel an owner's requests, the owner's carts. Requests name a paired
  cart (approve adds the courses) or a new cart (approve makes a week-long
  pairing code the website shows; pairing marks the request "paired" and ties
  the cart to the account). Carts page: *Requests from the Kwiver website*,
  Approve (pick courses) / Decline (reason). Spec: DELIVERY.md section 6;
  key: HOSTING.md step 5.
- Tested on the PC: 31 API checks (key, isolation between accounts, limits,
  approve to code, pair, approve to a paired cart, decline, cancel, restart)
  and the Carts page in the browser (approve from the page, answered
  requests, codes). Not tested: a real website calling it, over HTTPS.

### Later

- The Kwiver website itself: owner accounts and the pages that call this API.

## Course admin site (builder/), Nov 22 2026

- The course builder is now the **Kwiver Golf course admin site** (navy and
  light blue, logos in `builder/Images/`). It keeps a **shared course library**
  in `builder/work/courses/<id>/` (gitignored, per PC): build from OSM, import
  from the repo or a `.zip`, preview hole by hole, scorecard editor with card
  photos (photos stay on the site), **keep-out areas** drawn on the map,
  download / copy into `courses/`, delete (to `builder/work/trash/`). Docs:
  BUILDING.md, "course admin site".
- Keep-out areas: `"nogo"` in `course.json` → `build_course.py` copies them
  into `course.js` (top-level `nogo`, not `features`: the cart app crashes on
  unknown feature layers) → `server/keepout.py` blocks them (code 11, cart
  paths included). Saving reruns `build_course.py` + `build_routes.py` offline.
- Accounts: `builder/work/users.json` only exists on the PC where you
  registered. Another checkout starts empty ("wrong user name or password").
  Copy `builder/work/` across.
- Tested on the PC (API script + headless Chrome screenshots): import,
  scorecard save/validation, photos, drawing an area, routes rebuilt round it,
  KeepOut refuses a spot inside it, adopt old build, zip import, delete.
- **Not yet tested:** a fresh OSM build all the way through the new code (old
  builds were added to the library instead); a course with keep-out areas on
  the Pi (the cart's own trolley/routes there).
- **Scorecard reading from photos** (`builder/cardreader.py`, Claude Opus 5.5,
  structured output, server-side refusal fallback on): fills the grid unsaved
  for a person to check. Needs `python -m pip install anthropic` and
  `ANTHROPIC_API_KEY` on the PC. Tested only against a stand-in SDK (request
  shape, image shrinking, range checks, error messages, page); **not yet run
  against the real API or a real card photo.**
- **Cart routes use each hole's own path, else the middle of its fairway**
  (Nov 22, `server/keepout.py`, `server/routes.py`, `tools/build_routes.py`).
  Before: rough was only 1.6x the path's cost, paths took slope cost, routes
  were straightened off the path, fairways were avoided, and any hole's path
  would do (Tashua hole 1 drove hole 9's path). Now each path cell belongs to
  the nearest hole line (`KeepOut.owners()`); costs: own path line 1.0, band
  1.25, middle of the hole's fairway 1.8, fairway 2.2, rough 3.5, another
  hole's path x2; aim-target stops sit on the hole's own path when within
  40 m. Fairway crossings are no longer flagged. Tashua: 65% of driving on
  the hole's own path, 7% mid-fairway, 9% rough; routes 10% shorter. All repo
  and library routes rebuilt (none were approved). Checked on the PC (route
  maps, mock trolley); **not yet driven on a course.**
- **Routes follow the mapped paths exactly** (Nov 22): `PathNet` in
  `server/keepout.py` turns the OSM cart paths into a graph; after the grid
  plan, every stretch along a path is replaced by the mapped line between
  where the route joins and leaves it. Tee and green-side stops now sit on the
  hole's own path (within 25 m). Tashua: 71% of driving exactly on a path line
  (was 6%), 19% deliberately off path; library tashua-knolls hole 1 matches
  the grey path end to end. Left: where OSM has path pieces that don't join
  (e.g. knolls hole 16 by the tee) the route runs between them.
- **Cart stop editor** (Nov 22): Preview tab, per hole, Set/Auto for the tee
  stop and the green-side stop; saved as `"stops"` in course.json -> course.js
  -> `Spots` (`server/routes.py`), so routes and live trolley commands use
  them; checked with the cart's KeepOut before saving. Tested on the PC
  (headless Chrome: set, refuse a stop on a green, save, routes rebuilt from
  the new stop). Next: mark the real stops on the library courses.
- Library `tashua-knolls` (fresh OSM build) can't plan 7 of 55 legs (11 green
  to 14 tee): OSM has the 12/13 path loop but no path joining it to the rest,
  and the ground between is trees/steep, so 12-13 are cut off. (The repo's
  Tashua has a GPS track that bridges it.) **Fix: draw the real link** in Map
  edits. Tested on a copy with a test link: 55/55 planned. Note: the nearest
  OSM path east of the loop runs outside the course boundary, so a link must
  go to a path inside it.
- **Map edits tab** (Nov 22): "Draw a cart path" (course.json `"paths"` ->
  course.js cartpath features with `"drawn": true`; clicks snap onto paths)
  next to keep-out areas; one save, one rebuild. **Water fix**: mapped path
  line cells are no longer blocked by greens, tees, bunkers, water or their
  buffers (`server/keepout.py`); only keep-out areas and the course boundary
  close a path.
- Known: path ownership is by nearest hole line, so a path can count as the
  neighbouring hole's (library knolls hole 12 drives mid-fairway beside a
  path that seems to be matched to 13).
- **Multi-course sites** (Nov 22, Bethpage): OSM has one golf course with 5
  courses, hole refs "Black - 1". `build_course.py` now reads trailing-number
  refs, stops with `COURSES: [...]` when a site holds several and none is
  picked, and trims the boundary to one course's holes with `"clip": true`.
  The admin site shows **Build <name>** buttons on such a failed build
  (`/api/jobs/<id>/split`, reuses the OSM download). `tools/netfetch.py`
  retries OSM/USGS downloads. Tested: Bethpage Black builds course.js
  correctly (18 holes, par 71, 7,434 yd); aerial/terrain **not yet**: the USGS
  NAIP image service was down (HTTP 504 even for a 256 px request) on Nov 22.
- **Routes ran 2-5 m beside the path** (Nov 23, Bethpage Blue hole 1): the
  swap to the mapped line only snapped within 5 m, but the path band's edge
  cells sit up to ~6 m out, so a run ending there kept the grid's zigzag.
  `SNAP_M` 5 -> 7 (`server/keepout.py`). Bethpage Blue: 98% exactly on a path
  line (was 85%); every library course improved, none lost a route. Library
  routes rebuilt; **repo `courses/*` routes not yet rebuilt.** Hole 1's first
  aim stop stays 20 m off the path: the path is 43 m from the target (limit
  40 m) and is matched to hole 10.
- **Middle of the fairway as the fallback** (Nov 23): already in the planner,
  but at 1.8/m vs fairway 2.2 routes often cut across the fairway. `COST_CENTRE`
  1.8 -> 1.4 (still above the path band's 1.25, so a path always wins).
  Patterson hole 2: middle 19% -> 45%, fairway 31% -> 7%; routes ~1% longer.
  Where the hole line crosses water or trees (Patterson 3, 7) the route must
  use the rough. Library routes rebuilt. Bethpage Blue holes 2-3: 4 legs
  can't be planned (already so before these changes; not yet looked into).
- **Cart routes drawn by hand** (Nov 23): Preview tab, "Cart routes" per
  hole: Draw / Undo / Finish / Auto, clicks on a path follow it
  (`m.pathBetween` in `map.js`). Saved as `"routes"` in course.json
  (`/api/courses/<id>/routes`, ends must be at the stops, no keep-out
  areas) -> `build_routes.py` uses them instead of planning, approved
  (`"hand": true`), flags ground the planner avoids ("drawn over water for
  12 m"); back to proposed if a stop later moves > 15 m. routes.json now also
  lists every leg (`legs`) and stop (`spots`), planned or not. Tested on a
  copy of Patterson (headless Chrome: draw, path following, save, rebuild,
  Auto, revert; API validation; `RouteLibrary.chain` returns the drawn
  route). **Not yet driven on the cart.** Bethpage Blue's unplanned legs
  (holes 2-3) still can't be drawn: the hole 2 target stop and hole 3 tee
  stop have no position (no free ground near them).
- **Whole-hole route drawing** (Nov 24): "Draw whole hole" hides the
  hole's planned routes and chains Draw through every leg (Skip / Cancel);
  "Auto whole hole" puts them all back to planned. Fix: a saved hand route
  whose stop has since moved (> 15 m) no longer makes every route save fail
  with "start and end the route at its stops" (library Patterson's h03 did).
  Tested on a copy of Patterson hole 5 (headless Chrome: draw 4 legs, save,
  rebuild approved, Auto whole hole, save, planned again). Not on the cart.
- Next: **delivering course files to carts** (the Carts page is a placeholder).

## Wheel motors (NodeMCU + two ZS-X11H), started Nov 9 2026 (now on the S3: see Dec 12)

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

## GPS on the GPIO header, Nov 25 2026

- The USB 3 ports' noise drowns the cart's GPS (Beitian BK-880), so it moves to
  the GPIO header. The Elecrow screen covers pins 1-26; pins 27-40 have two
  Pi 4 UARTs: **UART5 = GPS** (GPS TX -> pin 33 GPIO13, GPS RX -> pin 32
  GPIO12, GND pin 34; 5 V from the enclosure's power module, grounds shared)
  and **UART2 (pins 27/28, GPIO0/1) kept for the radio bridge** (needs
  `force_eeprom_read=0`, its UART firmware and a server change; not done yet).
- `pi/gpio-serial.sh`: `dtoverlay=uart5`, udev symlink `/dev/gps-uart` by the
  UART's address (fe201a00.serial), gpsd DEVICES. `install.sh` prefers
  `/dev/gps-uart` and never picks an Espressif board as the GPS.
- Status: script run on the Pi; see below for whether the GPS gets a fix.
- **Dec 4: the bridge board becomes an ESP32-S3-DevKitC-1 N16R8** (external
  antenna). Firmware now writes every line to a GPIO UART for the Pi (S3:
  GPIO17 TX / GPIO18 RX; C3: 21/20) as well as USB, and reads T lines from
  either. Flashed on the S3 by its UART port (CH343): runs, MAC
  30:30:F9:1F:C1:CC; remote not heard yet (it wasn't on). Wiring in
  bridge/README.md.
- **Dec 4: Pi side for the wired bridge written, not yet run on the Pi** (it was
  off the network). `gpio-serial.sh` adds `dtoverlay=uart2`,
  `force_eeprom_read=0` (pins 27/28 are the HAT EEPROM's) and
  `/dev/golfmap-bridge` (fe201400.serial). `server/remote.py` tries
  `/dev/golfmap-bridge` then USB Espressif; a UART is always there, so the
  bridge counts as connected only while lines arrive (25 s quiet = "Radio
  bridge not connected"). Service: `DeviceAllow=char-ttyAMA`. PC test with a
  faked port passed; the simulator still links the mock remote.
- **Dec 5-6: on the Pi.** `gpio-serial.sh` run: `/dev/golfmap-bridge` ->
  ttyAMA2, `/dev/gps-uart` -> ttyAMA5. A reboot right after the Dec 5 update
  left `golf-map.service` empty (masked): `update.sh` and `gpio-serial.sh` now
  `sync` first (41c1d27, from the home PC). Updated over SSH on Dec 6.
- **Dec 6: the wired bridge works, and the remote is Linked** (S3 bridge on
  UART2, remote's heartbeats reach the map server). On the way:
  - The S3 boot-looped on the power module's 5 V (red LED on, green LED
    flickering fast, nothing on its UART): a weak supply. Fixed with another
    supply; its ground must also join the Pi's, or no data gets through.
  - **No ESP-NOW frame got through between any two boards on channel 11, even
    side by side** (remote, C3, S3; `T <mac> test` from a bridge: sent, never
    delivered). Same firmware worked on Nov 25. Channel 1: at once. So
    `espl::CHANNEL` is now 1, and the remote's `STATUS` and the bridge's note
    print the radio's real channel. If the cart goes silent on the course,
    try another channel (flash both).
- **Dec 6: the GPS on UART5 reaches gpsd.** The BK-880 talks at **115200**, and
  gpsd sat at 9600 hearing nothing (it doesn't find the speed on this UART):
  `gpio-serial.sh` now sets `GPSD_OPTIONS="-n -s 115200"` (`GPS_BAUD=` for
  another speed) and `install.sh` keeps it. gpsd: TPV and SKY every second,
  mode 1 (no fix, indoors), the map server sees the device. The S3 on the
  enclosure's new supply: Linked, every reply delivered.
- **Dec 6, OPEN: the touchscreen doesn't respond at all, and the Pi is
  under-voltage.** Start here.
  - Software is fine: `dtoverlay=ads7846,cs=1,penirq=25,...` still in
    config.txt, driver loaded, "ADS7846 Touchscreen" is `/dev/input/event4`,
    SPI active. The UART lines added on Dec 5 use other pins.
  - The controller's pen-down line (GPIO25, header pin 22) is **stuck low**
    (= pressed) from boot, also with the Pi's pull-up off; 0 pen interrupts
    (`grep ads7846 /proc/interrupts`), no events. Reseating the screen on the
    header changed nothing.
  - `vcgencmd get_throttled` = **0x50005**: under-voltage and throttled right
    now. The Pi is on the enclosure's power module, the one that boot-looped
    the S3 that morning; the GPS was added to its load since.
  - **Do first:** power the Pi from a known-good 5 V 3 A USB-C supply, screen
    left as it is. Then `vcgencmd get_throttled` (want 0x0 after a reboot),
    `pinctrl get 25` (want `hi` untouched, `lo` while pressing) and touch.
    Works: the module or its leads to the Pi are the fault (thin or long
    wires, weak connector, not enough current for Pi + screen + GPS).
  - Still stuck with good power: look for something pressing on the panel
    (bezel, a wire trapped behind it), a strand touching pin 22, or the new
    connectors on pins 27-34 keeping the screen's header from seating; try
    with those wires off. Last, the screen's touch controller itself.
  - Not known: whether touch still worked after the Dec 5 changes and before
    the Dec 6 wiring.
- **Dec 9: Linked again.** Pi power now `0x0` (touch not rechecked). Two
  faults: the bridge sent nothing on UART2 until its wires were reseated (the
  Pi rebooted then and came back at 192.168.1.250; use `kwiver.local`), and
  the remote was running the **old Wi-Fi firmware** (`STATUS`: `ssid=… ch=11
  ap=1`), so it never spoke ESP-NOW. Reflashed `remote/` from main over USB
  (COM16); pairing kept, `bridge=3030f91fc1cc linked=1`. Before flashing the
  remote from any PC, pull first.
- **Next, after that:** take it outside: a fix (`cgps -s`, the map's GPS dot),
  and whether the GPS is clean now it's off USB; the remote's range on the
  course.

## Handheld remote (ESP32-S3), Nov 6–23 2026

### Where it stands

- **Dec 11: the Next tee tile offers the green first** (2d73e73, merged with
  the ESP-NOW link in 0550674). With the cart more than 30 m from the middle of
  the green of the hole on its screen, the tile is a green and flag and asks
  "Send the cart to Hole 6 green?" (`goto` `green_side`), with "Hole 7 tee
  instead" below. The Pi sends that distance as `cg` in the `ack`. Tested with a
  scripted remote on the simulator; flashed and on the Pi Dec 11. **Not yet
  seen on the remote:** it needs a cart GPS fix, and the drive a real cart.
- **Dec 29: joystick drive screen built.** Any push opens Drive over
  any screen and drives with that push; back to the screen before 4 s after
  letting go. After STOP, a lost link or the cart stopping itself, the stick must be
  let go first: in the remote (`src/stick.h`) and in the Pi's gate
  (`TrolleyGate.drive`), which used to start moving again under a held stick.
  Tested on the PC (stick rules, screen switching, signed messages to the mock
  trolley). Flashed Dec 29; the screen works on the remote. The Pi's half is on
  the Pi since 13:00 (8e0f70b). **No real cart has been driven** (the Pi has no trolley, so the
  remote says *No trolley*). Joystick wires secured Dec 29 (a broken one
  can read as a push); at rest it holds within 4 mV over 20 s. Decided Dec 29: a push
  drives at once, no click of the stick first (so a bump in a pocket can move the cart).
- **Dec 8: joystick wired to the remote** (KY-023 type; X GPIO2, Y GPIO3, click
  GPIO17, on 3V3). Both axes and the click checked with the `JOY` serial command
  (wiring and readings in remote/README.md). Drives since Dec 29, above.
- **Nov 23: the link moves from Wi-Fi to ESP-NOW through a radio bridge.**
  The Pi's Wi-Fi chip couldn't hold the remote either way round: as a client
  its joins timed out (remote's LOG: "pi joined", "pi left" 4 s later, over and
  over; Pi: ASSOC-REJECT status 16) and links that formed dropped every few
  seconds; full transmit power didn't help, and the Pi's Wi-Fi ended up stuck
  scanning. Now: an ESP32-C3/S3 on the Pi's USB ([bridge/](bridge/README.md))
  talks ESP-NOW to the remote on channel 11 and passes whole signed messages
  to the Pi as serial lines; `server/remote.py` reads it (stdlib termios,
  `/dev/serial/by-id/*Espressif*`); the service sandbox allows ttyACM;
  `pi/hotspot.sh` became `pi/pair-remote.sh` (key only, `PAIR <key>`; removes
  the old Wi-Fi profile and timer). The Pi's serial reading was tested on the Pi
  against a fake port. **Nov 25: flashed on the boards.** Bridge = ESP32-C3
  SuperMini (MAC AC:27:6E:F4:E7:2C); the remote's signed hellos reach it over
  ESP-NOW and come out on USB as `R` lines. Not yet tried: the bridge on the
  Pi (the full link, *Linked*), range. Both boards stayed in the bootloader
  after esptool's reset: tap RESET (BOOT not held) after flashing. The C3
  also boot-looped with its factory firmware until flashed in download mode
  (hold BOOT, tap RESET).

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

1. Flash `bridge/` to an ESP32-C3 or S3 and plug it into the Pi; flash `main`
   to the remote; update the Pi, then `sudo bash tashua-golf-map/pi/pair-remote.sh`
   (keeps the key, so no re-pair) and check *Linked*, STOP, Score and GPS screens.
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
- **Two ESP-NOW boards side by side that hear nothing, same channel:** the
  channel is swamped (channel 11, Dec 6). Change `espl::CHANNEL`, flash both.
- **An ESP32 with its red LED on but silent, green LED flickering:** it's
  restarting over and over on a weak 5 V. Try USB power to prove it.
- **gpsd has the device but no data, ever:** wrong speed. gpsd holds the port,
  so stop it (`systemctl stop gpsd.socket gpsd`) and `cat` the port at each
  speed after `stty -F /dev/gps-uart <speed> raw`; then `gpsd -s <speed>`.
- **Anything odd on the Pi (dead touch, a board restarting): check power
  first.** `vcgencmd get_throttled`: anything but 0x0 means the 5 V sagged
  (bit 0: right now).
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
