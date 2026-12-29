# Building and installing: a short guide

Everything you need to add a course, build the package and set up the Pi.
Run the PC commands from inside the `tashua-golf-map` folder.

## What you need

- **On the PC:** Python 3.8 or newer, plus Pillow (`pip install pillow`), and internet.
- **On the Pi:** Raspberry Pi OS with desktop, the touchscreen, a USB GPS, and
  internet during the install only.

## 1. Add a course (PC)

The course must be mapped in OpenStreetMap (most US courses are: look it up at
openstreetmap.org and check that it shows holes and greens).

```bash
python tools/new_course.py <id> "<course name, town state>"
python tools/build_all.py --course <id>
```

`<id>` is a short lowercase name, for example `whitney`.

**Several courses at one site** (one OSM golf course, e.g. Fairchild Wheeler's
Red and Black): run `new_course.py` once per course with its own id, then in
each `courses/<id>/course.json` set its `name` and pick its holes by tag:

```json
"name": "Fairchild Wheeler Red",
"hole_tags": {"golf:course:name": "Red"}
```

Tee boxes go to the nearest hole of either course, so each course keeps only
its own.

Example:

```bash
python tools/new_course.py whitney "Whitney Farms Golf Course, Monroe CT"
python tools/build_all.py --course whitney
```

`build_all.py` takes a few minutes. It stops with `STOPPED:` if a step fails.
When it finishes, check three things:

1. **WARNING lines** near the top: holes, greens or tees it couldn't match.
2. **`courses/<id>/data/terrain_check.png`**: trees should be green, steep
   ground red, buildings blue and roads orange. The trolley avoids all of them.
3. **Flagged routes and NO ROUTE** in the list at the end. Review the routes
   in the review page (see the README, "Vetted route library") with
   `--course <id>` added.

Try the course on the PC:

```bash
python server/gps_server.py --course <id> --sim --mock-trolley
```

Then open http://127.0.0.1:8080. Press Ctrl+C to stop.

### Or use the course admin site (web page on the PC)

The Kwiver Golf course admin site does step 1 from a browser and keeps a
shared library of courses that you can preview, complete and hand out.

```bash
python builder/builder.py
```

Open http://127.0.0.1:8090, register (user name + password, kept on this PC
in `builder/work/users.json`, hashed) and sign in. Every signed-in user sees
and edits the same library. Everything the site keeps is in `builder/work/`
(gitignored), so a checkout on another PC starts empty. Copy `builder/work/`
across to keep your accounts and courses.

- **Courses** (home): every course in the library, with a checklist of
  what's missing (par, scorecard tees, stroke index, rating/slope, tee boxes,
  terrain, cart routes, scorecard photo).
- **Add a course**: search OpenStreetMap by course name (add the town and
  state if it finds nothing), check the course id, press **Build**. It runs
  `build_all.py` in `builder/work/jobs/`, one build at a time, a few minutes
  each, then adds the course to the library. Or **Import** a course already in
  the repo's `courses/`, or drop in a course file (`.zip`). Older builds that
  finished before the library existed have an **Add to library** button.
  **Several courses at one site** (e.g. Bethpage Black/Blue/Green/Red/Yellow,
  one OSM golf course whose holes carry `golf:course:name`): the build stops
  and lists them, with a **Build <name>** button for each. Each builds as its
  own course (e.g. `bethpage-black`), reusing the download, with
  `"hole_tags": {"golf:course:name": "Black"}` and `"clip": true` in its
  `course.json` (the site boundary is trimmed to that course's holes plus
  120 m). Hole refs like "Black - 7" are read by their trailing number.
  Downloads from OpenStreetMap and USGS are retried 3 times (20/40/60 s) on a
  server error; if USGS is down for longer, build again later.
