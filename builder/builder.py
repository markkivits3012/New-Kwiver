#!/usr/bin/env python3
"""Kwiver Golf course admin: a PC web page that builds courses from
OpenStreetMap and keeps a shared library of them to preview hole by hole,
complete (scorecard, photos), fence off ground the cart must avoid, and hand
out as course files (.zip) or copy into the repo's courses/.

    python builder/builder.py              # then open http://127.0.0.1:8090
    python3 builder.py --hosted --work /var/lib/kwiver-admin
                                           # on the internet, behind Caddy (HTTPS): see HOSTING.md
    python3 builder.py --work ... --add-user NAME    # make an account or reset its password
    python3 builder.py --work ... --remove-user NAME # delete an account
    python3 builder.py --work ... --new-site-key     # the Kwiver website's API key (replaces the old one)

Needs what tools/build_all.py needs: internet and Pillow. Everything it keeps
goes in builder/work/ (gitignored): users.json, courses/<id>/ (the library:
the same layout as the repo's courses/<id>/, plus admin/ with photos and
notes that never go into a course file), jobs/ (build logs), trash/ (deleted
courses). It is a PC tool: pi/update.sh never installs it.

API (JSON; POSTs need the header X-Trolley-Client: 1, like the cart server):
    POST /api/register   {"user", "password"}   open unless --no-register
    POST /api/login      {"user", "password"}   sets the session cookie
    POST /api/logout
    GET  /api/me         {"user"} or {"user": null}
    GET  /api/search?q=  OSM golf courses matching the name
    POST /api/build      {"osm": "way/123", "id"}   queue a build of a search hit
    GET  /api/jobs       builds and updates, newest first
    GET  /api/jobs/<job>/log         build output (text)
    GET  /api/jobs/<job>/check.png   terrain check image
    POST /api/jobs/<job>/adopt       add a finished build to the library
    POST /api/jobs/<job>/split       {"course": "Black"}  build one course of a multi-course site
    GET  /api/courses                the library
    GET  /api/courses/<id>           course.js, scorecard, keep-out areas, photos, checks
    GET  /api/courses/<id>/app/<f>   aerial tiles, review/keepout.png
    GET  /api/courses/<id>/photos/<f>
    GET  /api/courses/<id>/course.zip
    POST /api/courses/<id>/scorecard {"tees", "par", "hcp", "default_tee"}
    POST /api/courses/<id>/nogo      {"zones": [{"name", "pts"}], "paths": [{"name", "pts"}]}
                                     keep-out areas and drawn cart paths; rebuilds routes
    POST /api/courses/<id>/info      {"name", "notes"}   a new name rebuilds course.js
    POST /api/courses/<id>/stops     {"stops": {"tee:3": [lat, lon], "green:3": [...]}}  rebuilds routes
    POST /api/courses/<id>/routes    {"routes": {"h03-tee-green": [[lat, lon], ...]}}  every hand-drawn
                                     cart route (replaces the planned ones, approved); rebuilds routes
    POST /api/courses/<id>/photos?name=   raw image body (JPEG, PNG or WebP)
    POST /api/courses/<id>/photos/delete  {"name"}
    POST /api/courses/<id>/read-card {"photos": [names]}   read the card with Claude (cardreader.py)
    POST /api/courses/<id>/to-repo   {"force"}   copy into the repo's courses/<id>/
    POST /api/courses/<id>/delete    {"confirm": "<id>"}   moves it to work/trash/
    GET  /api/repo                   repo courses that can be imported
    POST /api/import                 {"repo": "<id>"}   or a raw .zip body (course file)
    POST /api/courses/<id>/publish   pack the course as it is now for carts
    GET  /api/carts                  carts, open pairing codes, published packages
    POST /api/carts/code             {"owner", "courses": [id]}   a one-time pairing code (a day)
    POST /api/carts/<cart>/assign    {"courses": [id], "owner"}
    POST /api/carts/<cart>/unpair
    POST /api/requests/<req>/approve {"courses": [id]}   assign them, or make the owner's pairing code
    POST /api/requests/<req>/decline {"answer"}
Kwiver website API (server to server; Authorization: Kwiver-Site <key> from --new-site-key;
POSTs need X-Trolley-Client: 1; the website keeps its own accounts and sends their ids):
    GET  /api/site/courses                       published courses owners can ask for
    GET  /api/site/carts?account=                that account's paired carts and their courses
    GET  /api/site/requests?account=             that account's requests, newest first
    GET  /api/site/requests/<req>?account=
    POST /api/site/requests  {"account", "owner", "cart"?, "courses"?: [id], "wish"?, "note"?}
    POST /api/site/requests/<req>/cancel {"account"}   only while it's waiting
Cart API (no session; carts send Authorization: Kwiver-Cart <cart id> <secret>; DELIVERY.md):
    POST /api/cart/pair              {"cart", "secret", "code"}   no Authorization needed
    GET  /api/cart/updates?have=id:sha256,...   the published courses assigned to the cart
    GET  /api/cart/courses/<id>.zip  one of them
POST replies are {"ok": bool, "msg": ...} like the cart server's.
"""
import argparse
import hashlib
import hmac
import json
import os
import queue
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
TOOLS = os.path.join(ROOT, "tools")
WEB = os.path.join(HERE, "web")
IMAGES = os.path.join(HERE, "Images")
sys.path.insert(0, os.path.join(ROOT, "server"))
sys.path.insert(0, TOOLS)
import cardreader  # noqa: E402  (builder/, next to this file)
import coursedir  # noqa: E402
import coursepack  # noqa: E402
import new_course  # noqa: E402

MAX_JSON = 256_000
MAX_PHOTO = 15_000_000
MAX_ZIP = 300_000_000
SESSION_S = 12 * 3600
PBKDF2_ITERS = 200_000
RESERVED = (coursedir.DEFAULT, "knolls", "glen")
ID_RE = r"[a-z0-9_-]{1,40}"
STATIC = {"/": ("index.html", "text/html"), "/builder.js": ("builder.js", "text/javascript"),
          "/map.js": ("map.js", "text/javascript"), "/style.css": ("style.css", "text/css")}
PHOTO_TYPES = {b"\xff\xd8\xff": ".jpg", b"\x89PNG": ".png", b"RIFF": ".webp"}
CTYPES = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp", ".svg": "image/svg+xml"}

_cfg = {"work": None, "register": True, "hosted": False, "http": False}
LOGIN_FAILS = 10        # wrong passwords per address per 15 minutes before it's locked out
_login_fails = {}       # address -> [times]
_lock = threading.Lock()
_users = {}      # name -> {"salt", "hash", "iters", "created"}
_sessions = {}   # token -> (user, expires)
_jobs = {}       # job id -> job dict (also saved as jobs/<id>/job.json)
_hits = {}       # "way/123" -> Nominatim hit, from searches this run
_queue = queue.Queue()
_nominatim = {"last": 0.0, "cache": {}, "lock": threading.Lock()}


def write_json(path, data):
    """write-tmp, fsync, replace, like server/store.py"""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def work(*parts):
    return os.path.join(_cfg["work"], *parts)


def lib(*parts):
    return work("courses", *parts)


def stamp():
    return time.strftime("%Y-%m-%d %H:%M")


# --- accounts -------------------------------------------------------------

def _hash(pw, salt, iters):
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), iters).hex()


def register(name, pw):
    if not _cfg["register"]:
        return False, "registration is closed"
    if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9_.-]{3,32}", name):
        return False, "user name: 3-32 lowercase letters, digits, . _ -"
    if not isinstance(pw, str) or not 8 <= len(pw) <= 200:
        return False, "password: at least 8 characters"
    salt = secrets.token_hex(16)
    with _lock:
        if name in _users:
            return False, "that user name is taken"
        _users[name] = {"salt": salt, "hash": _hash(pw, salt, PBKDF2_ITERS), "iters": PBKDF2_ITERS,
                        "created": stamp()}
        write_json(work("users.json"), _users)
    return True, name


def add_user(name):
    """--add-user: on the server's command line, so no one can sign up over the internet.
    The running site reads users.json at start: restart it afterwards."""
    import getpass
    if not re.fullmatch(r"[a-z0-9_.-]{3,32}", name):
        sys.exit("user name: 3-32 lowercase letters, digits, . _ -")
    pw = getpass.getpass(f"Password for {name}: ")
    if pw != getpass.getpass("Again: "):
        sys.exit("the passwords don't match")
    if not 8 <= len(pw) <= 200:
        sys.exit("password: at least 8 characters")
    salt = secrets.token_hex(16)
    new = name not in _users
    _users[name] = {**_users.get(name, {}), "salt": salt, "hash": _hash(pw, salt, PBKDF2_ITERS),
                    "iters": PBKDF2_ITERS, "created": _users.get(name, {}).get("created") or stamp()}
    write_json(work("users.json"), _users)
    print(f"{'Added' if new else 'New password for'} {name}. Restart the site to use it"
          " (sudo systemctl restart kwiver-admin).")


