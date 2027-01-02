# Course delivery to carts (design, in progress)

How a course gets from the Kwiver Golf course admin site (`builder/`) onto one
cart over the internet, without a USB stick. Branch `course-delivery`.

Decided (Dec 10 2026):
- The admin site will run on a **cloud server with HTTPS** (a domain and a TLS
  certificate); carts reach it from any Wi-Fi or phone hotspot.
- Cart owners get accounts on a **separate Kwiver website**; it sends course
  requests to the admin site (an API still to be designed). Admin-site users
  stay the Kwiver team.
- Carts are tied to owners with a **one-time 6-digit pairing code** the admin
  site makes and the owner types on the cart.
- "Check for updates" **only adds or updates** courses; courses no longer
  assigned stay on the cart.

```
 player ──"I want course X on my cart"──> Kwiver website / admin site
 admin  ── assigns course X to cart KW-7QF3-MX2A, publishes X ──> builder/work/
 cart   ── Wi-Fi or phone hotspot ── "Check for updates" ── GET /api/cart/updates
        <── [{id, name, version, sha256, size}] ── GET /api/cart/courses/X.zip
        ── checks sha256, unpacks into /var/lib/golf-map/courses/X/, asks before showing it
```

## 1. Cart ID

- Made by the cart's own map server (`server/updates.py`) the first time it starts, kept in
  `/var/lib/golf-map/cart.json` (write-tmp, fsync, replace):
  `{"id": "KW-7QF3-MX2A", "secret": "<64 hex>"}`.
- The id is 8 random base32 characters (no 0/O/1/I), easy to read off the
  screen and type on the website. Settings shows it under "Course updates".
- The secret never leaves the cart except in the `Authorization` header to the
  admin site. A reinstall that keeps `/var/lib/golf-map` keeps the id; wiping
  the SD card makes a new cart (the admin re-assigns it).

## 2. Carts on the admin site

- `builder/work/carts.json`: `{"carts": {id: {"secret_hash", "owner",
  "courses": [...], "paired", "paired_by", "last_seen", "last_addr",
  "installed": {course: sha256}}}, "codes": {code: {"owner", "courses", "by",
  "made", "expires"}}}`.
- **Pairing**: an admin makes a code for an owner and their courses
  (`POST /api/carts/code`, lasts a day, works once). On the cart, Settings →
  Course updates → Pair, type the code; the cart sends its id, secret and the
  code (`POST /api/cart/pair`), and the site keeps the SHA-256 of the secret.
  From then on only that secret is accepted for that id. 10 wrong codes per
  address per hour locks the address out for the hour. A cart whose SD card was
  wiped has a new id; an admin unpairs the old one.
- The admin site's **Carts** page lists paired carts (owner, last check, each
  assigned course: up to date / update waiting / not on the cart yet / not
  published), open pairing codes, and every library course with its published
  version (Publish / Publish again, flagged when edited since). Make a code
  (owner + courses), Edit a cart's owner and courses, Unpair. Each course's
  Manage tab has a Publish panel too. The cart reports what it has at each
  check and again after installing, which is where "up to date" comes from.
- The **Kwiver website** asks for courses on the owner's behalf (section 6);
  the Kwiver team can still make codes and assign courses by hand.

## 3. Packages and the download API

- **Publish**: a course goes to carts only when an admin presses *Publish to
  carts* on it, so half-finished edits in the library never reach a cart.
  Publishing packs the course (the existing `coursepack` zip) into
  `builder/work/published/<id>.zip` with `<id>.json`:
  `{"version": "2026-12-10T14:02", "sha256", "size", "name", "holes", "par"}`.
- Cart API (no cookie; every request after pairing carries
  `Authorization: Kwiver-Cart <id> <secret>`; HTTPS in production):
  - `POST /api/cart/pair {"cart", "secret", "code"}` → `{"owner"}`.
  - `GET /api/cart/updates` → `{"cart": id, "owner", "courses": [{id, name, version, sha256, size}]}`
    for the courses assigned to the cart that are published. Records
    last_seen, and what the cart has from `have=<id>:<sha256>,...`.
  - `GET /api/cart/courses/<id>.zip` → the published package, only if assigned.
