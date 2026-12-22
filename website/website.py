#!/usr/bin/env python3
"""The Kwiver Golf website: public pages, and an owner area where cart owners
see their carts and ask for courses. Runs next to the course admin site and
talks to it with a site key (DELIVERY.md section 6). Standard library only.

    python website/website.py --admin http://127.0.0.1:8090      # then http://127.0.0.1:8100
    python3 website.py --work DIR --add-staff EMAIL "NAME"       # first account; asks for a password

Environment: KWIVER_SITE_KEY   from  builder.py --new-site-key
             KWIVER_CONTACT    email address shown on the public page (optional)
On the server deploy/setup-website.sh sets all this up (HOSTING.md).

Accounts are by invitation: staff make a link for an owner on the Owners page
and send it themselves (the site sends no email); the owner picks a password.
A forgotten password is another such link. Links work once.

Keeps in --work (default website/work, gitignored): owners.json, links.json,
sessions.json. Links and sessions are stored as hashes only.

API (JSON; POSTs need X-Trolley-Client: 1; replies {"ok", "msg"}):
    GET  /api/info                    published courses, contact (public)
    GET  /api/me                      the signed-in owner, or null
    POST /api/login                   {"email", "password"}
    POST /api/logout
    POST /api/link                    {"token"}   who an invite or reset link is for
    POST /api/join                    {"token", "password"}   use it; signs in
    POST /api/password                {"old", "new"}   signs out the other devices
    GET  /api/home                    the owner's carts, requests, courses to ask for
    POST /api/requests                {"cart"?, "courses"?, "wish"?, "note"?}
    POST /api/requests/<req>/cancel
  Staff only:
    GET  /api/owners                  owners and open links
    POST /api/owners/invite           {"name", "email"}   -> {"token"}, shown once
    POST /api/owners/<id>/reset       -> {"token"}
    POST /api/owners/<id>/off         {"off": bool}   stop or allow signing in
    POST /api/links/<id>/cancel
"""
import argparse
import getpass
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(HERE, "web")
CTYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml",
          ".js": "text/javascript; charset=utf-8", ".jpg": "image/jpeg", ".png": "image/png"}
PAGES = {"/": "index.html", "/owner": "owner.html"}
STATIC_RE = r"/([a-z0-9_-]+\.(?:css|js|svg)|img/[a-z0-9_-]+\.(?:jpg|png|svg))"
ITERS = 600_000
SESSION_S = 30 * 86400
INVITE_S = 14 * 86400
RESET_S = 2 * 86400
LOGIN_FAILS = 10           # wrong passwords per address per 15 minutes
MAX_BODY = 20_000
EMAIL_RE = r"[^@\s\"'<>,;]{1,64}@[A-Za-z0-9.-]{1,180}\.[A-Za-z]{2,24}"
COOKIE = "kwiver_owner"

_cfg = {"work": None, "admin": "", "key": "", "contact": ""}
_lock = threading.RLock()
_owners = {}      # id -> {"email", "name", "staff", "off", "salt", "hash", "iters", "created", "last"}
_links = {}       # sha256(token) -> {"id", "kind": invite|reset, "name", "email", "owner", "made", "expires"}
_sessions = {}    # sha256(token) -> {"owner", "expires"}
_fails = {}       # address -> [times]
_info = {"t": 0.0, "courses": []}


class AdminDown(Exception):
    pass


def work(name):
    return os.path.join(_cfg["work"], name)


def write_json(name, data):
    """write-tmp, fsync, replace, like server/store.py"""
    tmp = work(name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, work(name))


def read_json(name):
    """{} if there is none yet. A damaged file stops the site: starting empty would overwrite it."""
    try:
        with open(work(name), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def stamp():
    return time.strftime("%Y-%m-%d %H:%M")


def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


# --- accounts -------------------------------------------------------------

def _hash(pw, salt, iters):
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), iters).hex()


def set_password(o, pw):
    salt = secrets.token_hex(16)
    o.update(salt=salt, hash=_hash(pw, salt, ITERS), iters=ITERS)


def good_password(pw):
    return isinstance(pw, str) and 10 <= len(pw) <= 200


def check_password(o, pw):
    """Takes as long for an unknown owner, so timing doesn't say who has an account."""
    if not isinstance(pw, str) or len(pw) > 200:
        return False
    got = _hash(pw, o["salt"] if o else "00" * 16, o["iters"] if o else ITERS)
    return bool(o) and hmac.compare_digest(o["hash"], got)


def by_email(email):
    email = email.strip().lower() if isinstance(email, str) else ""
    return next((k for k, o in _owners.items() if o["email"] == email), None)