def remove_user(name):
    """--remove-user: courses they built stay. Restart the site afterwards, like add_user."""
    if name not in _users:
        sys.exit(f"no account called {name}; there are: {', '.join(sorted(_users)) or 'none'}")
    del _users[name]
    write_json(work("users.json"), _users)
    print(f"Removed {name}. Left: {', '.join(sorted(_users)) or 'none'}. Restart the site"
          " (sudo systemctl restart kwiver-admin).")


def check_password(name, pw):
    u = _users.get(name) if isinstance(name, str) else None
    if not u or not isinstance(pw, str):
        time.sleep(0.5)  # same cost for unknown users; slows guessing
        return False
    return hmac.compare_digest(u["hash"], _hash(pw, u["salt"], u["iters"]))


def new_session(name):
    token = secrets.token_urlsafe(32)
    with _lock:
        now = time.time()
        for t in [t for t, (_, exp) in _sessions.items() if exp < now]:
            del _sessions[t]
        _sessions[token] = (name, now + SESSION_S)
    return token


# --- search ---------------------------------------------------------------

def slug(name):
    s = re.sub(r"\b(golf|country|club|course|links|gc|cc)\b", " ", name.lower())
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:40].strip("-")
    return s if s and s not in RESERVED else "course"


def search(q):
    q = " ".join(q.split())[:120]
    if len(q) < 3:
        return False, "type at least 3 letters"
    with _nominatim["lock"]:  # Nominatim's policy: at most 1 request a second, and cache
        hits = _nominatim["cache"].get(q.lower())
        if hits is None:
            try:
                tries = [q] if "golf" in q.lower() else [q, q + " golf course"]
                for t in tries:
                    time.sleep(max(0.0, _nominatim["last"] + 1.1 - time.time()))
                    _nominatim["last"] = time.time()
                    hits = new_course.search(t)
                    if hits:
                        break
            except OSError as e:
                return False, f"OpenStreetMap search failed: {e}"
            _nominatim["cache"][q.lower()] = hits
        for h in hits:
            _hits[f"{h['osm_type']}/{h['osm_id']}"] = h
    have = {}
    for cid in lib_ids():
        have.setdefault((read_json(lib(cid, "course.json"), {}) or {}).get("outline"), []).append(cid)
    out = []
    for h in hits:
        osm = f"{h['osm_type']}/{h['osm_id']}"
        name = h.get("name") or h["display_name"].split(",")[0]
        out.append({"osm": osm, "name": name, "place": h["display_name"], "id": free_id(slug(name)),
                    "in_library": have.get(osm, [])})
    return True, out


# --- library --------------------------------------------------------------

def lib_ids():
    d = lib()
    return sorted(c for c in os.listdir(d) if re.fullmatch(ID_RE, c)
                  and os.path.isfile(os.path.join(d, c, "app", "course.js"))) if os.path.isdir(d) else []


def taken(cid):
    """In the library, or a build queued or running under that id."""
    return os.path.exists(lib(cid)) or any(
        j["course"] == cid and j.get("kind", "build") == "build" and j["status"] in ("queued", "running")
        for j in _jobs.values())


def free_id(cid):
    if not taken(cid) and cid not in RESERVED:
        return cid
    n = 2
    while taken(f"{cid[:36]}-{n}"):
        n += 1
    return f"{cid[:36]}-{n}"


def busy(cid):
    return any(j["course"] == cid and j.get("kind") == "update" and j["status"] in ("queued", "running")
               for j in _jobs.values())


def course_js(cid):
    with open(lib(cid, "app", "course.js"), encoding="utf-8") as f:
        return coursepack._course_js(f.read())


def meta(cid):
    return read_json(lib(cid, "admin", "meta.json"), {}) or {}


def save_meta(cid, **changes):
    os.makedirs(lib(cid, "admin"), exist_ok=True)
    m = {**meta(cid), **changes}
    write_json(lib(cid, "admin", "meta.json"), m)
    return m


def photos(cid):
    d = lib(cid, "admin", "photos")
    return sorted(f for f in os.listdir(d) if os.path.splitext(f)[1] in CTYPES) if os.path.isdir(d) else []


def aerial(cid):
    """app/aerial/aerial.js (window.AERIAL = {...}) as data, or None."""
    try:
        with open(lib(cid, "app", "aerial", "aerial.js"), encoding="utf-8") as f:
            return coursepack._course_js(f.read())
    except (OSError, ValueError):
        return None


def checks(cid, c, sc):
    """What the course file has and what it's missing, for the checklist."""
    holes = c["holes"]
    n = len(holes)
    tees = (sc or {}).get("tees") or []
    gaps = sorted(set(range(1, n + 1)) - {h["no"] for h in holes})
    no_par = [h["no"] for h in holes if not h.get("par")]
    no_box = [h["no"] for h in holes if not h.get("tees")]
    card_par = bool((sc or {}).get("par")) or (tees and all(t.get("par") for t in tees))
    card_hcp = bool((sc or {}).get("hcp")) or (tees and all(t.get("hcp") for t in tees))
    nums = lambda xs: ", ".join(map(str, xs[:6])) + ("…" if len(xs) > 6 else "")  # noqa: E731
    out = [
        ("holes", n in (9, 18) and not gaps, f"{n} holes mapped" + (f", hole {nums(gaps)} missing" if gaps else "")),
        ("par", not no_par or card_par,
         "Par for every hole" if not no_par or card_par else f"No par for hole {nums(no_par)}: add the scorecard"),
        ("scorecard", bool(tees), f"Scorecard: {len(tees)} tee{'s' if len(tees) != 1 else ''}" if tees
         else "No scorecard tees (yards are estimated from the map)"),
        ("hcp", card_hcp or all(h.get("hcp") for h in holes), "Stroke index"),
        ("rating", bool(tees) and all(t.get("rating") and t.get("slope") for t in tees), "Rating and slope"),
        ("teeboxes", not no_box, "Tee boxes mapped" if not no_box else f"No tee box mapped on hole {nums(no_box)}"),
        ("terrain", os.path.isfile(lib(cid, "server", "terrain.json")), "Terrain (trees, slopes, buildings)"),
        ("routes", os.path.isfile(lib(cid, "server", "routes.json")), "Cart routes"),
        ("photos", bool(photos(cid)), "Scorecard photo on file"),
    ]
    return [{"key": k, "ok": bool(ok), "text": t} for k, ok, t in out]


def summary(cid):
    c = course_js(cid)
    sc = read_json(lib(cid, "app", "scorecard.json"))
    a = aerial(cid) or {}
    wide = next((t["src"] for t in a.get("tiles", []) if "wide" in t["src"]), None)
    nogo = (read_json(lib(cid, "course.json"), {}) or {}).get("nogo", [])
    return {"id": cid, "name": c["name"], "holes": len(c["holes"]), "built": c.get("built"),
            "par": sum(p or 0 for p in pars(c, sc)), "meta": meta(cid), "busy": busy(cid),
            "thumb": wide, "nogo": len(nogo), "checks": checks(cid, c, sc)}


def safe_summary(cid):
    try:
        return summary(cid)
    except (OSError, ValueError, KeyError) as e:  # course.js mid-rewrite, or damaged
        return {"id": cid, "name": cid, "busy": busy(cid), "error": str(e), "checks": [], "meta": meta(cid)}


def pars(c, sc):
    card = (sc or {}).get("par")
    return [(card[i] if card and i < len(card) and card[i] else h.get("par")) for i, h in enumerate(c["holes"])]


def detail(cid):
    c = course_js(cid)
    sc = read_json(lib(cid, "app", "scorecard.json"))
    cfg = read_json(lib(cid, "course.json"), {}) or {}
    rt = read_json(lib(cid, "server", "routes.json"))
    routes = [{"id": r["id"], "hole": r["hole"], "pts": r["pts"], "flags": r.get("flags") or [],
               "hand": bool(r.get("hand")), "status": r.get("status")} for r in rt["routes"]] if rt else []
    ups = sorted((j for j in _jobs.values() if j["course"] == cid and j.get("kind") == "update"),
                 key=lambda j: j["id"])
    return {**summary(cid), "course": c, "scorecard": sc, "config": cfg, "aerial": aerial(cid),
            "grid": rt and rt.get("grid"), "routes": routes, "photos": photos(cid),
            "last_update": public(ups[-1]) if ups else None,
            "stops": stops_in_use(rt), "legs": legs_of(rt),
            "card_reader": dict(zip(("ok", "why"), cardreader.available()))}


def _num(v, lo, hi, what, kind=int):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi or (kind is int and v != int(v)):
        raise ValueError(f"{what}: {lo} to {hi}")
    return kind(v)


