"""The handheld remote's link: the radio bridge (bridge/, an ESP32 talking to
the remote over ESP-NOW, wired to the Pi's UART2 or plugged into its USB), and a
mock remote for testing on a PC over UDP. The wire format and the session rules are in remote/PROTOCOL.md;
keep the two in step.

The remote sends a signed heartbeat with its GPS fix every second, STOP,
hold-to-drive commands and "go to the next tee" or "to the green". The listener
checks every message against the pairing key (remote.key in the state folder,
made by pi/pair-remote.sh), keeps the newest status for the Settings screen,
passes STOP, drive, the go-tos and the answer to "send the cart to the marker?" to the trolley gate, and answers each heartbeat with
the yardages for the hole on the cart's screen.
"""
import glob
import hashlib
import hmac
import json
import math
import os
import secrets
import select
import socket
import threading
import time

PORT = 8091                       # the PC mock's UDP port on 127.0.0.1
# Where to look, in order: wired to UART2 (udev name from pi/gpio-serial.sh),
# then USB, where the chip's own USB names itself Espressif. (A GPS on a CP2102
# or CH340 looks like any other serial port: never guess at those.)
BRIDGE_GLOB = "/dev/golfmap-bridge /dev/serial/by-id/*Espressif*"
BRIDGE_LINE = 2048                # longest line from the bridge
BRIDGE_QUIET_S = 25.0             # the bridge notes every 10 s; silence = not wired
LINK_TIMEOUT_S = 3.0              # same as the trolley's screen heartbeat
MAX_PENDING = 4
MAX_JSON = 600
KEY_FILE = "remote.key"
MAX_MSG = 60                      # longest reply text the remote can show
YD = 1.09361


def sign(key, obj):
    body = json.dumps(obj, separators=(",", ":")).encode()
    return hmac.new(key, body, hashlib.sha256).hexdigest()[:32].encode() + b" " + body


def verify(key, data):
    """-> the message dict, or None if it isn't one signed with key."""
    mac, _, body = data.partition(b" ")
    if len(mac) != 32 or not 0 < len(body) <= MAX_JSON:
        return None
    good = hmac.new(key, body, hashlib.sha256).hexdigest()[:32].encode()
    if not hmac.compare_digest(mac, good):
        return None
    try:
        msg = json.loads(body)
    except ValueError:
        return None
    return msg if isinstance(msg, dict) else None


def read_key(path):
    try:
        with open(path, encoding="ascii") as f:
            k = bytes.fromhex(f.read().strip())
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    return k if len(k) == 16 else None


def _num(v, lo, hi):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and lo <= v <= hi


def _int(v, lo, hi):
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


def clean_fix(f):
    """The remote's fix if every field is in range, else None."""
    if not (isinstance(f, dict) and _num(f.get("lat"), -90, 90) and _num(f.get("lon"), -180, 180)):
        return None
    acc, q, sats = f.get("acc"), f.get("q"), f.get("sats")
    return {"lat": f["lat"], "lon": f["lon"],
            "acc": acc if _num(acc, 0, 10000) else None,
            "q": q if q in (1, 2, 3, 4, 5) else None,
            "sats": sats if _num(sats, 0, 99) else None}


def _xy(p, o):
    """Metres east/north of o: flat is fine across one hole."""
    return ((p[1] - o[1]) * 111320 * math.cos(math.radians(o[0])), (p[0] - o[0]) * 110540)


def green_yards(at, hole):
    """[front, center, back] yards from at (lat, lon) to hole's green. Front and
    back are where the line from at through the pin crosses the green's edge
    (as greenDepth() in app.js); None without a green outline."""
    c = _xy(hole["pin"], at)
    center = round(math.hypot(*c) * YD)
    ts = []
    g = [_xy(q, at) for q in hole.get("green") or []]
    for a, b in zip(g, g[1:] + g[:1]):
        ex, ey = b[0] - a[0], b[1] - a[1]
        den = c[0] * ey - c[1] * ex
        if abs(den) < 1e-9:
            continue
        t = (a[0] * ey - a[1] * ex) / den
        u = (a[0] * c[1] - a[1] * c[0]) / den
        if 0 <= u <= 1 and t >= 0:
            ts.append(t)
    if not ts:
        return [None, center, None]
    return [round(min(ts) * center), center, round(max(ts) * center)]


# What the remote may send the cart to: the tee after the screen's hole, or beside
# that hole's green. Both go through the trolley gate like the screen's own.
GOTO_TARGETS = ("next_tee", "green_side")


def metres_between(a, b):
    return round(math.hypot(*_xy((b["lat"], b["lon"]), (a["lat"], a["lon"]))))


def yards_between(a, b):
    return round(math.hypot(*_xy((b["lat"], b["lon"]), (a["lat"], a["lon"]))) * YD)


