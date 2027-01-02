# Tashua Knolls offline GPS cart map

_Package date: 2026-10-29_

Offline hole-by-hole GPS yardage map of Tashua Knolls (Trumbull, CT) for a
Raspberry Pi 4 with a 5" 800×480 touchscreen and a USB GPS. Once installed, the
Pi needs no internet. **Also included: Whitney Farms (Monroe, CT).**

**Start with [BUILDING.md](BUILDING.md)**: the short guide to adding a course,
building the package, installing on the Pi, picking the course and fixing touch.

## Quick start on the Pi

1. Raspberry Pi OS **with desktop** (Bookworm or later) on the Pi 4, touchscreen
   working, GPS plugged in (USB, or on the GPIO header: run `sudo bash pi/gpio-serial.sh`
   after install). Internet is needed **only during install** (apt packages).
2. Copy this whole folder to the Pi (USB stick or `scp`), then:

   ```bash
   cd tashua-golf-map
   sudo bash pi/install.sh
   sudo reboot
   ```

3. After the reboot it opens full screen on the map. The GPS needs open sky for
   its first fix; `cgps -s` in a terminal shows whether it has one.

> **Not yet tested on real Pi hardware.** The app, server and sim were tested
> in a desktop browser at 800×480. `pi/install.sh` passes a syntax check but
> hasn't been run on a Pi.

## Try it on a PC first (no Pi or GPS needed)

```bash
python server/gps_server.py --sim --sim-rate 0.25
```

Open http://127.0.0.1:8080. `--sim` replays a recorded cart route around the
course at 4× speed. Needs Python 3.8+ only, with no packages to install.

## Using it

- **Touch in the wrong spot?** Hold the row of dots (bottom right) for 3 s to
  open the touch test, tap the 5 crosses, and run the command it shows
  (`sudo bash pi/set-touch.sh ...`, then reboot). Buttons fire when you lift your
  finger, even if it slid a little.

The map is a real aerial photo of the course (USDA NAIP, about 0.35 m per
pixel, about 5 MB, stored offline in `app/aerial/`). Each hole is turned
tee-up with the yardage overlays drawn on top. Without the photo files the
app falls back to drawn shapes. **Settings → Map** picks between the two:
**Satellite** (the photo) or **Drawn** (fairways, greens, bunkers and water as
plain shapes from OpenStreetMap, without trees; can be easier to read in bright
sun). It's remembered. The 3D view and 3D flyovers still use the photo.

- **Right panel:** hole number (and stroke index), course, par and yardage, plus yards to
  the back, center and front of the green from the cart. With no GPS fix it measures from
  the tee and says **From tee**.
- **Score button:** to par, holes played, gross and net so far; tap it for the card. While
  the cart moves, and for 3 s after, **STOP** takes its place.
- **Which way the cart faces:** a small blue arrow on the GPS dot, from the compass in the
  cart's GPS, shown only while the cart stands still (driving swings the compass). Set it
  up once: `python3 server/compass.py` in [WIRING.md](WIRING.md).
- **Dots at the bottom:** GPS, cart and remote, green when connected (for GPS: a position)
  and red when not. Under GPS: "No fix yet", or the fix's accuracy (e.g. "±3 yds",
  gpsd's estimate). Under cart and remote: their battery. The cart's comes
  from its voltage at rest, so it's a guide, and shows "–" until its sensor is wired
  (motor/README.md). The GPS details are in Settings.
- With clubs in **My Bag**, a club is suggested beside the Front number: the
  shortest club whose carry reaches the next shot's target (within 3 yd), else
  the longest. The target is the nearest aim point still ahead of you (shown as
  "3 wood · aim 230"), else the pin. None is shown inside 20 yd.
- **Tap the map:** yards from the cart to that spot and from the spot to the pin.
  Tap the marker again to clear it.