def _per_hole(v, n, lo, hi, what, unique=False):
    if not isinstance(v, list) or len(v) != n:
        raise ValueError(f"{what}: one number per hole ({n})")
    out = [_num(x, lo, hi, what) for x in v]
    if unique and len(set(out)) != n:
        raise ValueError(f"{what}: each number once")
    return out


def clean_scorecard(sc, n):
    """Check a scorecard from the page; the format is in BUILDING.md."""
    if not isinstance(sc, dict) or not isinstance(sc.get("tees", []), list) or len(sc.get("tees", [])) > 10:
        raise ValueError("bad scorecard")
    out = {"tees": []}
    for t in sc.get("tees", []):
        if not isinstance(t, dict):
            raise ValueError("bad tee")
        name = t.get("name")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 20:
            raise ValueError("tee name: 1-20 characters")
        name = name.strip()
        if name in [x["name"] for x in out["tees"]]:
            raise ValueError(f"two tees named {name}")
        tee = {"name": name}
        if t.get("color"):
            if not isinstance(t["color"], str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", t["color"]):
                raise ValueError(f"{name} tee colour: #rrggbb")
            tee["color"] = t["color"].lower()
        if t.get("rating") is not None:
            tee["rating"] = round(_num(t["rating"], 20, 90, f"{name} rating", float), 1)
        if t.get("slope") is not None:
            tee["slope"] = _num(t["slope"], 55, 155, f"{name} slope")
        tee["yards"] = _per_hole(t.get("yards"), n, 30, 999, f"{name} yards")
        if t.get("par"):
            tee["par"] = _per_hole(t["par"], n, 3, 6, f"{name} par")
        if t.get("hcp"):
            tee["hcp"] = _per_hole(t["hcp"], n, 1, max(n, 18), f"{name} stroke index", unique=True)
        out["tees"].append(tee)
    if sc.get("hcp"):
        out["hcp"] = _per_hole(sc["hcp"], n, 1, max(n, 18), "stroke index", unique=True)
    if sc.get("par"):
        out["par"] = _per_hole(sc["par"], n, 3, 6, "par")
    if sc.get("default_tee"):
        if sc["default_tee"] not in [t["name"] for t in out["tees"]]:
            raise ValueError("default tee: not one of the tees")
        out["default_tee"] = sc["default_tee"]
    return out


def save_scorecard(user, cid, sc):
    try:
        sc = clean_scorecard(sc, len(course_js(cid)["holes"]))
    except ValueError as e:
        return False, str(e)
    path = lib(cid, "app", "scorecard.json")
    with _lock:
        if not sc["tees"] and "par" not in sc and "hcp" not in sc:
            if os.path.exists(path):
                os.remove(path)
        else:
            write_json(path, sc)
        save_meta(cid, updated=stamp(), updated_by=user)
    return True, read_json(path)


def save_stops(user, cid, stops):
    """Cart stops set by hand: {"tee:<hole>" or "green:<hole>": [lat, lon]}.
    Each must be ground the cart may drive to (the cart's own keep-out map
    decides); saving rebuilds course.js and the routes, like keep-out areas."""
    cfg = read_json(lib(cid, "course.json"))
    if cfg is None:
        return False, "this course has no course.json, so it can't be rebuilt here"
    if not isinstance(stops, dict) or len(stops) > 100:
        return False, "bad stops"
    c = course_js(cid)
    nos = {h["no"] for h in c["holes"]}
    from keepout import KeepOut
    k = KeepOut(c, terrain=lib(cid, "server", "terrain.json"))
    out = {}
    for key, p in stops.items():
        m = re.fullmatch(r"(tee|green):(\d+)", key) if isinstance(key, str) else None
        if not m or int(m.group(2)) not in nos:
            return False, f"bad stop {key!r}"
        try:
            p = [round(float(p[0]), 7), round(float(p[1]), 7)]
        except (TypeError, ValueError, IndexError, KeyError):
            return False, f"bad position for {key}"
        ok, why = k.check(p)
        if not ok:
            what = "tee" if m.group(1) == "tee" else "green-side"
            return False, f"hole {m.group(2)} {what} stop is {why}: pick a spot the cart can drive to"
        out[key] = p
    if busy(cid):
        return False, "this course is being updated; try again when it's done"
    with _lock:
        cfg["stops"] = dict(sorted(out.items(), key=lambda kv: (int(kv[0].split(":")[1]), kv[0])))
        write_json(lib(cid, "course.json"), cfg)
        save_meta(cid, updated=stamp(), updated_by=user)
    return queue_update(user, cid, "cart stops")


def stops_in_use(rt):
    """Where each stop is: routes.json "spots", or (older builds) from the
    routes: a route starts at its from stop and ends at its to stop."""
    out = dict((rt or {}).get("spots") or {})
    for r in (rt or {}).get("routes", []):
        out.setdefault(r["from"], r["pts"][0])
        out.setdefault(r["to"], r["pts"][-1])
    return out


def legs_of(rt):
    """Every leg of the round (tee -> targets -> green -> next tee), planned or
    not: routes.json "legs", or (older builds) the routes there are."""
    if rt and rt.get("legs"):
        return rt["legs"]
    return [{x: r[x] for x in ("id", "hole", "from", "to", "from_label", "to_label")} for r in (rt or {}).get("routes", [])]


HAND_END_M = 15  # a drawn route must start and end this close to its leg's stops


def save_routes(user, cid, routes):
    """Cart routes drawn by hand: {route id: [[lat, lon], ...]} for every leg
    drawn (a leg left out goes back to the planner). Each runs from its leg's
    stop to the next and may not cross a keep-out area; it goes in course.json
    "routes" and tools/build_routes.py uses it, approved, instead of planning."""
    cfg = read_json(lib(cid, "course.json"))
    rt = read_json(lib(cid, "server", "routes.json"))
    if cfg is None or rt is None:
        return False, "this course has no course.json or cart routes, so it can't be rebuilt here"
    if not isinstance(routes, dict) or len(routes) > 200:
        return False, "bad routes"
    legs = {g["id"]: g for g in legs_of(rt)}
    spots = stops_in_use(rt)
    try:
        lines = _shapes([{"name": rid, "pts": pts} for rid, pts in routes.items()], cfg["bbox"], 2, "route")
    except ValueError as e:
        return False, str(e)
    from keepout import CODES, KeepOut
    k = KeepOut(course_js(cid), terrain=lib(cid, "server", "terrain.json"))
    old = cfg.get("routes") or {}
    out = {}
    for rid, z in zip(routes, lines):
        g, pts = legs.get(rid), z["pts"]
        if not g:
            return False, f"unknown route {rid!r}"
        name = f"{g['from_label']} to {g['to_label']}"
        prev = old.get(rid)
        # a route saved before keeps its ends even if a stop has moved since: build_routes.py
        # moves them onto the stops and flags it, so it mustn't block saving other routes
        same = bool(prev) and prev.get("pts") == pts
        for p, key in ((pts[0], g["from"]), (pts[-1], g["to"])):
            if key not in spots or (not same and k.length_m([p, spots[key]]) > HAND_END_M):
                return False, f"{name}: start and end the route at its stops"
        for a, b in zip(pts, pts[1:]):
            if any(0 <= i < k.w and 0 <= j < k.h and k.code[j * k.w + i] == CODES["nogo"]
                   for i, j in k.cells_on(k.xy(a), k.xy(b))):
                return False, f"{name} crosses a keep-out area"
        out[rid] = prev if same else {"pts": pts, "by": user, "at": stamp()}
    if busy(cid):
        return False, "this course is being updated; try again when it's done"
    with _lock:
        cfg["routes"] = dict(sorted(out.items()))
        if not cfg["routes"]:
            del cfg["routes"]
        write_json(lib(cid, "course.json"), cfg)
        save_meta(cid, updated=stamp(), updated_by=user)
    return queue_update(user, cid, "cart routes")


def _shapes(items, bbox, least, what):
    """Check drawn shapes [{"name", "pts": [[lat, lon], ...]}]; returns the clean list."""
    if not isinstance(items, list) or len(items) > 200:
        raise ValueError(f"too many {what}s")
    w, s, e, n = bbox
    out = []
    for z in items:
        pts = z.get("pts") if isinstance(z, dict) else None
        if not isinstance(pts, list) or not least <= len(pts) <= 500:
            raise ValueError(f"each {what} needs {least} to 500 points")
        try:
            pts = [[round(_num(p[0], s - 0.02, n + 0.02, "latitude", float), 7),
                    round(_num(p[1], w - 0.02, e + 0.02, "longitude", float), 7)] for p in pts]
        except (ValueError, TypeError, IndexError, KeyError):
            raise ValueError(f"a {what} is outside the course")
        name = z.get("name") if isinstance(z.get("name"), str) else ""
        out.append({"name": name.strip()[:60], "pts": pts})
    return out


def save_map_edits(user, cid, zones, paths):
    """Keep-out areas and cart paths drawn on the page go in course.json;
    rebuilding course.js and the routes puts them in front of the cart."""
    cfg = read_json(lib(cid, "course.json"))
    if cfg is None:
        return False, "this course has no course.json, so it can't be rebuilt here"
    try:
        zones = _shapes(zones, cfg["bbox"], 3, "area")
        paths = _shapes(paths if paths is not None else cfg.get("paths", []), cfg["bbox"], 2, "path")
    except ValueError as e:
        return False, str(e)
    if busy(cid):
        return False, "this course is being updated; try again when it's done"
    with _lock:
        cfg["nogo"] = zones
        cfg["paths"] = paths
        write_json(lib(cid, "course.json"), cfg)
        save_meta(cid, updated=stamp(), updated_by=user)
    return queue_update(user, cid, "map edits")


def save_info(user, cid, name, notes):
    if not isinstance(notes, str) or len(notes) > 5000:
        return False, "notes: up to 5000 characters"
    cfg = read_json(lib(cid, "course.json"))
    rebuild = False
    with _lock:
        if isinstance(name, str) and name.strip() and cfg is not None and name.strip() != cfg.get("name"):
            if not 2 <= len(name.strip()) <= 80:
                return False, "name: 2-80 characters"
            if busy(cid):
                return False, "this course is being updated; try again when it's done"
            cfg["name"] = name.strip()
            write_json(lib(cid, "course.json"), cfg)
            rebuild = True
        m = save_meta(cid, notes=notes, updated=stamp(), updated_by=user)
    if rebuild:
        queue_update(user, cid, "new name")
    return True, m


def add_photo(user, cid, name, body):
    ext = next((x for magic, x in PHOTO_TYPES.items() if body.startswith(magic)), None)
    if not ext or (ext == ".webp" and body[8:12] != b"WEBP"):
        return False, "photos: JPEG, PNG or WebP"
    base = re.sub(r"[^a-zA-Z0-9_-]+", "-", os.path.splitext(name or "")[0]).strip("-")[:40] or "photo"
    fname = f"{time.strftime('%Y%m%d-%H%M%S')}-{base}{ext}"
    d = lib(cid, "admin", "photos")
    os.makedirs(d, exist_ok=True)
    tmp = os.path.join(d, fname + ".tmp")
    with open(tmp, "wb") as f:
        f.write(body)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, os.path.join(d, fname))
    save_meta(cid, updated=stamp(), updated_by=user)
    return True, photos(cid)


