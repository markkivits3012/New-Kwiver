"""Wi-Fi from the touch screen (Settings > Wi-Fi): the map server's half.

The service is sandboxed and can't reach NetworkManager, so it only writes a
request file for the root helper (pi/wifi_helper.py, started by
golf-map-wifi.path) and reads its answer:

    <dir>/wifi-request.json   {"id", "cmd", "ssid", "password"}   (the helper deletes it)
    <dir>/wifi-status.json    the helper's answer, no passwords

<dir> is /run/golf-map on the Pi (in memory: a typed password never reaches the
SD card). On a PC, --mock-wifi answers with a pretend NetworkManager instead.
"""
import json
import os
import re
import sys
import threading
import time
import uuid

REQ, STATUS = "wifi-request.json", "wifi-status.json"
HELPER_WAIT_S = 25   # no answer by then: the helper isn't installed or running
CONNECT_WAIT_S = 90  # joining a network can take a while


class Wifi:
    def __init__(self, folder):
        self.dir = os.path.abspath(folder)
        os.makedirs(self.dir, exist_ok=True)
        self._lock = threading.Lock()
        self.pending = None  # (id, cmd, sent at)

    def _status(self):
        try:
            with open(os.path.join(self.dir, STATUS), encoding="utf-8") as f:
                s = json.load(f)
            return s if isinstance(s, dict) else {}
        except (OSError, ValueError):
            return {}

    def status(self):
        s = self._status()
        out = {"device": s.get("device"), "connected": s.get("connected"), "internet": bool(s.get("internet")),
               "networks": s.get("networks") or [], "busy": False, "cmd": s.get("cmd"),
               "ok": s.get("ok"), "msg": s.get("msg") or "", "helper": bool(s)}
        with self._lock:
            p = self.pending
            if p and s.get("id") == p[0] and not s.get("busy"):
                self.pending = None
            elif p:
                waited = time.time() - p[2]
                answered = s.get("id") == p[0]
                if not answered and waited > HELPER_WAIT_S or waited > CONNECT_WAIT_S + HELPER_WAIT_S:
                    self.pending = None
                    out.update(busy=False, ok=False, msg="The Wi-Fi helper isn't answering (pi/install.sh sets it up).")
                else:
                    out.update(busy=True, cmd=p[1], msg="")
        return out

    def request(self, body):
        cmd = body.get("cmd")
        if cmd not in ("scan", "connect", "forget"):
            return False, "Bad Wi-Fi request."
        req = {"cmd": cmd, "id": uuid.uuid4().hex[:12]}
        if cmd in ("connect", "forget"):
            ssid = body.get("ssid")
            if not (isinstance(ssid, str) and 0 < len(ssid.encode()) <= 32 and ssid.isprintable()
                    and not ssid.startswith("-")):
                return False, "Bad network name."
            req["ssid"] = ssid
        if cmd == "connect":
            pw = body.get("password")
            if pw is not None and not (isinstance(pw, str) and re.fullmatch(r"[ -~]{8,63}", pw)):
                return False, "The password must be 8 to 63 characters."
            req["password"] = pw
        self.status()  # clears the last request if the helper has answered it
        with self._lock:
            if self.pending and time.time() - self.pending[2] < HELPER_WAIT_S + CONNECT_WAIT_S:
                return False, "Busy with the last Wi-Fi request."
            path = os.path.join(self.dir, REQ)
            tmp = path + ".tmp"
            # 0600: it may hold a password. Renamed in whole, so the helper
            # (triggered by the file appearing) never reads half of it.
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(req, f)
            os.replace(tmp, path)
            self.pending = (req["id"], cmd, time.time())
        return True, self.status()


class FakeNmcli:
    """A pretend NetworkManager for --mock-wifi on a PC: nmcli's terse output
    for the commands pi/wifi_helper.py runs. "Home Wi-Fi" takes password
    "golfcart1"; "Phone" is saved already."""
    def __init__(self):
        self.air = [("Home Wi-Fi", 82, "WPA2"), ("Phone", 64, "WPA2"), ("Clubhouse Guest", 47, ""),
                    ("Pro Shop: Staff", 30, "WPA2 WPA3")]
        self.saved = {"Phone": "Phone"}  # ssid -> connection name
        self.pw = {"Home Wi-Fi": "golfcart1", "Phone": "hotspot99", "Pro Shop: Staff": "staffonly"}
        self.active = None

    def __call__(self, args, timeout=45):
        time.sleep(0.6)
        e = lambda s: s.replace("\\", "\\\\").replace(":", "\\:")
        a = args
        if a[:3] == ["-t", "-f", "DEVICE,TYPE,STATE,CONNECTION"]:
            st = f"connected:{e(self.active)}" if self.active else "disconnected:"
            return 0, f"eth0:ethernet:unavailable:\nwlan0:wifi:{st}\n", ""
        if a[:3] == ["-t", "networking", "connectivity"]:
            return 0, "full\n" if self.active else "none\n", ""
        if a[:3] == ["-t", "-f", "NAME,TYPE"]:
            return 0, "".join(f"{e(n)}:802-11-wireless\n" for n in self.saved.values()) + "lo:loopback\n", ""
        if a[:2] == ["-g", "802-11-wireless.ssid"]:
            return 0, next((s for s, n in self.saved.items() if n == a[-1]), "") + "\n", ""
        if a[:3] == ["-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY"]:
            return 0, "".join(f"{'*' if s == self.active else ' '}:{e(s)}:{sig}:{sec}\n" for s, sig, sec in self.air), ""
        if a[:3] == ["connection", "up", "id"]:
            ssid = next(s for s, n in self.saved.items() if n == a[3])
            self.active = ssid
            return 0, "Connection successfully activated\n", ""
        if a[:3] == ["device", "wifi", "connect"]:
            ssid, pw = a[3], (a[5] if len(a) > 5 else None)
            if ssid not in [x[0] for x in self.air]:
                return 10, "", f"Error: No network with SSID '{ssid}' found.\n"
            self.saved[ssid] = ssid
            if self.pw.get(ssid) not in (None, pw):
                return 4, "", "Error: Connection activation failed: Secrets were required, but not provided.\n"
            self.active = ssid
            return 0, f"Device 'wlan0' successfully activated\n", ""
        if a[:3] == ["connection", "delete", "id"]:
            for s, n in list(self.saved.items()):
                if n == a[3]:
                    del self.saved[s]
                    if self.active == s:
                        self.active = None
            return 0, "deleted\n", ""
        return 1, "", f"fake nmcli: {' '.join(a)}\n"


def start_mock(folder):
    """--mock-wifi: answer requests like golf-map-wifi.path + pi/wifi_helper.py would."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
    import wifi_helper
    nm = FakeNmcli()
    wifi_helper.write_status(folder, {"id": None, "cmd": None, "busy": False, "ok": True, "msg": "",
                                      **wifi_helper.state(nm)})

    def loop():
        while True:
            if not wifi_helper.handle(folder, nm):
                time.sleep(0.3)
    threading.Thread(target=loop, daemon=True).start()