- **Pinch the map:** two fingers apart zoom in (about as close as the photo stays
  clear), together zoom out (to see the holes around). Once zoomed, drag with one
  finger to move. The **recenter** button (four arrows around a blue ring) shows the
  whole hole again; so does changing holes, playing a flyover, or leaving the screen
  untouched for 10 seconds. Not in the 3D view. On a new Pi, run
  `bash pi/multitouch.sh` once first (see [BUILDING.md](BUILDING.md)).
- **Aim targets** (white rings) show yards from the cart.
- **Arrows:** change hole by hand. When the cart reaches the next hole's tee
  (within 25 m of a tee box), a banner asks **Switch to hole N?**. **Not now**
  hides it until the cart has left that tee.
- **Flyover:** plays on every hole change. Tap anywhere to skip. It uses a
  recorded Google Earth clip for the hole if there is one (see
  [FLYOVERS.md](FLYOVERS.md)). Otherwise it flies the KML tour in **3D** over our
  own terrain, or as a 2D pan over the map if the screen can't do 3D.
  Tuning is at the top of `app/app.js` (`TOUR_SPEED`, `VIDEO_RATE`, `AUTO_FLYOVER`).
- **Menu:** pick the course (it shows how far away each one is) and the tees.
  When the GPS shows the cart at another installed course, a banner offers to
  switch. Switching restarts the map server on that course and reloads the screen.
  The list shows 4 courses a page (‹ Back / More ›): the course being played
  first, then the nearest. **Search** filters it by name with the on-screen
  keyboard. **Hide courses** takes courses off the list (and out of the GPS
  banner) without deleting them; tap a hidden one there to bring it back.