def read_card(user, cid, names):
    """Read the scorecard in the course's photos (all of them, or the ones
    named); the page puts the result in the grid for a person to check."""
    have = photos(cid)
    names = names if isinstance(names, list) and names else have
    if not names or any(x not in have for x in names):
        return False, "upload a photo of the scorecard first"
    ok, card = cardreader.read([lib(cid, "admin", "photos", x) for x in names], len(course_js(cid)["holes"]))
    if ok:  # keep what was read, for checking later what the model saw
        write_json(lib(cid, "admin", "card-read.json"), {"at": stamp(), "by": user, "photos": names, **card})
    return ok, card


def delete_photo(cid, name):
    if not isinstance(name, str) or name not in photos(cid):
        return False, "no such photo"
    os.remove(lib(cid, "admin", "photos", name))
    return True, photos(cid)


def delete_course(user, cid, confirm):
    if confirm != cid:
        return False, "type the course id to confirm"
    if busy(cid):
        return False, "this course is being updated; try again when it's done"
    os.makedirs(work("trash"), exist_ok=True)
    dest = work("trash", f"{cid}-{time.strftime('%Y%m%d-%H%M%S')}")
    with _lock:
        save_meta(cid, deleted=stamp(), deleted_by=user)
        os.replace(lib(cid), dest)
    return True, f"deleted; a copy is in {dest}"


def pack(cid, user):
    os.makedirs(work("exports"), exist_ok=True)
    out = work("exports", f"{cid}.zip")
    m = meta(cid)
    coursepack.pack(lib(cid), cid, out, built_by=m.get("built_by") or user, builder="Kwiver Golf course admin")
    return out


def to_repo(user, cid, force):
    if os.path.isdir(coursedir.base(cid)) and not force:
        return False, "exists"
    if busy(cid):
        return False, "this course is being updated; try again when it's done"
    os.makedirs(coursedir.COURSES, exist_ok=True)
    try:
        coursepack.unpack(pack(cid, user), coursedir.COURSES, cid, force=True)
    except (ValueError, OSError) as e:
        return False, f"not copied: {e}"
    save_meta(cid, to_repo=stamp(), to_repo_by=user)
    return True, coursedir.base(cid)


def repo_list():
    have = set(lib_ids())
    out = []
    for cid in coursedir.ids():
        if cid == coursedir.DEFAULT or not os.path.isfile(coursedir.path(cid, "course.json")):
            continue  # Tashua and hand-drawn test courses can't be rebuilt from OSM here
        try:
            name = coursedir.load_course(cid)["name"]
        except (OSError, ValueError):
            continue
        out.append({"id": cid, "name": name, "in_library": cid in have})
    return out


def import_zip(user, zpath, cid=None, source="course file"):
    try:
        if cid is None:
            cid = coursepack.read_manifest(zpath).get("id", "")
        if taken(cid):
            return False, f"the library already has {cid}; delete it first to replace it"
        cid, man = coursepack.unpack(zpath, lib(), cid)
    except (ValueError, OSError) as e:
        return False, f"not imported: {e}"
    except Exception as e:  # zipfile.BadZipFile and friends
        return False, f"not imported: {e.__class__.__name__}: {e}"
    save_meta(cid, added=stamp(), added_by=user, source=source,
              built_by=man.get("built_by"), osm=man.get("osm"))
    return True, cid


def import_repo(user, rid):
    if not any(r["id"] == rid for r in repo_list()):
        return False, "no such course in the repo"
    os.makedirs(work("exports"), exist_ok=True)
    tmp = work("exports", f".repo-{rid}.zip")
    try:
        coursepack.pack(coursedir.base(rid), rid, tmp)
        return import_zip(user, tmp, rid, "repo")
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


# --- carts: pairing, assigned courses, packages they download (DELIVERY.md) --

CART_RE = r"KW-[A-HJ-NP-Z2-9]{4}-[A-HJ-NP-Z2-9]{4}"
PAIR_S = 24 * 3600         # a pairing code lasts a day
PAIR_FAILS = 10            # wrong codes per address per hour before it's locked out
MAX_ASSIGNED = 50
_carts = {"carts": {}, "codes": {}}   # work/carts.json
_pair_fails = {}                       # address -> [times]


def save_carts():
    write_json(work("carts.json"), _carts)


def published(cid):
    """The package carts get for cid, or None: work/published/<id>.json + .zip."""
    p = read_json(work("published", f"{cid}.json"))
    return p if p and os.path.isfile(work("published", f"{cid}.zip")) else None