class RemoteLink:
    """Listens for the remote. status() is what the Settings card shows.

    Hooks: on_stop(); on_drive(v, w); on_goto(target) -> (ok, msg), target one
    of GOTO_TARGETS; on_score(hole, strokes or None); on_answer(id, go) -> (ok, msg); trolley_state() -> "none"/"idle"/...;
    info(fix) -> extra ack fields (hole, next, yd, cart, cg, card, ask: see PROTOCOL.md)."""

    def __init__(self, key_path, bridge=BRIDGE_GLOB, on_stop=None, trolley_state=None,
                 key=None, port=PORT, on_drive=None, on_goto=None, on_score=None, info=None, on_answer=None):
        self.key_path, self.bridge, self.port = key_path, bridge, port
        self.on_stop = on_stop or (lambda: None)
        self.on_drive = on_drive or (lambda v, w: None)
        self.on_goto = on_goto or (lambda target: (False, "No trolley."))
        self.on_score = on_score or (lambda hole, strokes: None)
        self.on_answer = on_answer or (lambda aid, go: (False, "No trolley."))
        self.info = info or (lambda fix: {})
        self.trolley_state = trolley_state or (lambda: "none")
        self.fixed_key = key              # the PC mock's: it talks UDP on 127.0.0.1
        self.lock = threading.Lock()
        self.sid, self.last_seq, self.pending = None, 0, []
        self.st = {"state": "off", "seen": None, "addr": None, "fix": None, "bat": None,
                   "stop_t": None, "mock": key is not None}
        threading.Thread(target=self._run, daemon=True).start()

    def status(self):
        with self.lock:
            s = dict(self.st)
        if s["state"] == "linked" and time.time() - s["seen"] > LINK_TIMEOUT_S:
            s["state"] = "lost"  # follow mode, once built, must stop here
        s["t"] = time.time()
        return s

    def _set(self, **kw):
        with self.lock:
            self.st.update(kw)

    def _run(self):
        """Wait for a key and the bridge, then serve forever (a bridge pulled out
        and plugged back in is picked up again)."""
        while True:
            key = self.fixed_key or read_key(self.key_path)
            if not key:
                self._set(state="off")      # not paired: run pi/pair-remote.sh
                time.sleep(5)
                continue
            try:
                if self.fixed_key:
                    self._serve_udp(key)
                else:
                    self._serve_bridge(key)
            except OSError:
                pass
            if self.st["state"] in ("off", "waiting"):
                self._set(state="nobridge")
            time.sleep(2)

    def _serve_udp(self, key):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.bind(("127.0.0.1", self.port))
            self._set(state="waiting")
            while True:
                data, addr = sock.recvfrom(1024)
                msg = verify(key, data)
                reply = msg and self._handle(msg, addr)
                if reply:
                    sock.sendto(sign(key, reply), addr)

    def _serve_bridge(self, key):
        """Lines from the bridge: "R <remote's MAC> <message>"; replies go back as
        "T <MAC> <message>". Lines starting with # are notes for people.
        A UART is there whether or not anything is wired to it, so the bridge
        counts as connected only while lines arrive (it notes every 10 s)."""
        path = find_bridge(self.bridge)
        if not path:
            self._set(state="nobridge")     # radio bridge not plugged in
            return
        fd = open_serial(path)
        try:
            self._set(state="nobridge")
            for line in read_lines(fd, BRIDGE_QUIET_S):
                if line is None:
                    self._set(state="nobridge")     # silent: not wired, or no power
                    continue
                if self.st["state"] == "nobridge":
                    self._set(state="waiting")
                tag, _, rest = line.rstrip(b"\r").partition(b" ")
                mac, _, data = rest.partition(b" ")
                if tag != b"R" or len(mac) != 12:
                    continue
                msg = verify(key, data)
                reply = msg and self._handle(msg, (mac.decode("ascii", "replace"),))
                if reply:
                    os.write(fd, b"T " + mac + b" " + sign(key, reply) + b"\n")
        finally:
            os.close(fd)

    def _handle(self, msg, addr):
        k = msg.get("k")
        if k == "stop":
            # always obeyed, even replayed or without a session: stopping is safe
            self.on_stop()
            self._set(stop_t=time.time())
            return {"k": "ack", "seq": msg.get("seq"), "trolley": self.trolley_state()}
        if k == "hello":
            n = msg.get("n")
            if not (isinstance(n, str) and len(n) == 8):
                return None
            sid = secrets.token_hex(8)
            with self.lock:
                self.pending = (self.pending + [sid])[-MAX_PENDING:]
            return {"k": "welcome", "n": n, "sid": sid}
        if k not in ("hb", "drive", "cmd"):
            return None
        # the rest moves the cart or proves the link: only in a live session, in order
        sid, seq = msg.get("sid"), msg.get("seq")
        if not _num(seq, 1, 2 ** 53):
            return None
        with self.lock:
            if sid in self.pending:
                self.sid, self.last_seq, self.pending = sid, 0, []
            if sid != self.sid:
                return {"k": "rehello"}
            if seq <= self.last_seq:
                return None  # replayed or out of order
            self.last_seq = seq
            self.st.update(state="linked", seen=time.time(), addr=addr[0])
            if k == "hb":
                bat = msg.get("bat")
                self.st.update(fix=clean_fix(msg.get("fix")),
                               bat=round(bat) if _num(bat, 0, 100) else None)
            fix = self.st["fix"]
        if k == "drive":
            v, w = msg.get("v"), msg.get("w")
            if not (_num(v, -1, 1) and _num(w, -1, 1)):
                return None
            self.on_drive(v, w)
        elif k == "cmd" and msg.get("cmd") == "score":
            # answered with an ack: its card shows the score once the screen has it
            hole, n = msg.get("hole"), msg.get("strokes")
            if not (_int(hole, 1, 99) and (n is None or _int(n, 1, 30))):
                return None
            self.on_score(hole, n)
        elif k == "cmd" and msg.get("cmd") == "answer":
            aid, go = msg.get("id"), msg.get("go")
            if not (_int(aid, 1, 2 ** 31) and isinstance(go, bool)):
                return None
            ok, text = self.on_answer(aid, go)
            return {"k": "res", "seq": seq, "ok": ok, "msg": str(text)[:MAX_MSG]}
        elif k == "cmd":
            if msg.get("cmd") != "goto" or msg.get("target") not in GOTO_TARGETS:
                return {"k": "res", "seq": seq, "ok": False, "msg": "Unknown command."}
            ok, text = self.on_goto(msg["target"])
            return {"k": "res", "seq": seq, "ok": ok, "msg": str(text)[:MAX_MSG]}
        return {"k": "ack", "seq": seq, "trolley": self.trolley_state(), **self.info(fix)}