- **Score:** set your handicap index (HCP), then tap − / + in the bar along the
  bottom for each hole (the first tap starts from par); ‹ › or a tap on the card
  changes hole. The card marks each score the usual way: double circle eagle
  or better, circle birdie, square bogey, double square double bogey or worse
  (also on Past rounds). Left untouched for 15 s, Score (and Past rounds) goes
  back to the map by itself, unless a question such as *End round?* is
  waiting. It opens on the hole the GPS puts the cart
  on (the hole on screen without a fix). At a tee, with that hole and the one
  before still blank, it opens on the hole just finished. It shows gross, to par and net (with a
  course's `scorecard.json`, net counts handicap strokes hole by hole; see
  [BUILDING.md](BUILDING.md)). **Finish round** (top bar) asks before ending the round and keeps it in the
  round history; discarding a round without saving takes a second confirmation.
  Scores are saved on the Pi as you go, so a power cut doesn't lose them.
  Scores can also be entered on the handheld remote's Score screen; they land
  here within a second or two ([remote/README.md](remote/README.md)).
  **Past rounds** lists finished rounds, newest first, from every course, six to
  a page; tap one to see its card. The bin on a round deletes it (after a
  confirm; it can't be undone). They're kept in `/var/lib/golf-map/rounds.jsonl` on the Pi.
- **Settings:** GPS details (fix, satellites, accuracy, position), the handheld
  remote (link, last seen, its GPS fix, distance from the cart, battery; see
  [remote/README.md](remote/README.md)), the trolley link, and the map style
  (Satellite or Drawn). **Touch calibration** is here too.
  **My Bag:** tap each club you carry and enter its carry yards (**Not in bag**
  removes it). **+ Custom** adds a club of your own (up to 10, such as "52°" or
  "Chipper"): type its name on the on-screen keyboard, then its yards. Saved in
  `/var/lib/golf-map/bag.json`.
  **Cart speed** (when a cart is connected) sets the top speed with the joystick (0.5 to
  4 mph) and for driving itself (0.5 to 3 mph; saved for when the real cart can).
- **3D button:** a live 3D view from behind and above the cart (or the tee),
  looking down the hole, with yards to the pin and each aim target. It follows
  the GPS. Tap the view or press **2D** to go back.

### Our own 3D course

The 3D view is built from public data only, with no Google imagery: USGS 3DEP
bare-earth lidar for the ground shape (2 m samples over the course, 15 m out
to the horizon, `app/terrain3d/`, 0.9 MB) with the NAIP photo draped over it.
`app/view3d.js` draws it with plain WebGL, no libraries. On a Pi it uses every
other height sample (4 m) to keep the GPU's load down. Trees are part of the
photo, so they look flat. Refresh the ground data with (needs internet and
Pillow, and run `fetch_aerial.py` first):

```bash
python tools/fetch_elevation.py
```

## Self-driving trolley

### The real cart, for field tests (Jan 2027)

Off unless switched on, on the Pi: `sudo bash pi/self-drive.sh field` (an empty area:
only the distance is checked), `course` (the course showing: a legal spot, in a straight
line that crosses no green, tee, bunker or water) or `off`. Then hold the map, tap
**Send cart**, press **GO** on the remote. It turns to face the spot (compass; in a tight
forward arc, not on the spot), drives
there at 1 mph at most (less if Settings says so), as far as any spot on the map, and stops within about
1-3 m of where the GPS says the spot is (the GPS itself is a couple of metres off).
**It sees no obstacles: walk beside it with STOP in hand.** It stops on STOP, the
remote's stick (which takes over), the screen going quiet for 3 s, the GPS lost, rough
or jumping, not getting closer, or driving much further than the spot is; the screen
says why. How it steers: `server/steer.py`; tests: `motor/sim/test_steer.py` (simulated
cart) and `motor/sim/test_selfdrive.py` (the whole chain). Next tee / Green side / Come
to me are refused for now.

### The mock trolley

The mock trolley shows the full design (routes, named targets) on a PC:

```bash
python server/gps_server.py --sim --sim-rate 0.25 --mock-trolley --trolley-speedup 4
```

- **STOP** (one touch) shows in place of the Score button while it moves, with what it's
  doing and the ETA, and always on the Menu, Score and Settings pages. To send it
  somewhere, hold the map, or press **Next tee** on the remote.
- **Hold the map for a second**, zoomed or not, to send the trolley to that spot:
  a pin drops, and **Send cart** appears if the trolley may go there (else the
  reason). Tap it and the handheld remote asks; **only GO on the remote starts
  the trolley.** The request ends after 20 s, on STOP, on the X, or if the trolley
  has moved, and it needs a linked remote. `--mock-remote` pretends to be one
  (`--mock-answer go`, `cancel` or `none`). Without a trolley, holding does nothing
  special.
- The trolley (orange arrow) shows its planned route and goal on the map.
- **The server checks every goal.** It refuses greens (+3 m), tee boxes
  (+1 m), bunkers (+1 m), water and wetlands (+5 m), anything off the course,
  anything over 800 m away, and commands sent faster than once a second. Named
  targets are parked beside the tee or green, not on it.
- With `server/terrain.json` (see below) it also refuses **tree cover**, ground
  **steeper than 20%**, buildings/walls/fences (+2 m), and small pockets of
  open ground that can't be reached from the rest of the course. Cart paths and
  the recorded cart route stay open even under trees. The 20% limit is a
  placeholder until Mark says what the trolley can climb (`STEEP_PCT` in
  `server/keepout.py`).
- Areas drawn in the course admin site (`"nogo"` in `course.json`) are
  refused too, cart paths included.
- Planned routes use **the hole's own cart path** where there is one (each
  stretch of path belongs to the nearest hole line within 50 m; farther ones,
  like connectors, belong to every hole). Where the hole has no path, the
  cart drives **up the middle of the fairway** along the hole line, then
  anywhere on the fairway. Rough and other holes' paths are the last choice.
  Where a route runs along a path it follows the mapped OpenStreetMap line
  exactly (paths that stop within 6 m of another are joined to it). The tee
  and green-side stops sit on the hole's path when it runs within 25 m, and
  each aim target's within 40 m; else beside the tee, green or fairway. Off the path, routes climb gentle slopes
  rather than steep ones. Costs: `COST_*` in `server/keepout.py`; after
  changing them, rebuild the routes (`tools/build_routes.py --course <id>`).
  Live trolley commands without an approved route plan without knowing the
  hole, so every path counts as the cart's own there.
- **Link loss:** the screen sends a heartbeat every second. If it stops for 3 s
  while driving, the trolley stops and **stays stopped** until a new command.