def publish(user, cid):
    """Pack the course as it is now for carts. Until then edits stay on the site."""
    if busy(cid):
        return False, "this course is being updated; try again when it's done"
    os.makedirs(work("published"), exist_ok=True)
    out = work("published", f"{cid}.zip")
    man = coursepack.pack(lib(cid), cid, out, built_by=meta(cid).get("built_by") or user,
                          builder="Kwiver Golf course admin")
    h = hashlib.sha256()
    with open(out, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    info = {"id": cid, "name": man["name"], "holes": man["holes"], "par": man["par"],
            "version": time.strftime("%Y-%m-%dT%H:%M:%S"), "sha256": h.hexdigest(),
            "size": os.path.getsize(out), "by": user}
    write_json(work("published", f"{cid}.json"), info)
    save_meta(cid, published=info["version"], published_by=user)
    return True, info


def _owner(v):
    return isinstance(v, str) and 0 < len(v.strip()) <= 60


def _assigned(v):
    if not (isinstance(v, list) and len(v) <= MAX_ASSIGNED and all(isinstance(c, str) for c in v)):
        return None
    have = set(lib_ids())
    return sorted(set(v)) if all(c in have for c in v) else None


def new_pair_code(user, owner, courses):
    """A one-time code for the owner to type on the cart's Settings page."""
    courses = _assigned(courses if courses is not None else [])
    if not _owner(owner):
        return False, "owner: a name, up to 60 characters"
    if courses is None:
        return False, "pick courses from the library"
    now = time.time()
    with _lock:
        for k in [k for k, v in _carts["codes"].items() if v["expires"] < now]:
            del _carts["codes"][k]
        code = f"{secrets.randbelow(10**6):06d}"
        while code in _carts["codes"]:
            code = f"{secrets.randbelow(10**6):06d}"
        _carts["codes"][code] = {"owner": owner.strip(), "courses": courses, "by": user,
                                 "made": stamp(), "expires": now + PAIR_S}
        save_carts()
    return True, {"code": code, "owner": owner.strip(), "courses": courses, "expires": now + PAIR_S}


def pair_cart(addr, body):
    """A cart sends {"cart", "secret", "code"}: the code ties it to its owner and
    courses. Later requests must carry the same secret."""
    cart, secret, code = body.get("cart"), body.get("secret"), body.get("code")
    if not (isinstance(cart, str) and re.fullmatch(CART_RE, cart) and isinstance(secret, str)
            and re.fullmatch(r"[0-9a-f]{64}", secret) and isinstance(code, str)):
        return False, "bad pairing request"
    now = time.time()
    with _lock:
        fails = [t for t in _pair_fails.get(addr, []) if t > now - 3600]
        _pair_fails[addr] = fails
        if len(fails) >= PAIR_FAILS:
            return False, "Too many wrong codes. Try again in an hour."
        c = _carts["codes"].get(code)
        if not c or c["expires"] < now:
            fails.append(now)
            time.sleep(0.5)
            return False, "Wrong or expired pairing code."
        h = hashlib.sha256(secret.encode()).hexdigest()
        old = _carts["carts"].get(cart)
        if old and not hmac.compare_digest(old["secret_hash"], h):
            return False, "This cart id is already paired to another cart. Ask Kwiver to unpair it."
        _carts["carts"][cart] = {**(old or {}), "secret_hash": h, "owner": c["owner"], "courses": c["courses"],
                                 "paired": stamp(), "paired_by": c["by"], "last_seen": stamp(), "last_addr": addr,
                                 "installed": (old or {}).get("installed", {})}
        if c.get("account"):
            _carts["carts"][cart]["account"] = c["account"]
        del _carts["codes"][code]
        save_carts()
        r = _requests.get(c.get("request"))
        if r and r["status"] == "code":
            r.update(status="paired", cart=cart, paired=stamp())
            save_requests()
    return True, {"owner": c["owner"]}


def cart_auth(header):
    """'Kwiver-Cart <id> <secret>' -> the cart id, or None."""
    parts = (header or "").split(" ")
    if len(parts) != 3 or parts[0] != "Kwiver-Cart":
        return None
    c = _carts["carts"].get(parts[1])
    h = hashlib.sha256(parts[2].encode()).hexdigest()
    return parts[1] if c and hmac.compare_digest(c["secret_hash"], h) else None


def cart_updates(cart, have, addr):
    """The published courses assigned to the cart; notes what the cart has."""
    got = {}
    for item in (have or "").split(",")[:MAX_ASSIGNED * 2]:
        k, _, v = item.partition(":")
        if re.fullmatch(ID_RE, k) and re.fullmatch(r"[0-9a-f]{0,64}", v):
            got[k] = v
    with _lock:
        c = _carts["carts"][cart]
        c.update(last_seen=stamp(), last_addr=addr, installed=got)
        save_carts()
        assigned = list(c["courses"])
    out = []
    for cid in assigned:
        p = published(cid)
        if p:
            out.append({k: p[k] for k in ("id", "name", "holes", "par", "version", "sha256", "size")})
    return {"cart": cart, "owner": c["owner"], "courses": out}


def assign_cart(user, cart, body):
    courses = _assigned(body.get("courses"))
    if courses is None:
        return False, "pick courses from the library"
    if "owner" in body and not _owner(body["owner"]):
        return False, "owner: a name, up to 60 characters"
    with _lock:
        c = _carts["carts"][cart]
        c["courses"] = courses
        if "owner" in body:
            c["owner"] = body["owner"].strip()
        c.update(changed=stamp(), changed_by=user)
        save_carts()
    return True, carts_view()


def unpair_cart(user, cart):
    with _lock:
        _carts["carts"].pop(cart, None)
        save_carts()
    return True, carts_view()


def carts_view():
    """For the Carts page: carts (never their secrets), open codes, published packages."""
    now = time.time()
    carts = [{"id": k, **{f: v.get(f) for f in ("owner", "account", "courses", "paired", "last_seen", "installed")}}
             for k, v in sorted(_carts["carts"].items())]
    codes = [{"code": k, **{f: v.get(f) for f in ("owner", "courses", "by", "made", "expires", "request")}}
             for k, v in _carts["codes"].items() if v["expires"] > now]
    pub = {cid: published(cid) for cid in lib_ids()}
    reqs = sorted(_requests.values(), key=lambda r: r["made"], reverse=True)
    waiting = [req_public(r, True) for r in reqs if req_status(r) in ("new", "code expired")]
    answered = [req_public(r, True) for r in reqs if req_status(r) not in ("new", "code expired")][:30]
    return {"carts": carts, "codes": codes, "published": {k: v for k, v in pub.items() if v},
            "requests": waiting + answered, "site_key": bool(_site.get("key_hash"))}


# --- Kwiver website: owners ask for courses (DELIVERY.md) -------------------
# The website has its own accounts; it sends an account id with each call and
# sees only that account's requests and carts. A request names a paired cart
# (courses get added to it) or none (a new cart: approving makes a pairing code
# the website shows the owner). Kwiver approves or declines on the Carts page.

ACCOUNT_RE = r"[A-Za-z0-9_.@+-]{1,64}"
REQ_RE = r"r[0-9a-f]{10}"
REQUEST_CODE_S = 7 * 24 * 3600   # an owner's code from a request lasts a week
MAX_OPEN = 10                     # waiting requests per account
MAX_REQUESTS = 5000
_requests = {}                    # work/requests.json: id -> request
_site = {}                        # work/site.json: {"key_hash", "made"}


def save_requests():
    write_json(work("requests.json"), _requests)


def new_site_key():
    """--new-site-key: printed once; the site keeps only its hash. The running site
    reads site.json at start: restart it afterwards."""
    key = secrets.token_urlsafe(32)
    write_json(work("site.json"), {"key_hash": hashlib.sha256(key.encode()).hexdigest(), "made": stamp()})
    print(f"Kwiver website key (shown only now; the old one stops working):\n\n    {key}\n\n"
          "The website sends it as:  Authorization: Kwiver-Site <key>\n"
          "Restart the admin site to use it (sudo systemctl restart kwiver-admin).")


def site_auth(header):
    parts = (header or "").split(" ")
    if len(parts) != 2 or parts[0] != "Kwiver-Site" or not _site.get("key_hash"):
        return False
    return hmac.compare_digest(_site["key_hash"], hashlib.sha256(parts[1].encode()).hexdigest())


def _text(v, most):
    return isinstance(v, str) and len(v.strip()) <= most and all(c.isprintable() for c in v)


def req_status(r):
    """What the owner is told: waiting, ready (courses on their cart's list),
    code (type it on the new cart), code expired, paired, declined, cancelled."""
    if r["status"] == "code" and r.get("code_expires", 0) < time.time():
        return "code expired"
    return r["status"]


def req_public(r, admin=False):
    out = {k: r.get(k) for k in ("id", "account", "owner", "cart", "courses", "wish", "note", "made",
                                 "answer", "done")}
    out["status"] = req_status(r)
    out["course_names"] = {c: (published(c) or {}).get("name") or c for c in r.get("courses") or []}
    if r["status"] == "code":
        out.update(code=r["code"], code_expires=r["code_expires"])
    if admin:
        out["done_by"] = r.get("done_by")
    return out


def site_courses():
    return [{k: p[k] for k in ("id", "name", "holes", "par", "version")}
            for p in (published(c) for c in lib_ids()) if p]


def site_carts(account):
    out = []
    for cid, c in sorted(_carts["carts"].items()):
        if c.get("account") != account:
            continue
        courses = []
        for course in c["courses"]:
            p = published(course)
            have = (c.get("installed") or {}).get(course)
            state = ("not ready" if not p else "on the cart" if have == p["sha256"]
                     else "update waiting" if have else "waiting to download")
            courses.append({"id": course, "name": (p or {}).get("name") or course, "state": state})
        out.append({"cart": cid, "owner": c["owner"], "last_seen": c.get("last_seen"), "courses": courses})
    return out


def site_new_request(body):
    account, owner, cart = body.get("account"), body.get("owner"), body.get("cart")
    courses, wish, note = body.get("courses") or [], body.get("wish") or "", body.get("note") or ""
    if not (isinstance(account, str) and re.fullmatch(ACCOUNT_RE, account)):
        return False, "account: 1-64 letters, digits, . _ @ + -"
    if not _owner(owner):
        return False, "owner: a name, up to 60 characters"
    if cart is not None and not (isinstance(cart, str) and _carts["carts"].get(cart, {}).get("account") == account):
        return False, "that cart isn't paired to this account"
    pub = {c["id"] for c in site_courses()}
    if not (isinstance(courses, list) and len(courses) <= MAX_ASSIGNED
            and all(isinstance(c, str) and c in pub for c in courses)):
        return False, "courses: ids from /api/site/courses"
    if not (_text(wish, 200) and _text(note, 500)):
        return False, "wish: up to 200 characters, note: up to 500"
    if not courses and not wish.strip():
        return False, "ask for a course: pick one (courses) or describe it (wish)"
    with _lock:
        if sum(1 for r in _requests.values() if r["account"] == account and r["status"] == "new") >= MAX_OPEN:
            return False, f"this account already has {MAX_OPEN} requests waiting"
        if len(_requests) >= MAX_REQUESTS:
            return False, "too many requests; ask Kwiver"
        rid = "r" + secrets.token_hex(5)
        _requests[rid] = {"id": rid, "account": account, "owner": owner.strip(), "cart": cart,
                          "courses": sorted(set(courses)), "wish": wish.strip(), "note": note.strip(),
                          "made": stamp(), "status": "new"}
        save_requests()
        return True, req_public(_requests[rid])


def site_cancel(rid, account):
    with _lock:
        r = _requests.get(rid)
        if not r or r["account"] != account:
            return False, "no such request"
        if r["status"] != "new":
            return False, "Kwiver has already answered it"
        r.update(status="cancelled", done=stamp())
        save_requests()
        return True, req_public(r)


def approve_request(user, rid, courses):
    """Courses go on the named cart's list (it downloads them at its next check),
    or into a week-long pairing code for a new cart. Again on an expired code
    makes a new one."""
    courses = _assigned(courses)
    if not courses:
        return False, "pick the courses to give (build and publish a wished-for one first)"
    missing = [c for c in courses if not published(c)]
    if missing:
        return False, "publish first: " + ", ".join(missing)
    now = time.time()
    with _lock:
        r = _requests.get(rid)
        if not r or req_status(r) not in ("new", "code expired"):
            return False, "this request is already answered"
        cart = _carts["carts"].get(r["cart"]) if r.get("cart") else None
        if r.get("cart") and not cart:
            return False, "the owner's cart was unpaired; decline and ask them to send a new request"
        if cart:
            if len(set(cart["courses"]) | set(courses)) > MAX_ASSIGNED:
                return False, f"a cart can have at most {MAX_ASSIGNED} courses"
            cart["courses"] = sorted(set(cart["courses"]) | set(courses))
            cart.update(changed=stamp(), changed_by=user)
            save_carts()
            r.update(status="ready", courses=courses, done=stamp(), done_by=user)
        else:
            _carts["codes"].pop(r.get("code"), None)
            code = f"{secrets.randbelow(10**6):06d}"
            while code in _carts["codes"]:
                code = f"{secrets.randbelow(10**6):06d}"
            _carts["codes"][code] = {"owner": r["owner"], "courses": courses, "by": user, "made": stamp(),
                                     "expires": now + REQUEST_CODE_S, "account": r["account"], "request": rid}
            save_carts()
            r.update(status="code", courses=courses, code=code, code_expires=now + REQUEST_CODE_S,
                     done=stamp(), done_by=user)
        save_requests()
        return True, carts_view()


def decline_request(user, rid, answer):
    if not (_text(answer or "", 300) and (answer or "").strip()):
        return False, "say why, up to 300 characters (the owner sees it)"
    with _lock:
        r = _requests.get(rid)
        if not r or r["status"] != "new":
            return False, "this request is already answered"
        r.update(status="declined", answer=answer.strip(), done=stamp(), done_by=user)
        save_requests()
        return True, carts_view()


# --- builds ---------------------------------------------------------------

def save_job(j):
    write_json(work("jobs", j["id"], "job.json"), j)


def new_job(user, kind, cid, name, **extra):
    jid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    j = {"id": jid, "kind": kind, "user": user, "course": cid, "name": name, "status": "queued", "step": "",
         "created": stamp(), "finished": None, "error": None, "manifest": None, **extra}
    os.makedirs(work("jobs", jid))
    return j


def queue_build(user, osm, cid):
    h = _hits.get(osm) if isinstance(osm, str) else None
    if not h:
        return False, "search for the course again, then build"
    if not isinstance(cid, str) or not re.fullmatch(ID_RE, cid) or cid in RESERVED:
        return False, "course id: up to 40 lowercase letters, digits, - or _"
    with _lock:
        if taken(cid):
            return False, f"the library already has a course called {cid}; pick another id"
        if sum(j["status"] in ("queued", "running") for j in _jobs.values() if j["user"] == user) >= 3:
            return False, "you already have 3 builds waiting; let one finish"
        name = h.get("name") or h["display_name"].split(",")[0]
        j = new_job(user, "build", cid, name, place=h["display_name"], osm=osm)
        folder = work("jobs", j["id"], "courses", cid)
        os.makedirs(folder)
        write_json(os.path.join(folder, "course.json"), new_course.config(h, name))
        _jobs[j["id"]] = j
        save_job(j)
    _queue.put(j["id"])
    return True, public(j)


def queue_update(user, cid, why):
    """Rebuild course.js and the cart routes in the library, offline (the OSM
    download, aerials and terrain are already there)."""
    with _lock:
        j = new_job(user, "update", cid, course_js(cid)["name"], why=why)
        _jobs[j["id"]] = j
        save_job(j)
    _queue.put(j["id"])
    return True, public(j)


def worker():
    """One job at a time: the fetchers lean on free public services."""
    while True:
        j = _jobs[_queue.get()]
        try:
            run_update(j) if j.get("kind") == "update" else run_build(j)
        except Exception as e:  # keep the worker alive whatever happens
            j.update(status="failed", error=f"{e.__class__.__name__}: {e}")
        j["finished"] = stamp()
        with _lock:
            save_job(j)


def run_steps(j, courses, steps):
    """Run tools/ scripts with GOLFMAP_COURSES_DIR=courses; False if one fails."""
    jdir = work("jobs", j["id"])
    j["status"] = "running"
    save_job(j)
    env = dict(os.environ, GOLFMAP_COURSES_DIR=courses, PYTHONUNBUFFERED="1", NO_COLOR="1")
    with open(os.path.join(jdir, "build.log"), "w", encoding="utf-8") as log:
        for script in steps:
            cmd = [sys.executable, os.path.join(TOOLS, script), "--course", j["course"]]
            if len(steps) > 1:
                log.write(f"\n=== {script}\n")
                j["step"] = script
            p = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 text=True, encoding="utf-8", errors="replace")
            for line in p.stdout:
                log.write(line)
                log.flush()
                if line.startswith("=== "):
                    j["step"] = line[4:].split()[0]
                elif "WARNING" in line:
                    j["warnings"] = j.get("warnings", 0) + 1
                elif line.startswith("COURSES: "):  # several courses in one OSM golf course
                    try:
                        j["courses"] = [str(x)[:40] for x in json.loads(line[9:])][:20]
                    except ValueError:
                        pass
            if p.wait() != 0:
                j.update(status="failed", error="stopped; see the log")
                if j.get("courses"):
                    j["error"] = (f"this golf course holds {len(j['courses'])} courses; "
                                  "build each one with the buttons below")
                return False
    return True