- **Preview**: hole by hole over the aerial photo, turned so the tee is at
  the bottom, with yards per leg, the scorecard's tees, cart routes and their
  flags. Arrow keys step through the holes. **Cart stops** (on each hole):
  where the cart waits at the tee (T) and beside the green before the next
  hole (G). Press **Set**, click the map, then **Save stops and rebuild
  routes**; **Auto** goes back to the worked-out stop. A stop must be ground
  the cart may drive to (not on a green, tee box, bunker, under trees...).
  They're saved as `"stops"` in `course.json` (`{"tee:3": [lat, lon],
  "green:3": [lat, lon]}`), copied into `course.js`, and used by the route
  builder and the cart's live "next tee" / "beside the green" commands.
  **Cart routes** (on each hole): each leg (tee → target → green → next tee)
  is planned automatically; when the plan is wrong, press **Draw**, click
  along the way the cart should go (a click on a cart path follows the path
  from the last point, if that's on one too), then click the end stop or
  **Finish**. **Undo** takes back a click; **Auto** goes back to the planned
  route. To replace a whole hole, press **Draw whole hole**: the hole's
  planned routes disappear and you draw each leg in turn, the next one
  starting as soon as you finish one (**Skip** leaves a leg as it was;
  **Cancel** stops, keeping the legs already finished). **Auto whole hole**
  puts every leg of the hole back to the planned route; after saving, the
  rebuild plans them again. **Save routes and rebuild** saves every hole's drawn routes as
  `"routes"` in `course.json` (`{"h03-tee-green": {"pts", "by", "at"}}`). A
  drawn route replaces the planned one and is **approved**, so the cart
  drives it. Its ends follow the stops: if a stop is moved more than 15 m
  later, the route goes back to "proposed" and must be redrawn (it doesn't
  block saving other routes meanwhile). A route may
  not cross a keep-out area; ground the planner avoids (greens, tee boxes,
  water, trees...) is allowed but listed as a warning under the route. Set
  the stops first: a leg can only be drawn when both its stops exist.
- **Scorecard**: upload photos of the card (JPEG/PNG/WebP, kept on the site
  only, never in the course file), then type tees, yards, par, stroke index,
  rating and slope into the grid. Saving writes `app/scorecard.json` (format
  below). Per-tee par and stroke index: tick **Own par/SI**.
  **Read from photos** has Claude read the card into the grid (tees, yards,
  par, stroke index, rating, slope) as unsaved changes: boxes it couldn't read
  are red and its notes show under the grid. Check every number against the
  photo, then save. It needs, on this PC only, the Anthropic SDK
  (`python -m pip install anthropic`) and an API key in the
  `ANTHROPIC_API_KEY` environment variable; restart the site after setting
  them. Each read sends the photos to Anthropic and is billed to that key's
  account. Code: `builder/cardreader.py`; the last read is kept in
  `builder/work/courses/<id>/admin/card-read.json`.
- **Map edits**: fix what the map gets wrong for the cart. Saving rebuilds
  `course.js` and the cart routes on the PC (`build_course.py` and
  `build_routes.py`, no internet).
  - **Draw a cart path** for a path missing from OpenStreetMap (e.g. the link
    from one hole's path to the next): click along it from a mapped path to a
    mapped path; clicks near a path snap onto it so it joins. Saved as
    `"paths"` in `course.json` and added to `course.js` as cart paths, so
    routes follow them and the cart's map shows them. If a hole gets no
    routes, look for its paths being cut off from the rest (they must join a
    path inside the course boundary).
  - **Draw a keep-out area**: areas the cart must never drive into or route
    through (click the corners; click the first corner to close). Saved as
    `"nogo"` in `course.json`; the cart's keep-out map blocks them, cart paths
    included.
- **Manage**: rename, notes, **Download course file**, **Copy into the repo**
  (puts it in `courses/<id>/`; then commit and pack as usual), and delete
  (moved to `builder/work/trash/`, not erased).

The course file holds `golfmap-course.json` (format, id, name, holes, par,
build date, OSM id, who built it) and the `courses/<id>/` files the cart needs:
`course.json`, `app/`, `server/` and `data/osm_map.json` (format in
`server/coursepack.py`). A downloaded file goes into the repo with:

```bash
python tools/import_course.py longshore.zip
python server/gps_server.py --sim --course longshore
```

`--id <other>` imports it under another id; `--force` replaces an existing
`courses/<id>/`.

Site options: `--port`, `--work <folder>`, `--no-register` (only existing
users can sign in). It listens on 127.0.0.1 only. It is a PC tool:
`pi/update.sh` never installs it on the Pi. The logos it shows are in
`builder/Images/`.

## 2. Build the package (PC)

```bash
python tools/make_package.py
```

It writes `dist/tashua-golf-map-<date>.zip` with Tashua plus every course in
`courses/` whose `course.json` has `"share": true` (`new_course.py` sets that).

## 3. Install on the Pi

Copy the zip to the Pi, then:

```bash
unzip tashua-golf-map-<date>.zip
cd tashua-golf-map
sudo bash pi/install.sh
sudo reboot
```

Run it the same way to update. It's safe to run again.

### Updating by USB stick (no internet needed)

On the PC, commit your changes, then pack them onto the stick:

```bash
python tools/make_update.py D:```

On the Pi (the stick shows up under `/media/fampi/`):

```bash
cd ~ && tar xzf /media/fampi/<stick>/golfmap-update.tgz
sudo bash tashua-golf-map/pi/update.sh
sudo reboot
```

`update.sh` backs up the running install to `~/golfmap-backups/` first and
prints the command to undo it. Unlike `install.sh` it installs no packages, so
it works without internet; use `install.sh` for a new Pi.

## 4. Pick the course (Pi)

On the screen: **Menu**, then tap the course. The app also offers to switch
when the GPS shows the cart at another installed course. Or from a terminal
(this also clears the course picked on the screen):

```bash
sudo bash pi/set-course.sh whitney
sudo reboot
```

Use `tashua` to go back. Run it with no name to list the installed courses.

With many courses, use **Search** on the Menu, or **Hide courses** to take
the ones you don't play off the list. Hiding is saved in
`/var/lib/golf-map/hidden.json` and keeps the course's files.

### Remove a course for good (PC)

The map server can't delete files on the Pi (it can only write its state
folder), so remove the course in the repo and update the Pi as usual:

```bash
git rm -r courses/<id>
git commit -m "Remove <id>"
python tools/make_update.py D:\
```

`pi/update.sh` replaces the whole install, so the course is gone after the
update. Tashua Knolls (the project root) can't be removed this way.

### Courses over Wi-Fi (in progress)

Join a network on the cart with Settings → **Wi-Fi** (scan, tap a network,
type its password). A cart with internet (Wi-Fi or a phone hotspot) can fetch the courses the
course admin site assigns it. On the admin site, **Publish** the course (its
Manage tab, or the Carts page), then on the Carts page make a pairing code for
the owner with their courses. On the cart: Settings → **Course updates** shows the cart's
id; type the pairing code the admin site made for it, then **Check for
updates**. Downloaded courses go in `/var/lib/golf-map/courses/<id>/` and win
over the same course installed by USB. The cart needs the
site's address: `sudo bash pi/set-update-server.sh https://admin.example.com`.
Putting the site on a server with HTTPS: [HOSTING.md](HOSTING.md). Design and
status: [DELIVERY.md](DELIVERY.md).