- Every command, accepted or refused, is logged to `logs/trolley-commands.jsonl`
  (`/var/lib/golf-map/` on the Pi).
- Commands only work from this app: the API requires a custom header that
  other web pages can't send.

Code: `server/keepout.py` (keep-out map and route planner) and
`server/trolley.py` (the command gate and the mock trolley). A real ROS
trolley plugs in behind the same gate.

### Vetted route library

Instead of trusting the planner live on the course, a person can check every
standard move once on a PC and approve it:

```bash
python tools/build_routes.py                     # propose + score the routes
python server/gps_server.py --sim --review       # then open http://127.0.0.1:8080/review.html
```

- `build_routes.py` plans each hole's legs: tee → each aim target (parked off
  the fairway) → green side → next tee, 54 routes in all. It scores them
  (length, metres on fairway, closest pass to blocked ground, steepest grade,
  detour) and **flags** the ones worth a careful look. It writes
  `server/routes.json`.
- The review page shows each route over the photo and keep-out map. **Approve**
  or **Reject** records your name and the time. Keys: ↑/↓ (or J/K) to move,
  A to approve, R to reject, F to fit the route.
- **Export approved routes as GPX** writes `data/routes/gpx/`: one file per route
  plus `approved-routes.gpx`. Mark's trolley takes GPX.
- Rebuilding keeps each review if the route's shape didn't change. A route that
  changed goes back to "proposed" with a note saying it was approved before.
- On the course, **Next tee** and **Green side** follow approved routes when the
  trolley is within 15 m of an approved route's start. They chain several, e.g.
  tee → target 1 → target 2 → green. Otherwise the server plans a route live.
  Start the server with `--library-only` to refuse moves no approved route covers.
  The audit log notes which commands used a vetted route.
- `--review` is for the PC only. Without it, the review API doesn't exist, so the
  Pi can't change approvals.

## What's in here