- Integrity: the cart refuses a package whose size or SHA-256 doesn't match the
  listing. Over HTTPS that is enough (stdlib has no Ed25519 to check a
  signature on the Pi); if the site ever has to run over plain HTTP, add an
  HMAC of the sha256 with the cart's secret to the listing.

## 4. Check, download, install on the cart

- Downloaded courses live in **`/var/lib/golf-map/courses/<id>/`** (the
  service can't write `/opt`). `coursedir` looks there first, then the
  installed `courses/`, so a downloaded update of a USB-installed course wins.
  Tashua Knolls (`tashua`) can't be replaced this way.
- Settings → **Check for updates**: the server asks the admin site
  (`GET /api/cart/updates`), compares each course's sha256 with
  `/var/lib/golf-map/courses/installed.json`, and downloads what's new or
  changed, one at a time:
  1. stream to `courses/.dl-<id>.zip.part`, fsync, check size and SHA-256;
  2. check free space (2x the unpacked size);
  3. unpack to `courses/.<id>.import/` (the `coursepack` checks: no `..`,
     only course files, course.js must parse), fsync every file;
  4. `<id>` → `.<id>.old`, `.<id>.import` → `<id>`, fsync the folder,
     delete `.<id>.old`; then update `installed.json`.
  On start the server cleans up `.part` and `.import` and, if a power cut fell
  between the two renames of step 4 (`<id>` missing, `.<id>.old` there), puts
  the old one back. Anything that fails leaves the old course in place.
- **Never switches course on its own.** A new course just appears in the course
  list. If the course on screen was updated, the screen says so and offers
  "Restart now" (the same restart as a course switch); otherwise it loads at
  the next start.
- **Checks by itself** (paired carts only): a minute after start, then every
  15 minutes (every 5 while the site can't be reached, e.g. no Wi-Fi on the
  course). It installs the same way as the button. A check that finds nothing,
  or can't reach the site, leaves the Settings message alone; `/api/updates`
  has `auto: {at, reached}` for the last one. If the course on screen was
  updated, a **"Course updated – Restart to load it"** banner appears over the
  map (left of Flyover); Restart asks first, "Not now" hides it until the next
  update. Publishing a course on the admin site (e.g. new cart stops) reaches a
  paired cart with Wi-Fi within about 15 minutes.
- Downloads run in a background thread; the screen polls
  `GET /api/updates` for progress (state, course, bytes, message).

## 5. Wi-Fi from the touch screen

- The map service can't run `nmcli` (sandboxed: no D-Bus, no `AF_UNIX`, no
  privileges), and shouldn't. A small root helper does it:
  `golf-map-wifi.path` watches `/run/golf-map/wifi-request.json`; when the
  server (`server/wifi.py`) writes a request (`scan`, `connect {ssid,
  password}`, `forget {ssid}`), `golf-map-wifi.service` runs
  `pi/wifi_helper.py` (installed as `/opt/tashua-golf-map/wifi_helper.py`),
  which deletes the request at once, checks it (known command, SSID 1-32
  bytes not starting with `-`, WPA password 8-63 characters), runs `nmcli`
  with an argument list (no shell) and writes `wifi-status.json`: the device,
  the network joined, internet (`nmcli networking connectivity check`), the
  networks in range (strongest per name, saved, active). No passwords in it.
- `/run/golf-map` is the map service's `RuntimeDirectory` (in memory), so a
  typed password never reaches the SD card; it goes into NetworkManager's own
  profile store. A wrong password's profile is deleted again.
- Settings → **Wi-Fi**: networks in range (signal bars, lock, Saved /
  Connected), Scan; tap one: Join (open or saved), Forget, New password, or
  the password keyboard (letters with one-letter Shift, symbols, Show/Hide).
  Course updates shows which network the cart is on. Saved networks rejoin by
  themselves (NetworkManager).