def queue_split(user, parent, name):
    """Build one of the courses a build found in a multi-course OSM golf course
    (e.g. Bethpage Black), reusing the parent build's OpenStreetMap download."""
    if name not in (parent.get("courses") or []):
        return False, "no such course in that build"
    pdir = work("jobs", parent["id"], "courses", parent["course"])
    cfg = read_json(os.path.join(pdir, "course.json"))
    raw = os.path.join(pdir, "data", "osm_map.json")
    if not cfg or not os.path.isfile(raw):
        return False, "that build's files are gone; search and build the course again"
    base = parent["course"].split("-")[0]
    cid = free_id(re.sub(r"[^a-z0-9]+", "-", f"{base}-{name}".lower()).strip("-")[:40])
    title = f"{cfg['name']} ({name})"
    try:  # a named golf course for it in OSM, e.g. "Bethpage Black"
        with open(raw, encoding="utf-8") as f:
            for e in json.load(f).get("elements", []):
                n = e.get("tags", {}).get("name", "")
                if e.get("tags", {}).get("leisure") == "golf_course" and re.search(rf"\b{re.escape(name)}\b", n, re.I):
                    title = n
                    break
    except (OSError, ValueError):
        pass
    with _lock:
        if sum(j["status"] in ("queued", "running") for j in _jobs.values() if j["user"] == user) >= 3:
            return False, "you already have 3 builds waiting; let one finish"
        j = new_job(user, "build", cid, title, place=parent.get("place"), osm=parent.get("osm"),
                    split_of=parent["id"], sub=name)
        folder = work("jobs", j["id"], "courses", cid)
        os.makedirs(os.path.join(folder, "data"))
        shutil.copyfile(raw, os.path.join(folder, "data", "osm_map.json"))
        write_json(os.path.join(folder, "course.json"),
                   {**cfg, "name": title, "hole_tags": {"golf:course:name": name}, "clip": True})
        _jobs[j["id"]] = j
        save_job(j)
    _queue.put(j["id"])
    return True, public(j)