def new_session(oid):
    token = secrets.token_urlsafe(32)
    with _lock:
        now = time.time()
        for k in [k for k, s in _sessions.items() if s["expires"] < now]:
            del _sessions[k]
        _sessions[sha(token)] = {"owner": oid, "expires": now + SESSION_S}
        write_json("sessions.json", _sessions)
        _owners[oid]["last"] = stamp()
        write_json("owners.json", _owners)
    return token


def drop_sessions(oid, keep=None):
    for k in [k for k, s in _sessions.items() if s["owner"] == oid and k != keep]:
        del _sessions[k]
    write_json("sessions.json", _sessions)


def person(name, email):
    """(name, email) cleaned, or an error message."""
    if not (isinstance(name, str) and 0 < len(name.strip()) <= 60 and name.isprintable()):
        return None, "Name: up to 60 characters."
    if not (isinstance(email, str) and re.fullmatch(EMAIL_RE, email.strip())):
        return None, "That doesn't look like an email address."
    return (name.strip(), email.strip().lower()), None


def new_link(kind, name, email, owner=None):
    token = secrets.token_urlsafe(32)
    for k in [k for k, x in _links.items() if x["expires"] < time.time() or x["email"] == email]:
        del _links[k]  # expired, or replaced by this one
    _links[sha(token)] = {"id": secrets.token_hex(5), "kind": kind, "name": name, "email": email, "owner": owner,
                          "made": stamp(), "expires": time.time() + (INVITE_S if kind == "invite" else RESET_S)}
    write_json("links.json", _links)
    return {"token": token, "name": name, "email": email, "kind": kind}


def find_link(token):
    x = _links.get(sha(token)) if isinstance(token, str) else None
    return x if x and x["expires"] > time.time() else None


def invite(body):
    p, err = person(body.get("name"), body.get("email"))
    if err:
        return False, err
    with _lock:
        if by_email(p[1]):
            return False, "There's already an account with that email address."
        return True, new_link("invite", *p)


def join(token, pw):
    if not good_password(pw):
        return False, "Password: at least 10 characters."
    with _lock:
        x = find_link(token)
        if not x or (x["owner"] and x["owner"] not in _owners):
            return False, "This link has expired or was already used. Ask Kwiver for a new one."
        oid = x["owner"]
        if not oid:
            if by_email(x["email"]):
                return False, "There's already an account with that email address."
            oid = "o" + secrets.token_hex(6)
            _owners[oid] = {"email": x["email"], "name": x["name"], "staff": False, "off": False, "created": stamp()}
        set_password(_owners[oid], pw)
        write_json("owners.json", _owners)
        del _links[sha(token)]
        write_json("links.json", _links)
        drop_sessions(oid)
    return True, oid


def add_staff(email, name):
    p, err = person(name, email)
    if err:
        sys.exit(err)
    pw = getpass.getpass(f"Password for {p[1]} (at least 10 characters): ")
    if pw != getpass.getpass("Again: "):
        sys.exit("the passwords don't match")
    if not good_password(pw):
        sys.exit("password: at least 10 characters")
    oid = by_email(p[1]) or "o" + secrets.token_hex(6)
    o = _owners.setdefault(oid, {"created": stamp()})
    o.update(email=p[1], name=p[0], staff=True, off=False)
    set_password(o, pw)
    write_json("owners.json", _owners)
    print(f"{p[1]} can sign in as staff. Restart the site to use it (sudo systemctl restart kwiver-website).")


# --- the course admin site ------------------------------------------------

def admin(path, body=None):
    """(ok, msg) from the admin site; AdminDown if it can't be asked."""
    req = urllib.request.Request(_cfg["admin"] + path, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization": f"Kwiver-Site {_cfg['key']}", "X-Trolley-Client": "1",
                                          "Content-Type": "application/json", "User-Agent": "Kwiver-Website/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            d = json.loads(r.read())
            return d["ok"], d["msg"]
    except urllib.error.HTTPError as e:
        print(f"admin site answered {e.code} to {path.partition('?')[0]}"
              + (" (is KWIVER_SITE_KEY right?)" if e.code == 401 else ""), file=sys.stderr, flush=True)
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"admin site: {e.__class__.__name__}: {e}", file=sys.stderr, flush=True)
    raise AdminDown


def public_courses():
    """For the home page: kept 5 minutes, so visitors don't each ask the admin site."""
    with _lock:
        if time.time() - _info["t"] > 300:
            _info["t"] = time.time()
            try:
                ok, msg = admin("/api/site/courses")
                if ok:
                    _info["courses"] = sorted(({"name": c["name"], "holes": c["holes"]} for c in msg),
                                              key=lambda c: c["name"])
            except AdminDown:
                pass  # the last list will do
        return _info["courses"]


