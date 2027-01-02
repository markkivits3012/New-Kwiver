"""Course updates over the internet: the cart's id, pairing with the Kwiver
course admin site (builder/), and "Check for updates" (DELIVERY.md).

    <log-dir>/cart.json        {"id": "KW-7QF3-MX2A", "secret", "made", "paired": {...}}
    <log-dir>/downloads.json   {course id: {"sha256", "version", "name", "at"}}
    <log-dir>/courses/<id>/    downloaded courses (coursedir.use_downloads)

The id is made on the first start and kept; the secret only ever goes to the
admin site, in the Authorization header. A course is downloaded beside the
old one, checked (size, SHA-256, coursepack's checks) and swapped in whole,
so a failed download or a power cut leaves the old course.
"""
import hashlib
import json
import os
import re
import secrets
import shutil
import threading
import time
import urllib.error
import urllib.request

import coursepack

CART_FILE = "cart.json"
DOWNLOADS = "downloads.json"
ALPHA = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I: read off a screen, typed on a site
CART_RE = re.compile(r"KW-[A-HJ-NP-Z2-9]{4}-[A-HJ-NP-Z2-9]{4}")
ID = re.compile(r"[a-z0-9_-]{1,40}")
SHA = re.compile(r"[0-9a-f]{64}")
TIMEOUT = 20
# Checking by itself (start_auto): first a minute after start, then every 15 min; every
# 5 min after the site couldn't be reached (no Wi-Fi yet, say), so it catches the
# clubhouse Wi-Fi soon after joining. Quiet unless something was installed.
AUTO_FIRST_S = 60
AUTO_EVERY_S = 15 * 60
AUTO_RETRY_S = 5 * 60
MAX_LISTING = 200_000
CHUNK = 64 * 1024


class UpdateError(Exception):
    pass


def _write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            v = json.load(f)
        return v if isinstance(v, dict) else None
    except (OSError, ValueError):
        return None


def identity(state):
    """The cart's id and secret, made the first time."""
    path = os.path.join(state, CART_FILE)
    c = _read_json(path)
    if c and CART_RE.fullmatch(str(c.get("id"))) and SHA.fullmatch(str(c.get("secret"))):
        return c
    pick = lambda: "".join(secrets.choice(ALPHA) for _ in range(4))
    c = {"id": f"KW-{pick()}-{pick()}", "secret": secrets.token_hex(32),
         "made": time.strftime("%Y-%m-%dT%H:%M:%S")}
    _write_json(path, c)
    return c


def recover(folder):
    """Tidy up after a power cut: drop half downloads and unpacks, and finish a
    swap cut between its two renames (coursepack.unpack: <id> -> .<id>.old,
    .<id>.import -> <id>) by putting the old course back."""
    if not os.path.isdir(folder):
        return []
    fixed = []
    for name in os.listdir(folder):
        p = os.path.join(folder, name)
        if name.startswith(".dl-") or name.endswith(".tmp"):
            os.remove(p) if os.path.isfile(p) else shutil.rmtree(p, ignore_errors=True)
        elif name.startswith(".") and name.endswith(".import"):
            shutil.rmtree(p, ignore_errors=True)
        elif name.startswith(".") and name.endswith(".old"):
            cid = name[1:-4]
            if ID.fullmatch(cid) and not os.path.isfile(os.path.join(folder, cid, "app", "course.js")):
                shutil.rmtree(os.path.join(folder, cid), ignore_errors=True)
                os.replace(p, os.path.join(folder, cid))
                fixed.append(cid)
            else:
                shutil.rmtree(p, ignore_errors=True)
    return fixed