| Path | What |
|---|---|
| `app/` | The touchscreen app (plain HTML/JS canvas, no libraries, no internet) |
| `app/course.js` | Generated course data. Don't hand-edit |
| `app/flyovers/` | Put `hole01.mp4` … `hole18.mp4` here ([FLYOVERS.md](FLYOVERS.md)) |
| `server/gps_server.py` | Serves `app/` on 127.0.0.1 and relays gpsd fixes to it. Python standard library only |
| `pi/` | Pi installer, systemd service (runs as an unprivileged `golfmap` user, sandboxed), kiosk launcher |
| `server/terrain.json` | Generated trees/slopes/structures layer for the trolley's keep-out map |
| `server/routes.json` | Route library: proposed routes, scores, flags and who approved/rejected each |
| `app/review.html` | Route review page (works only with `--review`, on a PC) |
| `tools/build_routes.py` | Proposes and scores the route library |
| `BUILDING.md` | Short guide: add a course, build the package, install, pick the course, fix touch |
| `courses/whitney/` | Whitney Farms: the same files as Tashua's, for `--course whitney` |
| `tools/new_course.py`, `tools/build_all.py` | Start a course from OSM; build all its data in one go |
| `builder/`, `tools/import_course.py`, `server/coursepack.py` | Course admin site (PC only): library, preview, scorecards, keep-out areas; import its course files; the `.zip` format |
| `app/touchtest.html`, `pi/set-touch.sh` | Touch calibration page and the script that applies it |
| `pi/multitouch.sh` | Two-finger touch for pinch zoom (`--undo`, `--check`) |
| `pi/set-course.sh` | Picks the course the Pi shows |
| `pi/gpio-serial.sh` | GPS, radio bridge and motor controller on the GPIO header instead of USB (the USB 3 ports' noise drowns the GPS): GPS on UART5 (pins 32/33/34, `/dev/gps-uart` for gpsd, at 115200 baud; another speed: `sudo GPS_BAUD=9600 bash pi/gpio-serial.sh`), bridge on UART2 (pins 27/28/30, `/dev/golfmap-bridge`), motor controller on UART3 (pins 7/29/9, `/dev/golfmap-motor`) |
| `tools/make_test_course.py` | Builds a made-up test course from `courses/<id>/course-def.json` |
| `app/menus.js`, `server/store.py` | Menu, Score and Settings screens; saved course, handicap, tees and rounds (`/var/lib/golf-map/` on the Pi) |
| `pi/boot-splash.sh` | Kwiver logo while the Pi starts, instead of the Raspberry Pi screens (tried for one start with `sudo reboot "0 tryboot"`, then `--keep`; `--undo` puts the old ones back; copy the SD card first, it edits the boot files). Images: `pi/splash/`, made by `tools/make_boot_splash.py` |
| `pi/update.sh`, `tools/make_update.py` | Update the Pi from a USB stick, no internet needed |
| `server/updates.py`, [DELIVERY.md](DELIVERY.md) | Course updates over Wi-Fi from the course admin site (in progress): the cart's id, pairing code, Settings → Course updates |
| `server/wifi.py`, `pi/wifi_helper.py`, `pi/golf-map-wifi.*` | Settings → Wi-Fi: join a network from the touch screen (a root helper runs nmcli for the sandboxed server; `--mock-wifi` on a PC) |
| `remote/` | Handheld remote: ESP32-S3 firmware (PlatformIO), [PROTOCOL.md](remote/PROTOCOL.md), flashing and pairing |
| `bridge/` | Radio bridge: an ESP32 on the Pi's USB that carries the remote's link over ESP-NOW ([README](bridge/README.md)) |
| `server/remote.py`, `pi/pair-remote.sh` | The Pi's side of the remote: reads the bridge over serial, wired to UART2 or on USB (plus `--mock-remote` over UDP), and the pairing key |
| `server/coursedir.py` | Where each course's files live (`--course`; Tashua is the default) |
| `app/view3d.js`, `app/terrain3d/` | 3D view (WebGL) and its lidar heightmaps |
| `tools/fetch_elevation.py` | Downloads the heightmaps for the 3D view |
| `tools/build_course.py` | Rebuilds `course.js` from the data below |
| `tools/build_terrain.py` | Rebuilds `server/terrain.json` (NAIP trees, 3DEP slopes, OSM structures) |
| `tools/prep_flyovers.py` | Converts Google Earth Pro recordings into the app's clips (needs ffmpeg) |
| `data/kml/tashua_knolls.kml` | Google Earth flyover KML: tees, pins, aim targets, center lines, par/yards, tours |
| `data/osm_map.json` | OpenStreetMap download: greens, fairways, bunkers, water, cart paths |
| `data/waypoints/waypoints.gpx` | Recorded cart route around the course (sim mode, and drawn faintly on the map) |

## Rebuilding the course data

Only needed if the KML or map data changes:

```bash
python tools/build_course.py --kml data/kml/tashua_knolls.kml --track data/waypoints/waypoints.gpx
```

Add `--download` to refresh the OpenStreetMap data first (needs internet).

To refresh the aerial photo (needs internet and Pillow, `pip install pillow`):

```bash
python tools/fetch_aerial.py
```

To rebuild the trolley's trees/slopes/structures layer (needs internet and
Pillow). **Rerun it after rebuilding `course.js`**: the server ignores a
`terrain.json` built for a different course grid and says so.

```bash
python tools/build_terrain.py --check
```

`--check` also writes `data/terrain_check.png`: the photo with trees tinted
green, steep ground red and structures blue. Look at it before trusting a new
build. Trees are found from NAIP near-infrared (canopy is darker and has a
higher NDVI than mown turf); slopes come from USGS 3DEP lidar elevation.
Public roads (buffered) and mapped parking lots are tinted orange and blocked too.

## Other courses

**Real courses** that are mapped in OpenStreetMap take two commands (see
[BUILDING.md](BUILDING.md)):

```bash
python tools/new_course.py whitney "Whitney Farms Golf Course, Monroe CT"
python tools/build_all.py --course whitney
```