def home(oid):
    acc = "?account=" + quote(oid)
    out = {}
    for k, path in (("carts", "/api/site/carts" + acc), ("requests", "/api/site/requests" + acc),
                    ("courses", "/api/site/courses")):
        ok, msg = admin(path)
        if not ok:
            raise AdminDown
        out[k] = msg
    return out


def ask(oid, body):
    """The account and owner name are ours, never the browser's."""
    req = {k: body[k] for k in ("cart", "courses", "wish", "note") if body.get(k)}
    return admin("/api/site/requests", {**req, "account": oid, "owner": _owners[oid]["name"]})


# --- HTTP -----------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = "Kwiver"
    sys_version = ""
    timeout = 60

    def log_message(self, fmt, *args):
        pass

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
        super().end_headers()

    def _send(self, code, body, ctype, cache="no-store", cookie=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        if cookie is not None:
            secure = "; Secure" if self.headers.get("X-Forwarded-Proto", "").strip().lower() == "https" else ""
            self.send_header("Set-Cookie", f"{COOKIE}={cookie}; Path=/; HttpOnly; SameSite=Lax; "
                                           f"Max-Age={SESSION_S if cookie else 0}{secure}")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, data, code=200, cookie=None):
        self._send(code, json.dumps(data).encode(), "application/json", cookie=cookie)

    def _reply(self, ok, msg, cookie=None):
        self._json({"ok": ok, "msg": msg}, cookie=cookie)

    def _addr(self):
        """The visitor. Only the tunnel on this machine reaches us, and Cloudflare
        overwrites CF-Connecting-IP, so a visitor can't fake it."""
        peer = self.client_address[0]
        return (self.headers.get("CF-Connecting-IP", "").strip() or peer) if peer in ("127.0.0.1", "::1") else peer

    def _session(self):
        """(owner id, session key), or (None, None)."""
        for part in self.headers.get("Cookie", "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == COOKIE and v:
                s = _sessions.get(sha(v))
                o = _owners.get(s["owner"]) if s and s["expires"] > time.time() else None
                if o and not o["off"]:
                    return s["owner"], sha(v)
        return None, None

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        route = urlparse(self.path).path
        m = re.fullmatch(STATIC_RE, route)
        name = PAGES.get(route) or (m and m.group(1))
        if name:
            try:
                with open(os.path.join(WEB, *name.split("/")), "rb") as f:
                    return self._send(200, f.read(), CTYPES[os.path.splitext(name)[1]], "max-age=300")
            except OSError:
                return self.send_error(404)
        if route == "/api/info":
            return self._json({"courses": public_courses(), "contact": _cfg["contact"]})
        oid, _ = self._session()
        if route == "/api/me":
            o = _owners.get(oid)
            return self._json({"user": o and {k: o[k] for k in ("name", "email", "staff")}})
        if route not in ("/api/home", "/api/owners"):
            return self.send_error(404)
        if not oid:
            return self._json({"ok": False, "msg": "Sign in first."}, 401)
        if route == "/api/home":
            try:
                return self._reply(True, home(oid))
            except AdminDown:
                return self._reply(False, "Your carts can't be shown right now. Try again in a few minutes.")
        if not _owners[oid]["staff"]:
            return self._json({"ok": False, "msg": "Staff only."}, 403)
        return self._reply(True, self._owners_view())

    @staticmethod
    def _owners_view():
        with _lock:
            return {"owners": sorted(({"id": k, **{f: o.get(f) for f in ("name", "email", "staff", "off", "created",
                                                                        "last")}} for k, o in _owners.items()),
                                     key=lambda o: o["name"].lower()),
                    "links": [{f: x[f] for f in ("id", "kind", "name", "email", "made", "expires")}
                              for x in _links.values() if x["expires"] > time.time()]}

    def do_POST(self):
        route = urlparse(self.path).path
        # custom header: another site can't send it without a CORS preflight, which we never approve
        if self.headers.get("X-Trolley-Client") != "1" or \
                not self.headers.get("Content-Type", "").startswith("application/json"):
            return self.send_error(403)
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if not 0 <= n <= MAX_BODY:
                return self.send_error(413)
            body = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self.send_error(400)
        try:
            self._post(route, body)
        except AdminDown:
            self._reply(False, "That didn't go through. Try again in a few minutes.")

    def _post(self, route, body):
        if route == "/api/login":
            return self._login(body)
        if route == "/api/link":
            x = find_link(body.get("token"))
            return self._reply(bool(x), {k: x[k] for k in ("kind", "name", "email")} if x
                               else "This link has expired or was already used. Ask Kwiver for a new one.")
        if route == "/api/join":
            ok, msg = join(body.get("token"), body.get("password"))
            return self._reply(ok, None if ok else msg, new_session(msg) if ok else None)
        oid, key = self._session()
        if not oid:
            return self._json({"ok": False, "msg": "Sign in first."}, 401)
        if route == "/api/logout":
            with _lock:
                _sessions.pop(key, None)
                write_json("sessions.json", _sessions)
            return self._reply(True, None, "")
        if route == "/api/password":
            if self._locked():
                return self._reply(False, "Too many wrong passwords. Try again in 15 minutes.")
            if not check_password(_owners[oid], body.get("old")):
                self._failed()
                return self._reply(False, "Your current password isn't right.")
            if not good_password(body.get("new")):
                return self._reply(False, "New password: at least 10 characters.")
            with _lock:
                set_password(_owners[oid], body["new"])
                write_json("owners.json", _owners)
                drop_sessions(oid, keep=key)
            return self._reply(True, None)
        if route == "/api/requests":
            return self._reply(*ask(oid, body))
        m = re.fullmatch(r"/api/requests/(r[0-9a-f]{10})/cancel", route)
        if m:
            return self._reply(*admin(f"/api/site/requests/{m.group(1)}/cancel", {"account": oid}))
        if not _owners[oid]["staff"]:
            return self.send_error(404)
        self._staff_post(route, body, oid)

    def _staff_post(self, route, body, me):
        if route == "/api/owners/invite":
            return self._reply(*invite(body))
        m = re.fullmatch(r"/api/links/([0-9a-f]{10})/cancel", route)
        if m:
            with _lock:
                for k in [k for k, x in _links.items() if x["id"] == m.group(1)]:
                    del _links[k]
                write_json("links.json", _links)
            return self._reply(True, None)
        m = re.fullmatch(r"/api/owners/(o[0-9a-f]{12})/(reset|off)", route)
        o = _owners.get(m.group(1)) if m else None
        if not o:
            return self.send_error(404)
        with _lock:
            if m.group(2) == "reset":
                return self._reply(True, new_link("reset", o["name"], o["email"], m.group(1)))
            if m.group(1) == me:
                return self._reply(False, "You can't turn off your own account.")
            o["off"] = body.get("off") is True
            write_json("owners.json", _owners)
            if o["off"]:
                drop_sessions(m.group(1))
        return self._reply(True, None)

    def _locked(self):
        with _lock:
            now = time.time()
            for a in [a for a, ts in _fails.items() if ts[-1] < now - 900]:
                del _fails[a]
            return sum(t > now - 900 for t in _fails.get(self._addr(), [])) >= LOGIN_FAILS

    def _failed(self):
        with _lock:
            _fails.setdefault(self._addr(), []).append(time.time())

    def _login(self, body):
        if self._locked():
            return self._reply(False, "Too many wrong passwords. Try again in 15 minutes.")
        oid = by_email(body.get("email"))
        o = _owners.get(oid)
        if not check_password(o, body.get("password")) or o["off"]:
            self._failed()
            return self._reply(False, "Wrong email address or password.")
        return self._reply(True, None, new_session(oid))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bind", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8100)
    ap.add_argument("--work", default=os.path.join(HERE, "work"), help="where accounts are kept")
    ap.add_argument("--admin", default="http://127.0.0.1:8090", help="the course admin site")
    ap.add_argument("--add-staff", nargs=2, metavar=("EMAIL", "NAME"),
                    help="make a staff account (or set its password) and exit")
    args = ap.parse_args()
    _cfg.update(work=os.path.abspath(args.work), admin=args.admin.rstrip("/"),
                key=os.environ.get("KWIVER_SITE_KEY", ""), contact=os.environ.get("KWIVER_CONTACT", ""))
    os.makedirs(_cfg["work"], exist_ok=True)
    _owners.update(read_json("owners.json"))
    if args.add_staff:
        return add_staff(*args.add_staff)
    _links.update(read_json("links.json"))
    _sessions.update(read_json("sessions.json"))
    if not _cfg["key"]:
        print("KWIVER_SITE_KEY isn't set: carts and requests won't work")
    if not _owners:
        print('no accounts yet: make one with --add-staff EMAIL "NAME"')
    srv = ThreadingHTTPServer((args.bind, args.port), Handler)
    print(f"Kwiver Golf website on http://{args.bind}:{args.port}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