def run_build(j):
    if not run_steps(j, work("jobs", j["id"], "courses"), ["build_all.py"]):
        return
    ok, msg = adopt(j)
    j.update(status="done", step="", error=None if ok else msg)


def run_update(j):
    if run_steps(j, lib(), ["build_course.py", "build_routes.py"]):
        j.update(status="done", step="")


def adopt(j):
    """Copy a finished build into the library."""
    src = work("jobs", j["id"], "courses", j["course"])
    if not os.path.isfile(os.path.join(src, "app", "course.js")):
        return False, "the build has no course files"
    with _lock:
        cid = j["course"]
        if os.path.exists(lib(cid)):
            return False, f"the library already has {cid}"
        os.makedirs(lib(), exist_ok=True)
        tmp = lib(f".{cid}.adopt")
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.copytree(src, tmp, ignore=shutil.ignore_patterns("routes"))
        os.replace(tmp, lib(cid))
        save_meta(cid, added=stamp(), added_by=j["user"], built_by=j["user"], source="build",
                  osm=j.get("osm"), place=j.get("place"), job=j["id"])
        j["library"] = cid
        save_job(j)
    return True, cid


def load_jobs():
    os.makedirs(work("jobs"), exist_ok=True)
    for jid in sorted(os.listdir(work("jobs"))):
        j = read_json(work("jobs", jid, "job.json"))
        if not j:
            continue
        if j["status"] in ("queued", "running"):
            j.update(status="failed", error="the builder was stopped during the job; run it again")
            save_job(j)
        _jobs[jid] = j


def public(j):
    out = {k: j.get(k) for k in ("id", "kind", "user", "course", "name", "place", "osm", "status", "step",
                                 "created", "finished", "error", "warnings", "why", "library", "courses")}
    if j.get("courses"):  # which of them are already built or building
        out["split"] = {x["sub"]: x["course"] for x in _jobs.values()
                        if x.get("split_of") == j["id"] and x["status"] != "failed"}
    out["kind"] = out["kind"] or "build"
    out["in_library"] = os.path.isfile(lib(j["course"], "app", "course.js"))
    return out


# --- HTTP -----------------------------------------------------------------