`new_course.py` writes `courses/<id>/course.json` (name, area, the OSM course
boundary, `"share": true`). Holes, pars, greens, tees and hazards come from OSM.
Aim targets are the bends in each OSM hole line. Flyovers are generated (tee,
halfway, green, back). If an OSM hole line stops short of its green,
`build_course.py` extends it to the unclaimed green ahead and prints a WARNING.
`make_package.py` ships every course marked `"share": true`.

**Course admin site** (`builder/`): the same pipeline behind a Kwiver Golf
web page on the PC, with a shared course library. Build a course by name,
preview it hole by hole, add its scorecard (and photos of the card), draw
areas the cart must keep out of, then download it as a course file
(`<id>.zip`) or copy it straight into `courses/<id>/`. See
[BUILDING.md](BUILDING.md), "course admin site".

**Fairchild Wheeler Red and Black** (Fairfield, CT; built 2026-10-30): one
OSM golf course with two 18-hole layouts, split by `hole_tags` (see
[BUILDING.md](BUILDING.md)). Red is par 72, about 6,460 yd; Black is par 71,
about 6,410 yd. OSM has every hole's par and stroke index, so net scores count
handicap strokes hole by hole. Routes: Red 54 (22 flagged), Black 53 (27
flagged), all still proposed.

**Whitney Farms** (built 2026-10-29): 18 holes, par 72, about 6,180 yd on the
hole lines. Hole 3's OSM line stopped 158 m short and was extended. The hole 15
green sits on a peninsula between two ponds that the trolley can't reach, so
its routes park on the far bank, 65 m away (flagged for review). 52 routes,
30 flagged, all still proposed.

Tashua is the default and lives at the project root. Any other course mirrors
the same layout in `courses/<id>/` (`app/course.js`, `app/aerial/`,
`app/terrain3d/`, `server/terrain.json`, `server/routes.json`, `data/`; see
`server/coursedir.py`). The server and every data tool take `--course <id>`:

```bash
python server/gps_server.py --sim --mock-trolley --course <id>
```

A made-up test course (somewhere with no golf data in OSM) starts from a small
hand-written `courses/<id>/course-def.json` (tees, pins, green size, outline)
plus an OSM `map.json` download of the area in `courses/<id>/data/osm_map.json`:

```bash
python tools/make_test_course.py --course <id>   # course.js + holes.gpx, clearance check
python tools/fetch_aerial.py --course <id>
python tools/fetch_elevation.py --course <id>
python tools/build_terrain.py --course <id> --check
python tools/build_routes.py --course <id>
```

The outline is the trolley's geofence: everything outside it is refused. A
course can set `advance_m` for short holes (how close to the next tee the
"Switch to hole N?" banner appears; default 25 m). On the Pi, pick the course with
`sudo bash pi/set-course.sh <id>` and reboot.

## Where the data comes from, and known limits

- **Holes** (tees, pins, aim targets, center lines, par 72 / 6,440 yd) come from
  the Google Earth KML. Its pins sit within 0–5 m of the mapped green centers
  (hole 4 is 12 m off, probably a back pin).
- **Greens, fairways, bunkers, water and cart paths** come from OpenStreetMap,
  which volunteers draw. They're close but not survey-grade.
- **Pins are fixed** at the KML positions; daily pin placements aren't tracked.
  Front/back yardages use the green outline.
- Yardages haven't been checked on the course yet. Compare a few against
  sprinkler heads or yardage plates before relying on them.
- **Security:** the server listens on 127.0.0.1 only (not reachable from the
  network) and runs as a no-login system user with a read-only view of the system.

## Credits and licenses

- Map data © OpenStreetMap contributors, ODbL 1.0. The app shows this credit on screen.
- Aerial imagery: USDA NAIP via the USGS National Map (public domain).
- Elevation: USGS 3D Elevation Program (public domain).
- Font: Inter, SIL Open Font License 1.1 (`app/fonts/OFL.txt`).
- Google Earth clips, if you add any, are subject to Google's terms; see the
  licensing note in [FLYOVERS.md](FLYOVERS.md).
