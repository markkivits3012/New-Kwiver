#!/usr/bin/env python3
"""The cart driving itself, end to end on a PC: the real TrolleyGate and motorlink's
MotorTrolley (with steer.py inside), the simulated cart from test_steer.py in place
of the motor controller, the GPS and the compass. Real time: about two minutes.

    python motor/sim/test_selfdrive.py
"""
import math
import os
import random
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "server"))
import motorlink  # noqa: E402
import steer  # noqa: E402
from test_steer import Cart, ok, FAILS  # noqa: E402
from trolley import TrolleyGate  # noqa: E402

motorlink.find_bridge = lambda p: None      # no serial port: the simulation below is the S3


class Rig:
    """A simulated cart wired to a MotorTrolley: what it would send the S3 turns the
    wheels; the S3's reports (M, P) come back, and the GPS and compass."""

    def __init__(self, seed=1, self_drive=True, speeds=None, **cart):
        self.c = Cart(random.Random(seed), **cart)
        self.c.still = 2.0
        self.t0 = time.time()
        self.top = speeds or {"hand": 1.5, "self": 1.5}
        self.m = motorlink.MotorTrolley(self.fix, speeds=lambda: self.top, compass=self,
                                        self_drive=self_drive)
        self.g = TrolleyGate(self.m, None, None, tempfile.mkdtemp(), lambda: None,
                             remote_linked=lambda: True)
        self.fastest = 0.0
        self.sent = []
        end = self.m._end
        self.m._end = lambda text, *a: (self.sent.append(text), end(text, *a))[1]
        self.run = True
        threading.Thread(target=self._loop, daemon=True).start()
        threading.Thread(target=self._beat, daemon=True).start()
        time.sleep(0.6)

    def fix(self):
        return self.c.fix

    def heading(self):                          # the compass Reader's one method used
        return self.c.compass()

    def _beat(self):                            # the screen's heartbeat, every second
        while self.run:
            if getattr(self, "screen", True):
                self.g.heartbeat()
            time.sleep(1)

    def _loop(self):
        last, report = time.time(), 0.0
        while self.run:
            time.sleep(0.02)
            now = time.time()
            with self.m.lock:
                st, want = self.m.state, self.m.want
            if st in ("manual", "driving"):
                l, r = want[0] / 100, want[1] / 100
            else:
                l = r = 0.0
            self.fastest = max(self.fastest, abs(l), abs(r))
            self.c.step(now - last, l, r, now)   # fixes stamped with the Pi's clock, as gps_server does
            last = now
            if now - report >= 0.2:
                report = now
                moving = int(max(map(abs, self.c.v)) > 0.02)
                mph = [abs(v) / steer.MPS_PER_MPH for v in self.c.v]
                self.m._got(motorlink.frame(f"M {moving} 0 0 {mph[0]:.2f} {mph[1]:.2f} {int((now - self.t0) * 1000)} 0").strip())
                odo = self.c.odo()
                self.m._got(motorlink.frame(f"P {round(odo[0] * 1000)} {round(odo[1] * 1000)}").strip())

    def send(self, x, y):
        """Hold the map at x m east, y m north, tap Send cart, press GO on the remote."""
        lat, lon = self.c.local.latlon(x, y)
        okc, msg = self.g.command({"cmd": "check", "lat": lat, "lon": lon})
        if not okc:
            return False, msg
        oka, a = self.g.command({"cmd": "ask", "lat": lat, "lon": lon})
        if not oka:
            return False, a
        return self.g.answer(a["id"], True)

    def wait(self, secs, until=lambda s: s["state"] in ("idle", "stopped")):
        end = time.time() + secs
        while time.time() < end:
            s = self.g.status()
            if s["state"] != "driving" and until(s):
                return s
            time.sleep(0.1)
        return self.g.status()

    def miss(self, x, y):
        return math.hypot(x - self.c.x, y - self.c.y)

    def close(self):
        self.run = False