## Scorecard: tees, yards, slope/rating, stroke index (optional)

Without one, the **Menu** offers Back/Middle/Forward tees estimated from the
mapped tee boxes, and the score shows net only for a full round. With the
course's real scorecard it shows the exact yards per tee and handicap strokes
hole by hole. Put it in `app/scorecard.json` (Tashua) or
`courses/<id>/app/scorecard.json`:

```json
{
  "tees": [
    {"name": "Blue",  "color": "#2f6fe0", "rating": 71.2, "slope": 128, "yards": [552, 365, 154, ...]},
    {"name": "White", "color": "#ffffff", "rating": 69.4, "slope": 124, "yards": [530, 350, 140, ...]}
  ],
  "hcp": [7, 15, 3, ...],
  "par": [5, 4, 3, ...]
}
```

- `tees` run back to front. Each `yards` list has one number per hole.
  `rating`, `slope` and `color` are optional.
- `hcp` is each hole's stroke index (1 = hardest). `par` is optional and
  overrides the mapped par.
- A tee can carry its own `par` and `hcp` lists when they differ by tee (on
  many cards the forward tees play to a different par and stroke index). They
  win over the course-wide ones.
- `default_tee` (optional) names the tee picked until the golfer chooses one;
  otherwise the middle one.
- The tees' total yards pick which mapped tee box the app measures from when
  there's no GPS fix (longest = farthest back; equal lengths share a box).

Example with per-tee par and stroke index:
`courses/fairchild-black/app/scorecard.json`.

## 5. Fix touch (Pi)

If taps land in the wrong spot:

1. On the map, **hold the GPS status line** (bottom right) for 3 seconds. The
   touch test opens.
2. Tap the 5 crosses. The page shows a command like
   `sudo bash pi/set-touch.sh 1.02 0.01 -0.03 ...`.
3. Run that command on the Pi, then `sudo reboot`.
4. Open the touch test again. It should say the touch is accurate. If not,
   repeat (each fix builds on the last). `sudo bash pi/set-touch.sh reset`
   undoes it.

**Pinch doesn't zoom?** Raspberry Pi OS turns touches into mouse clicks, which have
one pointer. Run `bash pi/multitouch.sh` (no sudo) once on each Pi; it takes effect
at once. `--check` shows the setting, `--undo` puts it back.