COURSE_FILE = re.compile(r"(aerial/[a-z0-9_]+\.(?:jpg|png)|review/keepout\.png|data/terrain_check\.png)")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _user(self):
        for part in self.headers.get("Cookie", "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "gmb_session":
                s = _sessions.get(v)
                if s and s[1] > time.time():
                    return s[0]
        return None

    def _send(self, code, body, ctype, extra=(), cache="no-store"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, data, extra=()):
        self._send(code, json.dumps(data).encode(), "application/json", extra)

    def _reply(self, ok, msg):
        self._json(200, {"ok": ok, "msg": msg})

    def _file(self, path, ctype, extra=(), cache="no-store"):
        """Streamed: course packages run to tens of MB, and several carts may fetch at once."""
        try:
            f = open(path, "rb")
        except OSError:
            return self.send_error(404)
        with f:
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(os.fstat(f.fileno()).st_size))
            self.send_header("Cache-Control", cache)
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in extra:
                self.send_header(k, v)
            self.end_headers()
            try:
                shutil.copyfileobj(f, self.wfile, 256 * 1024)
            except ConnectionError:
                pass  # the cart lost its connection; it checks the hash and tries again

    def _addr(self):
        """The client's address. Hosted, every request comes from this machine:
        through a Cloudflare Tunnel (cloudflared), Cloudflare puts the visitor's
        address in CF-Connecting-IP, overwriting anything the visitor sent;
        through Caddy (which strips that header), the last X-Forwarded-For entry
        is the one Caddy saw (earlier ones are whatever the client claimed)."""
        peer = self.client_address[0]
        if _cfg["hosted"] and peer in ("127.0.0.1", "::1"):
            cf = self.headers.get("CF-Connecting-IP", "").strip()
            if cf:
                return cf
            fwd = self.headers.get("X-Forwarded-For", "").split(",")[-1].strip()
            return fwd or peer
        return peer

    def _https(self):
        """Did the visitor use HTTPS? Hosted without --http (Caddy's own HTTPS),
        always. With --http (Caddy on the local network, plain http), only those
        who come in through the Cloudflare Tunnel: Cloudflare sets X-Forwarded-Proto
        https, and Caddy overwrites the header with what it saw."""
        if not _cfg["hosted"]:
            return False
        if not _cfg["http"]:
            return True
        return self.headers.get("X-Forwarded-Proto", "").strip().lower() == "https"

    def end_headers(self):
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        super().end_headers()

    def do_GET(self):
        url = urlparse(self.path)
        route = url.path
        if route in STATIC:
            name, ctype = STATIC[route]
            return self._file(os.path.join(WEB, name), ctype + "; charset=utf-8")
        m = re.fullmatch(r"/img/([a-z0-9-]+\.(?:svg|png))", route)
        if m:
            return self._file(os.path.join(IMAGES, m.group(1)), CTYPES[os.path.splitext(m.group(1))[1]],
                              cache="max-age=3600")
        if route == "/api/me":
            return self._json(200, {"user": self._user(), "register": _cfg["register"]})
        if route.startswith("/api/cart/"):
            return self._cart_get(route, url)
        if route.startswith("/api/site/"):
            return self._site_get(route, url)
        user = self._user()
        if not user:
            return self._json(401, {"ok": False, "msg": "sign in first"})
        if route == "/api/search":
            return self._reply(*search(parse_qs(url.query).get("q", [""])[0]))
        if route == "/api/jobs":
            return self._json(200, sorted((public(j) for j in _jobs.values()), key=lambda j: j["id"], reverse=True))
        if route == "/api/courses":
            return self._json(200, [safe_summary(c) for c in lib_ids()])
        if route == "/api/repo":
            return self._json(200, repo_list())
        if route == "/api/carts":
            return self._json(200, carts_view())
        m = re.fullmatch(r"/api/jobs/([0-9a-f-]+)/(log|check\.png)", route)
        if m:
            j = _jobs.get(m.group(1))
            if not j:
                return self.send_error(404)
            jdir = work("jobs", j["id"])
            if m.group(2) == "log":
                return self._file(os.path.join(jdir, "build.log"), "text/plain; charset=utf-8")
            png = os.path.join(jdir, "courses", j["course"], "data", "terrain_check.png")
            return self._file(png if os.path.exists(png) else lib(j["course"], "data", "terrain_check.png"),
                              "image/png")
        m = re.fullmatch(rf"/api/courses/({ID_RE})(/.*)?", route)
        if not m or m.group(1) not in lib_ids():
            return self.send_error(404)
        cid, rest = m.group(1), unquote(m.group(2) or "")
        if not rest:
            return self._json(200, detail(cid))
        if rest == "/course.zip":
            return self._file(pack(cid, user), "application/zip",
                              [("Content-Disposition", f'attachment; filename="{cid}.zip"')])
        f = re.fullmatch(r"/app/(.+)", rest)
        if f and COURSE_FILE.fullmatch(f.group(1)):
            rel = f.group(1).split("/")
            path = lib(cid, *rel) if rel[0] == "data" else lib(cid, "app", *rel)
            return self._file(path, CTYPES[os.path.splitext(path)[1]], cache="no-cache")
        f = re.fullmatch(r"/photos/(.+)", rest)
        if f and f.group(1) in photos(cid):
            return self._file(lib(cid, "admin", "photos", f.group(1)), CTYPES[os.path.splitext(f.group(1))[1]],
                              cache="max-age=3600")
        return self.send_error(404)

    def _cart_get(self, route, url):
        cart = cart_auth(self.headers.get("Authorization"))
        if not cart:
            time.sleep(0.5)
            return self._json(401, {"ok": False, "msg": "This cart isn't paired with Kwiver. Pair it first."})
        if route == "/api/cart/updates":
            q = parse_qs(url.query).get("have", [""])[0]
            return self._reply(True, cart_updates(cart, q, self._addr()))
        m = re.fullmatch(rf"/api/cart/courses/({ID_RE})\.zip", route)
        if m and m.group(1) in _carts["carts"][cart]["courses"] and published(m.group(1)):
            return self._file(work("published", f"{m.group(1)}.zip"), "application/zip")
        return self._json(404, {"ok": False, "msg": "That course isn't assigned to this cart."})

    def _site_get(self, route, url):
        if not site_auth(self.headers.get("Authorization")):
            time.sleep(0.5)
            return self._json(401, {"ok": False, "msg": "bad or missing site key"})
        if route == "/api/site/courses":
            return self._reply(True, site_courses())
        account = parse_qs(url.query).get("account", [""])[0]
        if not re.fullmatch(ACCOUNT_RE, account):
            return self._json(400, {"ok": False, "msg": "account= is needed"})
        if route == "/api/site/carts":
            return self._reply(True, site_carts(account))
        if route == "/api/site/requests":
            mine = [r for r in _requests.values() if r["account"] == account]
            return self._reply(True, [req_public(r) for r in sorted(mine, key=lambda r: r["made"], reverse=True)])
        m = re.fullmatch(rf"/api/site/requests/({REQ_RE})", route)
        r = _requests.get(m.group(1)) if m else None
        if r and r["account"] == account:
            return self._reply(True, req_public(r))
        return self._json(404, {"ok": False, "msg": "no such request"})

    def _body(self, limit):
        n = int(self.headers.get("Content-Length", "0"))
        if not 0 <= n <= limit:
            raise OverflowError
        return self.rfile.read(n)

    def do_POST(self):
        url = urlparse(self.path)
        route = url.path
        # custom header: another site can't send it without a CORS preflight,
        # which this server never approves
        if self.headers.get("X-Trolley-Client") != "1":
            return self.send_error(403)
        ctype = self.headers.get("Content-Type", "")
        raw = (route == "/api/import" and ctype == "application/zip") or \
            re.fullmatch(rf"/api/courses/{ID_RE}/photos", route)
        try:
            if raw:
                body = self._body(MAX_ZIP if route == "/api/import" else MAX_PHOTO)
            else:
                if not ctype.startswith("application/json"):
                    return self.send_error(403)
                body = json.loads(self._body(MAX_JSON) or b"{}")
                if not isinstance(body, dict):
                    raise ValueError
        except OverflowError:
            return self.send_error(413)
        except ValueError:
            return self.send_error(400)
        # Secure only for HTTPS visitors: a browser on plain http drops it, and
        # one that came through the tunnel never sends it back over plain http
        cookie = "gmb_session={}; Path=/; HttpOnly; SameSite=Strict; Max-Age={}" + ("; Secure" if self._https() else "")
        if route == "/api/cart/pair":
            return self._reply(*pair_cart(self._addr(), body))
        if route.startswith("/api/site/"):
            if not site_auth(self.headers.get("Authorization")):
                time.sleep(0.5)
                return self._json(401, {"ok": False, "msg": "bad or missing site key"})
            if route == "/api/site/requests":
                return self._reply(*site_new_request(body))
            m = re.fullmatch(rf"/api/site/requests/({REQ_RE})/cancel", route)
            if m:
                return self._reply(*site_cancel(m.group(1), body.get("account")))
            return self.send_error(404)
        if route == "/api/register":
            ok, msg = register(body.get("user"), body.get("password"))
            extra = [("Set-Cookie", cookie.format(new_session(msg), SESSION_S))] if ok else []
            return self._json(200, {"ok": ok, "msg": msg}, extra)
        if route == "/api/login":
            name, addr, now = body.get("user"), self._addr(), time.time()
            with _lock:
                fails = [t for t in _login_fails.get(addr, []) if t > now - 900]
                _login_fails[addr] = fails
            if len(fails) >= LOGIN_FAILS:
                return self._reply(False, "too many wrong passwords; try again in 15 minutes")
            if not check_password(name, body.get("password")):
                with _lock:
                    fails.append(now)
                return self._reply(False, "wrong user name or password")
            return self._json(200, {"ok": True, "msg": name},
                              [("Set-Cookie", cookie.format(new_session(name), SESSION_S))])
        if route == "/api/logout":
            for part in self.headers.get("Cookie", "").split(";"):
                k, _, v = part.strip().partition("=")
                if k == "gmb_session":
                    _sessions.pop(v, None)
            return self._json(200, {"ok": True, "msg": None}, [("Set-Cookie", cookie.format("", 0))])
        user = self._user()
        if not user:
            return self._json(401, {"ok": False, "msg": "sign in first"})
        if route == "/api/build":
            return self._reply(*queue_build(user, body.get("osm"), body.get("id")))
        if route == "/api/import":
            if raw:
                os.makedirs(work("exports"), exist_ok=True)
                tmp = work("exports", f".upload-{uuid.uuid4().hex[:8]}.zip")
                try:
                    with open(tmp, "wb") as f:
                        f.write(body)
                    return self._reply(*import_zip(user, tmp))
                finally:
                    os.remove(tmp)
            return self._reply(*import_repo(user, body.get("repo")))
        m = re.fullmatch(rf"/api/requests/({REQ_RE})/(approve|decline)", route)
        if m:
            if m.group(2) == "approve":
                return self._reply(*approve_request(user, m.group(1), body.get("courses")))
            return self._reply(*decline_request(user, m.group(1), body.get("answer")))
        if route == "/api/carts/code":
            return self._reply(*new_pair_code(user, body.get("owner"), body.get("courses")))
        m = re.fullmatch(rf"/api/carts/({CART_RE})/(assign|unpair)", route)
        if m:
            if m.group(1) not in _carts["carts"]:
                return self._reply(False, "no such cart")
            if m.group(2) == "assign":
                return self._reply(*assign_cart(user, m.group(1), body))
            return self._reply(*unpair_cart(user, m.group(1)))
        m = re.fullmatch(r"/api/jobs/([0-9a-f-]+)/split", route)
        if m:
            j = _jobs.get(m.group(1))
            if not j:
                return self._reply(False, "no such build")
            return self._reply(*queue_split(user, j, body.get("course")))
        m = re.fullmatch(r"/api/jobs/([0-9a-f-]+)/adopt", route)
        if m:
            j = _jobs.get(m.group(1))
            if not j or j.get("kind", "build") != "build" or j["status"] != "done":
                return self._reply(False, "no finished build to add")
            return self._reply(*adopt(j))
        m = re.fullmatch(rf"/api/courses/({ID_RE})/([a-z-]+(?:/delete)?)", route)
        if not m or m.group(1) not in lib_ids():
            return self.send_error(404)
        cid, act = m.groups()
        if act == "scorecard":
            return self._reply(*save_scorecard(user, cid, body))
        if act == "stops":
            return self._reply(*save_stops(user, cid, body.get("stops")))
        if act == "routes":
            return self._reply(*save_routes(user, cid, body.get("routes")))
        if act == "nogo":
            return self._reply(*save_map_edits(user, cid, body.get("zones"), body.get("paths")))
        if act == "info":
            return self._reply(*save_info(user, cid, body.get("name"), body.get("notes", "")))
        if act == "photos":
            return self._reply(*add_photo(user, cid, parse_qs(url.query).get("name", [""])[0], body))
        if act == "read-card":
            return self._reply(*read_card(user, cid, body.get("photos")))
        if act == "photos/delete":
            return self._reply(*delete_photo(cid, body.get("name")))
        if act == "publish":
            return self._reply(*publish(user, cid))
        if act == "to-repo" and _cfg["hosted"]:
            return self._reply(False, "the hosted site has no repo: download the course file instead")
        if act == "to-repo":
            return self._reply(*to_repo(user, cid, body.get("force") is True))
        if act == "delete":
            return self._reply(*delete_course(user, cid, body.get("confirm")))
        return self.send_error(404)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bind", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8090)
    ap.add_argument("--work", default=os.path.join(HERE, "work"), help="where accounts and courses are kept")
    ap.add_argument("--no-register", action="store_true", help="only existing users can sign in")
    ap.add_argument("--hosted", action="store_true",
                    help="on the internet behind Caddy (HTTPS): no registration (use --add-user), secure cookies,"
                         " client addresses from X-Forwarded-For, no copying into a repo")
    ap.add_argument("--http", action="store_true",
                    help="with --hosted, behind Caddy on a local network without HTTPS (and a Cloudflare Tunnel"
                         " for outside visitors): secure cookies only for those who come over HTTPS")
    ap.add_argument("--add-user", metavar="NAME", help="make an account (or set a new password) and exit")
    ap.add_argument("--remove-user", metavar="NAME", help="delete an account and exit")
    ap.add_argument("--new-site-key", action="store_true", help="make the Kwiver website's API key and exit")
    args = ap.parse_args()
    _cfg.update(work=os.path.abspath(args.work), register=not (args.no_register or args.hosted), hosted=args.hosted,
                http=args.http)
    os.makedirs(lib(), exist_ok=True)
    _users.update(read_json(work("users.json"), {}) or {})
    if args.add_user:
        return add_user(args.add_user)
    if args.remove_user:
        return remove_user(args.remove_user)
    if args.new_site_key:
        return new_site_key()
    _carts.update(read_json(work("carts.json"), {}) or {})
    _requests.update(read_json(work("requests.json"), {}) or {})
    _site.update(read_json(work("site.json"), {}) or {})
    if not _users:
        print(f"no accounts in {work('users.json')}: "
              + ("register on the page" if _cfg["register"] else "make one with --add-user NAME"))
    load_jobs()
    threading.Thread(target=worker, daemon=True).start()
    srv = ThreadingHTTPServer((args.bind, args.port), Handler)
    print(f"Kwiver Golf course admin on http://{args.bind}:{args.port}  (work folder {_cfg['work']})")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