class Updater:
    def __init__(self, state, url, on_installed=None):
        self.state = os.path.abspath(state)
        self.dir = os.path.join(self.state, "courses")
        os.makedirs(self.dir, exist_ok=True)
        self.url = url.rstrip("/") if url else None
        self.cart = identity(self.state)
        self.on_installed = on_installed or (lambda ids: None)
        self._lock = threading.Lock()
        self._busy = False
        self.st = {"state": "idle", "msg": "", "course": None, "got": 0, "size": 0, "installed": [], "t": None}
        self.auto = {"at": None, "reached": None}  # the last check it made by itself
        restored = recover(self.dir)
        if restored:
            print(f"updates: put back {', '.join(restored)} after an interrupted install")

    # ---- what the screen shows ----------------------------------------------------
    def status(self):
        with self._lock:
            st = dict(self.st)
        paired = self.cart.get("paired") or {}
        return {"cart": self.cart["id"], "server": bool(self.url),
                "paired": bool(paired), "owner": paired.get("owner"), "auto": dict(self.auto), **st}

    def _set(self, **kw):
        with self._lock:
            self.st.update(kw, t=time.time())

    def downloads(self):
        return _read_json(os.path.join(self.state, DOWNLOADS)) or {}

    # ---- talking to the admin site ------------------------------------------------
    def _open(self, path, body=None):
        if not self.url:
            raise UpdateError("No update server set up on this cart.")
        req = urllib.request.Request(self.url + path, data=None if body is None else json.dumps(body).encode(),
                                     method="GET" if body is None else "POST")
        req.add_header("Authorization", f"Kwiver-Cart {self.cart['id']} {self.cart['secret']}")
        req.add_header("X-Trolley-Client", "1")
        req.add_header("User-Agent", "Kwiver-Cart/1.0")  # Cloudflare refuses Python's default (error 1010)
        if body is not None:
            req.add_header("Content-Type", "application/json")
        try:
            return urllib.request.urlopen(req, timeout=TIMEOUT)
        except urllib.error.HTTPError as e:
            msg = None
            try:
                msg = json.loads(e.read(4096)).get("msg")
            except (ValueError, AttributeError, OSError):
                pass
            if e.code == 401:
                raise UpdateError(msg or "The Kwiver site doesn't know this cart. Pair it first.")
            raise UpdateError(msg or f"The Kwiver site answered {e.code}.")
        except (urllib.error.URLError, OSError):
            raise UpdateError("Can't reach the Kwiver site. Check the Wi-Fi.")

    def _call(self, path, body=None):
        with self._open(path, body) as r:
            try:
                reply = json.loads(r.read(MAX_LISTING))
            except ValueError:
                raise UpdateError("The Kwiver site sent something unexpected.")
        if not isinstance(reply, dict) or not reply.get("ok"):
            raise UpdateError(str((reply or {}).get("msg") or "The Kwiver site refused."))
        return reply.get("msg")

    # ---- pairing --------------------------------------------------------------------
    def pair(self, code):
        if not (isinstance(code, str) and re.fullmatch(r"\d{6}", code)):
            return False, "The pairing code is 6 digits."
        try:
            msg = self._call("/api/cart/pair", {"cart": self.cart["id"], "secret": self.cart["secret"], "code": code})
        except UpdateError as e:
            return False, str(e)
        owner = msg.get("owner") if isinstance(msg, dict) else None
        self.cart["paired"] = {"owner": str(owner or "")[:60], "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        _write_json(os.path.join(self.state, CART_FILE), self.cart)
        return True, self.status()

    # ---- check, download, install -------------------------------------------------
    def check(self, auto=False):
        """Check, download and install what's new. auto: a check the cart makes by itself,
        which leaves what Settings shows alone unless it installed something."""
        with self._lock:
            if self._busy:
                return False, "Already checking."
            self._busy = True
            before = dict(self.st)
        if not auto:
            self._set(state="checking", msg="Asking the Kwiver site…", course=None, got=0, size=0, installed=[])
        threading.Thread(target=self._run, args=(auto, before), daemon=True).start()
        return True, self.status()

    def start_auto(self):
        """Check by itself from now on (the screen offers a restart if the course on it
        changed; nothing on screen is swapped without the player)."""
        if self.url:
            threading.Thread(target=self._auto_loop, daemon=True).start()

    def _auto_loop(self):
        time.sleep(AUTO_FIRST_S)
        while True:
            wait = AUTO_EVERY_S
            if self.cart.get("paired") and self.check(auto=True)[0]:
                while self._busy:
                    time.sleep(1)
                if self.auto["reached"] is False:
                    wait = AUTO_RETRY_S
            time.sleep(wait)

    def _run(self, auto=False, before=None):
        done = []
        try:
            have = self.downloads()
            listing = self._call("/api/cart/updates?have=" + self._have())
            courses = listing.get("courses") if isinstance(listing, dict) else None
            if not isinstance(courses, list):
                raise UpdateError("The Kwiver site sent something unexpected.")
            todo = [c for c in courses if isinstance(c, dict) and ID.fullmatch(str(c.get("id")))
                    and SHA.fullmatch(str(c.get("sha256"))) and isinstance(c.get("size"), int)
                    and have.get(c["id"], {}).get("sha256") != c["sha256"]]
            for c in todo:
                self._install(c)
                done.append(c["id"])
            if done:  # tell the site what the cart has now (it shows "up to date" from this)
                self._call("/api/cart/updates?have=" + self._have())
            if not courses:
                msg = "No courses are assigned to this cart yet."
            elif not done:
                msg = "Everything is up to date."
            else:
                msg = f"Installed {len(done)} course{'s' * (len(done) != 1)}."
                if auto:
                    msg += time.strftime(" (checked by itself at %H:%M)")
            self.auto = {"at": time.time(), "reached": True} if auto else self.auto
            if auto and not done:
                self._set(**before)  # nothing new: leave Settings as it was
            else:
                self._set(state="done", msg=msg, course=None, installed=done)
        except UpdateError as e:
            self._failed(auto, before, done, str(e), reached=not str(e).startswith("Can't reach"))
        except Exception as e:  # keep the old courses; say what broke
            self._failed(auto, before, done, f"Update failed: {e.__class__.__name__}: {e}", reached=True)
        finally:
            with self._lock:
                self._busy = False
            if done:
                self.on_installed(done)

    def _failed(self, auto, before, done, msg, reached):
        if auto:
            self.auto = {"at": time.time(), "reached": reached}
            if not done and not reached:
                self._set(**before)  # no Wi-Fi yet: not worth a message
                return
        self._set(state="error", msg=msg, installed=done)

    def _have(self):
        return ",".join(f"{k}:{v.get('sha256', '')}" for k, v in sorted(self.downloads().items()))

    def _install(self, c):
        cid, size, name = c["id"], c["size"], str(c.get("name") or c["id"])[:60]
        if not 0 < size <= coursepack.MAX_BYTES:
            raise UpdateError(f"{name}: package too big.")
        if shutil.disk_usage(self.dir).free < 3 * size:  # the zip, the unpacked copy, the old one
            raise UpdateError(f"Not enough free space for {name}.")
        self._set(state="downloading", msg=f"Downloading {name}…", course=name, got=0, size=size)
        part = os.path.join(self.dir, f".dl-{cid}.zip.part")
        h, got = hashlib.sha256(), 0
        try:
            with self._open(f"/api/cart/courses/{cid}.zip") as r, open(part, "wb") as f:
                while True:
                    chunk = r.read(CHUNK)
                    if not chunk:
                        break
                    got += len(chunk)
                    if got > size:
                        raise UpdateError(f"{name}: download bigger than expected.")
                    h.update(chunk)
                    f.write(chunk)
                    self._set(got=got)
                f.flush()
                os.fsync(f.fileno())
            if got != size or h.hexdigest() != c["sha256"]:
                raise UpdateError(f"{name}: download damaged or changed on the site; try again.")
            self._set(state="installing", msg=f"Installing {name}…")
            try:
                man = coursepack.read_manifest(part)
                if man.get("id") != cid:
                    raise UpdateError(f"{name}: package is for another course.")
                coursepack.unpack(part, self.dir, cid, force=True, durable=True)
            except ValueError as e:
                raise UpdateError(f"{name}: {e}")
            have = self.downloads()
            have[cid] = {"sha256": c["sha256"], "version": str(c.get("version") or "")[:40], "name": name,
                         "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
            _write_json(os.path.join(self.state, DOWNLOADS), have)
        finally:
            if os.path.exists(part):
                os.remove(part)