- Endpoints: `GET /api/wifi`, `POST /api/wifi {"cmd": "scan"|"connect"|"forget", ...}`.
  No answer from the helper in 25 s: "The Wi-Fi helper isn't answering".
- PC: `--mock-wifi` answers with a pretend NetworkManager (`FakeNmcli` in
  `server/wifi.py`, run through the real helper's code): "Home Wi-Fi" takes
  `golfcart1`, "Phone" is saved.

## 6. Requests from the Kwiver website

The website is in `website/` (setup: [HOSTING.md](HOSTING.md), "The Kwiver website").
The website (separate, its own owner accounts) talks to the admin site server
to server: `Authorization: Kwiver-Site <key>`, POSTs with
`X-Trolley-Client: 1` and JSON. The key comes from
`builder.py --work <dir> --new-site-key` (printed once; the site keeps its
SHA-256 in `site.json`; making a new one replaces the old; restart after).
Send a `User-Agent` of your own: Cloudflare refuses Python's default (403,
error 1010). Every call names the website's `account` id, and sees only that account's
requests and carts; the website must only send the signed-in owner's own id.

- `GET /api/site/courses` → published courses `[{id, name, holes, par, version}]`.
- `POST /api/site/requests {"account", "owner", "cart"?, "courses"?, "wish"?, "note"?}`
  → the request. `cart` is one of the account's paired carts (courses are
  added to it) or left out (a new cart). `courses` are ids from the list
  above; `wish` (≤ 200) describes a course not there yet; `note` ≤ 500. At
  most 10 waiting per account.
- `GET /api/site/requests?account=` (newest first), `GET /api/site/requests/<id>?account=`.
- `POST /api/site/requests/<id>/cancel {"account"}`, while it's waiting.
- `GET /api/site/carts?account=` → `[{cart, owner, last_seen, courses: [{id, name, state}]}]`,
  state: on the cart / update waiting / waiting to download / not ready.

A request's `status`: `new` (waiting for Kwiver), `ready` (added to the cart's
list; it downloads them at its next check), `code` (with `code` and
`code_expires`: show the owner the 6-digit code to type on the new cart; a
week), `code expired`, `paired` (with `cart`), `declined` (with `answer`, for
the owner), `cancelled`. Stored in `requests.json`; a code from a request
carries the account, so the cart it pairs is that account's.

On the admin site's **Carts** page, *Requests from the Kwiver website* lists
them, waiting ones first. Approve with the courses to give (published ones;
for a wish, build and publish the course first) or Decline with a reason.
Approving an expired code makes a new one. (`POST /api/requests/<id>/approve
{"courses"}`, `/decline {"answer"}`, admin sign-in.)

## First slice (built on this branch, tested on the PC)

- Cart: `server/updates.py` (id, pairing, check, download, verify, install,
  power-cut recovery); `coursedir.use_downloads()` reads `<state>/courses`;
  Settings → **Course updates** (cart id, Pair with a number pad, Check for
  updates with a progress bar, downloaded courses, Restart now);
  `--updates-url` or `GOLFMAP_UPDATES_URL` for the admin site's address
  (`pi/set-update-server.sh` writes a drop-in). Hosting: [HOSTING.md](HOSTING.md).
- Admin site (`builder/builder.py`): `carts.json`, publish, pairing codes,
  assign, unpair (API only), and the cart API.
- `coursepack.py` moved from `tools/` to `server/` (the cart unpacks with it;
  only `app/` and `server/` are installed on the Pi), with a `durable` mode
  that fsyncs every file and folder.

- Admin site Carts page and the Manage tab's Publish panel (Dec 10).
- Wi-Fi from the touch screen (section 5, Dec 10).

Next: try it all on the Pi; hosting the admin site with HTTPS; the Kwiver
website's request API.