def main():
    print("-- switched off (the default)")
    r = Rig(self_drive=False)
    okc, msg = r.g.command({"cmd": "check", "lat": 41.29, "lon": -73.25})
    ok("off: every spot refused", not okc and "can't drive itself" in msg, msg)
    ok("off: the screen isn't offered Send cart", r.g.status()["self"] is False)
    r.close()

    print("-- a drive, start to end")
    r = Rig(seed=2, speeds={"hand": 1.5, "self": 3.0})
    okd, msg = r.send(6, 14)
    ok("held spot, GO on the remote: it sets off", okd, msg)
    ok("... at 1 mph, whatever Settings says (3)", "1 mph" in msg, msg)
    ok("... the screen sees it driving, with its goal", r.g.status()["state"] == "driving"
       and r.g.status()["goal"] is not None, r.g.status()["msg"])
    s = r.wait(80)
    ok("arrives", s["state"] == "idle" and s["msg"] == "Arrived", s["msg"])
    ok("... within 6 m of the spot (GPS error)", r.miss(6, 14) < 6, f"{r.miss(6, 14):.1f} m")
    ok("... never over 1 mph on a wheel", r.fastest <= 1.0 + 0.01, f"{r.fastest:.2f} mph")
    r.close()

    print("-- what it refuses")
    r = Rig(seed=3)
    okc, msg = r.g.command({"cmd": "check", **dict(zip(("lat", "lon"), r.c.local.latlon(0, 120)))})
    ok("120 m away: allowed (no closer limit than the gate's)", okc, msg)
    okc, msg = r.g.command({"cmd": "check", **dict(zip(("lat", "lon"), r.c.local.latlon(0, 900)))})
    ok("900 m away: refused (the gate's 800 m)", not okc and "limit is 800" in msg, msg)
    okg, msg = r.g.command({"cmd": "goto", "target": "next_tee", "hole": 1})
    ok("Next tee and the like: refused for now", not okg, msg)
    r.c.gps_on, r.c.fix = False, None
    okc, msg = r.g.command({"cmd": "check", "lat": 41.29, "lon": -73.25})
    ok("no GPS position: refused", not okc and "GPS" in msg, msg)
    r.close()

    print("-- what stops it")
    r = Rig(seed=4)
    r.send(0, 25), time.sleep(12)
    moving = r.g.status()["state"] == "driving"
    r.g.command({"cmd": "stop"}, by="remote")
    s = r.g.status()
    ok("STOP on the remote while driving: stopped, brakes sent", moving and s["state"] == "stopped"
       and "S" in r.sent, (moving, s["msg"], r.sent))
    time.sleep(1.5)
    ok("... and it stays still", max(map(abs, r.c.v)) < 0.02)
    r.close()

    r = Rig(seed=5)
    r.send(0, 25), time.sleep(10)
    r.screen = False
    s = r.wait(6)
    ok("the screen goes quiet: stops within 3-4 s", s["state"] == "stopped" and "screen" in s["msg"], s["msg"])
    r.close()

    r = Rig(seed=6)
    r.send(0, 25), time.sleep(10)
    r.g.drive(0.5, 0)
    ok("the remote's stick pushed: hand driving takes over", r.g.status()["state"] == "manual",
       r.g.status()["msg"])
    r.g.drive(0, 0)
    time.sleep(1)
    ok("... let go: stands still, not back to driving itself", r.g.status()["state"] == "idle"
       and max(map(abs, r.c.v)) < 0.02, r.g.status()["msg"])
    r.close()

    r = Rig(seed=7)
    r.send(0, 25), time.sleep(10)
    r.c.gps_on = False
    s = r.wait(5)
    ok("GPS lost on the way: stops", s["state"] == "stopped" and "GPS" in s["msg"], s["msg"])
    r.close()

    print("FAILED" if FAILS else "all passed")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