class MockRemote:
    """Pretend remote for the PC: speaks the real protocol to the listener on
    127.0.0.1, walking a few metres beside the cart with a slowly draining
    battery. answer: what it presses 3 s after the cart asks to be sent to a
    marker: "go", "cancel" or "none"."""

    def __init__(self, key, port, cart_fix, answer="go"):
        self.key, self.port, self.cart_fix, self.answer = key, port, cart_fix, answer
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(0.5)
        to = ("127.0.0.1", self.port)
        sid, seq, bat, t0 = None, 0, 96.0, time.time()
        asked, asked_t = None, 0.0
        while True:
            try:
                if sid is None:
                    n = secrets.token_hex(4)
                    sock.sendto(sign(self.key, {"k": "hello", "n": n}), to)
                else:
                    seq += 1
                    sock.sendto(sign(self.key, {"k": "hb", "sid": sid, "seq": seq,
                                                "fix": self._fix(time.time() - t0), "bat": round(bat)}), to)
                msg = verify(self.key, sock.recvfrom(1024)[0])
                if msg and msg.get("k") == "welcome" and sid is None and msg.get("n") == n:
                    sid, seq = msg["sid"], 0
                elif msg and msg.get("k") == "rehello":
                    sid = None
                ask = msg and msg.get("ask")
                if ask and ask["id"] != asked:
                    asked, asked_t = ask["id"], time.time()
                elif ask and self.answer != "none" and time.time() - asked_t >= 3:
                    seq += 1
                    sock.sendto(sign(self.key, {"k": "cmd", "sid": sid, "seq": seq, "cmd": "answer",
                                                "id": asked, "go": self.answer == "go"}), to)
                    sock.recvfrom(1024)
            except OSError:  # listener not up yet, or no reply
                pass
            bat = max(5.0, bat - 0.01)
            time.sleep(1)

    def _fix(self, t):
        f = self.cart_fix()
        if not f:
            return None
        # ~6 m from the cart, circling slowly, like a golfer walking beside it
        a = t / 20
        return {"lat": round(f["lat"] + 6 * math.cos(a) / 111320, 7),
                "lon": round(f["lon"] + 6 * math.sin(a) / (111320 * math.cos(math.radians(f["lat"]))), 7),
                "acc": 3.8, "q": 1, "sats": 9}


def find_bridge(spec):
    """The bridge's device: spec is paths or globs, space-separated; the first
    match wins."""
    for pat in spec.split():
        hits = sorted(glob.glob(pat))
        if hits:
            return hits[0]
    return None


def read_lines(fd, quiet_s):
    """Lines from fd (without the newline); None after quiet_s with no line.
    Ends when the port goes away (USB unplugged). Overlong lines are dropped."""
    buf = b""
    while True:
        if not select.select([fd], [], [], quiet_s)[0]:
            buf = b""
            yield None
            continue
        data = os.read(fd, 4096)
        if not data:
            return
        buf += data
        *lines, buf = buf.split(b"\n")
        for line in lines:
            if len(line) <= BRIDGE_LINE:
                yield line
        if len(buf) > BRIDGE_LINE:
            buf = b""


def open_serial(path):
    """Open a serial port raw at 115200 (stdlib termios: no pyserial on the Pi)."""
    import termios  # not on Windows; only the Pi has a bridge
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY)
    a = termios.tcgetattr(fd)
    a[0] = a[1] = a[3] = 0                     # raw: no echo, no line editing, no CR/LF changes
    a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    a[4] = a[5] = termios.B115200
    a[6][termios.VMIN], a[6][termios.VTIME] = 1, 0
    termios.tcsetattr(fd, termios.TCSANOW, a)
    termios.tcflush(fd, termios.TCIFLUSH)      # drop anything half-sent before we opened it
    return fd


def mock_key():
    return secrets.token_bytes(16)
