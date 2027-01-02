"""Trolley commands: the safety gate every command passes through, and a mock
trolley for testing on a PC. The real cart's wheels are in motorlink.py.

The gate is the only way a command reaches a trolley. It:
  - accepts only "stop" and "goto" with a known target,
  - turns named targets (next tee, green side, golfer) into a legal parking
    spot using the keep-out map, and refuses goals on greens, tees, bunkers,
    water or off the course,
  - drives named targets along approved library routes when the trolley is
    at a route's start (routes.py), and with library_only refuses them otherwise,
  - refuses goals more than MAX_GOAL_M from the trolley and repeated "goto"
    faster than once a second,
  - sends the trolley to a spot held on the map only after GO on the handheld
    remote: the screen's "ask" waits here, and only answer() can start it,
  - writes every command, accepted or refused, to an audit log.

Hold-to-drive from the handheld remote (drive()) skips the goal checks: the
golfer steers by eye. The backend stops it within DRIVE_TIMEOUT_S of the last
drive command, and refuses to drive into keep-out ground.

A trolley backend needs the same five methods as MockTrolley: status(),
goto(lat, lon, label, route), stop(why), heartbeat(), drive(v, w). One with
hand_only = True (motorlink.py) is never sent anywhere: keepout may be None. It may
set max_goal_m (a closer limit) and straight_only (it drives a straight line: the
line is checked, named targets are refused). Without a keep-out map (a field test
away from a course) a spot is only checked for distance.
"""
import datetime
import json
import math
import os
import secrets
import threading
import time

from routes import Spots

MAX_GOAL_M = 800.0
START_FREE_M = 4.0               # straight_only: the line is checked from this far out
GOTO_MIN_INTERVAL_S = 1.0
GOLFER_STALE_S = 10.0
TARGETS = ("next_tee", "green_side", "golfer")
LET_GO_S = 0.6                   # no drive command this long: the stick was let go
ASK_S = 20.0                     # the remote's GO must come within this
ASK_SHOW_S = 5.0                 # how long the outcome stays in the status
ASK_MOVED_M = 5.0                # the trolley moved this far since asking: ask again
YD = 1.09361


class TrolleyGate:
    def __init__(self, backend, keepout, course, log_dir, golfer_fix, library=None, library_only=False,
                 remote_linked=None):
        self.t = backend
        self.k = keepout
        self.spots = Spots(keepout, course) if keepout else None
        self.hand_only = getattr(backend, "hand_only", False)
        self.library = library            # RouteLibrary, or None
        self.library_only = library_only  # refuse named moves with no approved route
        self.golfer_fix = golfer_fix
        self.remote_linked = remote_linked or (lambda: False)
        self.ask = None                   # a spot waiting for the remote's GO, or how that ended
        self.ask_lock = threading.Lock()
        self.stops = 0                    # STOPs and hand driving so far: see _go()
        self.drive_lock = threading.Lock()
        self.drive_off = False            # STOP came: no hand driving until the stick is let go
        self.last_push = 0.0
        self.last_goto = 0.0
        self.log_path = os.path.join(log_dir, "trolley-commands.jsonl")
        os.makedirs(log_dir, exist_ok=True)
        self.log_lock = threading.Lock()

    # ---- named targets ---------------------------------------------------------
    def _resolve(self, body):
        """-> (lat, lon, label, spot key or None) or raise ValueError(reason)."""
        target = body.get("target")
        if target == "golfer":
            fix = self.golfer_fix()
            if not fix or time.time() - fix["t"] > GOLFER_STALE_S:
                raise ValueError("No current golfer position.")
            p = self.k.nearest_free((fix["lat"], fix["lon"]), 15)
            if not p:
                raise ValueError("You're not near any ground the trolley may drive on.")
            return p[0], p[1], "you", None

        no = int(body.get("hole", 0))
        if no not in self.spots.holes:
            raise ValueError("Unknown hole.")
        if target == "next_tee":
            nxt = self.spots.next_hole(no)["no"]
            spot = self.spots.tee(nxt)
            if not spot:
                raise ValueError(f"No legal parking spot found near the hole {nxt} tee.")
            return spot[0], spot[1], f"the hole {nxt} tee", f"tee:{nxt}"

        if target == "green_side":
            spot = self.spots.green(no)
            if not spot:
                raise ValueError(f"No legal parking spot found beside the hole {no} green.")
            return spot[0], spot[1], f"beside the hole {no} green", f"green:{no}"

        raise ValueError("Unknown target.")

    def _go(self, stops, lat, lon, label, path):
        """Start the trolley, unless STOP or the stick came (stops: the count when the
        command did) while the route was being planned: they win."""
        ok, msg = self.t.goto(lat, lon, label, path)
        if self.stops != stops:
            self.t.stop("Stopped")
            return False, "Stopped."
        return ok, msg

    # ---- a spot held on the map ----------------------------------------------------
    def _far(self, a, b):
        """Metres between two lat/lons (no keep-out map in a field test)."""
        if self.k:
            return self.k.length_m([a, b])
        k = math.cos(math.radians(a[0]))
        return math.hypot((b[1] - a[1]) * k, b[0] - a[0]) * 111320.0

    def _spot(self, body, status):
        """-> (lat, lon, yards from the trolley) or raise ValueError(reason)."""
        try:
            p = (float(body["lat"]), float(body["lon"]))
        except (KeyError, TypeError, ValueError):
            raise ValueError("Bad position.")
        if not (math.isfinite(p[0]) and math.isfinite(p[1])):
            raise ValueError("Bad position.")
        if status["lat"] is None:
            raise ValueError("The cart has no GPS position.")
        if self.k:
            ok, why = self.k.check(p)
            if not ok:
                raise ValueError(f"Can't send it there: it's {why}.")
        at = (status["lat"], status["lon"])
        far, limit = self._far(at, p), getattr(self.t, "max_goal_m", MAX_GOAL_M)
        if far > limit:
            raise ValueError(f"That's {far:.0f} m away; the limit is {limit:.0f} m.")
        if status["state"] in ("driving", "manual"):
            raise ValueError("The cart is moving. Stop it first.")
        if self.k and getattr(self.t, "straight_only", False):
            # the real cart drives a straight line: nothing it mustn't cross may be on it.
            # Not counting its first few metres: it often stands beside a tee or green,
            # and its GPS puts it a metre or two off.
            a, b = self.k.xy(at), self.k.xy(p)
            d = math.hypot(b[0] - a[0], b[1] - a[1])
            if d > START_FREE_M:
                a = (a[0] + (b[0] - a[0]) * START_FREE_M / d, a[1] + (b[1] - a[1]) * START_FREE_M / d)
            if not self.k.clear(a, b):
                raise ValueError("Something it mustn't cross is in the way. Pick a spot in a straight clear line.")
        elif self.k and not self.k.plan(at, p):
            raise ValueError("No route to that spot.")
        return p[0], p[1], round(far * YD)

    def _end_ask(self, state, msg, only=None):
        """Close a waiting ask (only: that id). -> the ask, or None if there wasn't one."""
        with self.ask_lock:
            a = self.ask
            if not a or a["state"] != "waiting" or (only is not None and a["id"] != only):
                return None
            self.ask = {**a, "state": state, "msg": msg, "t": time.time()}
            return a

    def asking(self):
        """The ask for the screen: waiting, or how the last one ended; else None."""
        a, now = self.ask, time.time()
        if a and a["state"] == "waiting" and now - a["t"] > ASK_S:
            if self._end_ask("expired", "No answer from the remote.", a["id"]):
                self._audit({"by": "remote", "cmd": "answer", "request": [a["lat"], a["lon"]],
                             "ok": False, "msg": "No answer from the remote."})
            a = self.ask
        if not a or (a["state"] != "waiting" and now - a["t"] > ASK_SHOW_S):
            return None
        return {k: a[k] for k in ("id", "lat", "lon", "yd", "state", "msg")}

    def answer(self, aid, go):
        """GO or Cancel on the remote for ask number aid. -> (ok, message)."""
        stops, a, status = self.stops, self.asking(), self.t.status()
        at = (status["lat"], status["lon"])
        entry = {"by": "remote", "cmd": "answer", "go": go, "trolley": list(at), "state_before": status["state"]}
        taken = a and self._end_ask(*(("starting", "Planning the way") if go else
                                      ("cancelled", "Cancelled on the remote.")), aid)
        if not taken:
            ok, msg = False, "That request has ended."
        elif not go:
            ok, msg = True, "Cancelled."
        else:
            entry["request"] = [taken["lat"], taken["lon"]]
            if status["state"] in ("driving", "manual") or at[0] is None or self._far(taken["at"], at) > ASK_MOVED_M:
                ok, msg = False, "The cart has moved. Ask again."
            else:
                ok, msg = self._go(stops, taken["lat"], taken["lon"], "the marker", None)
            with self.ask_lock:
                if self.ask and self.ask["id"] == aid:
                    self.ask.update(state="going" if ok else "refused", msg=msg, t=time.time())
        entry.update({"ok": ok, "msg": msg})
        self._audit(entry)
        return ok, msg

    # ---- commands ----------------------------------------------------------------
    def command(self, body, by="screen"):
        """Handle one command from the screen (or STOP from the remote). -> (ok, message)."""
        cmd, stops = body.get("cmd"), self.stops
        status = self.t.status()
        entry = {"by": by, "cmd": cmd, "target": body.get("target"), "hole": body.get("hole"),
                 "request": [body.get("lat"), body.get("lon")],
                 "trolley": [status["lat"], status["lon"]], "state_before": status["state"]}
        try:
            if cmd == "stop":
                self.stops += 1
                self._end_ask("cancelled", "Stopped.")
                with self.drive_lock:
                    self.drive_off = True
                    self.t.stop(f"Stopped from the {by}")
                ok, msg = True, "Stopped."
            elif self.hand_only:
                raise ValueError("The cart can't drive itself yet: use the joystick.")
            elif cmd == "check":  # the finger is still on the map: may it go there?
                try:
                    return True, {"yd": self._spot(body, status)[2]}
                except ValueError as e:
                    return False, str(e)
            elif cmd == "ask":
                lat, lon, yd = self._spot(body, status)
                if not self.remote_linked():
                    raise ValueError("The remote isn't linked, so it can't confirm.")
                a = {"id": secrets.randbelow(2 ** 30) + 1, "lat": lat, "lon": lon, "yd": yd,
                     "at": (status["lat"], status["lon"]), "state": "waiting",
                     "msg": "Confirm on the remote", "t": time.time()}
                with self.ask_lock:
                    self.ask = a
                ok, msg = True, {"id": a["id"], "yd": yd}
            elif cmd == "unask":
                self._end_ask("cancelled", "Cancelled.")
                ok, msg = True, "Cancelled."
            elif cmd == "goto":
                if body.get("target") == "point":
                    raise ValueError("Hold the map, then confirm on the remote.")
                if body.get("target") not in TARGETS:
                    raise ValueError("Unknown target.")
                if getattr(self.t, "straight_only", False):
                    raise ValueError("For now it only drives to a spot held on the map.")
                now = time.time()
                if now - self.last_goto < GOTO_MIN_INTERVAL_S:
                    raise ValueError("Too many commands; wait a second.")
                lat, lon, label, key = self._resolve(body)
                path = None
                if key and self.library:
                    path = self.library.chain((status["lat"], status["lon"]), key)
                    if path:
                        lat, lon = path[-1]  # the vetted spot the route ends at
                    elif self.library_only:
                        raise ValueError(f"No approved route from here to {label}.")
                entry.update({"goal": [lat, lon], "vetted_route": bool(path)})
                far = self.k.length_m([(status["lat"], status["lon"]), (lat, lon)])
                if far > MAX_GOAL_M:
                    raise ValueError(f"That's {far:.0f} m away; the limit is {MAX_GOAL_M:.0f} m.")
                self.last_goto = now
                self._end_ask("cancelled", "Another command came first.")
                ok, msg = self._go(stops, lat, lon, label, path)
                if ok and path:
                    msg += " (approved route)"
            else:
                raise ValueError("Unknown command.")
        except (ValueError, KeyError, TypeError) as e:
            ok, msg = False, str(e) or "Bad command."
        entry.update({"ok": ok, "msg": msg})
        self._audit(entry)
        return ok, msg

    def drive(self, v, w, by="remote"):
        """v: -1 back .. 1 forward, w: -1 left .. 1 right; 0, 0 = let go. Logged
        once when manual driving starts, not for every repeat. After a STOP, or the
        trolley stopping itself (keep-out ground ahead), a stick still pushed does
        nothing until it's let go."""
        with self.drive_lock:
            before, now = self.t.status(), time.time()
            if v or w:
                pushed = now - self.last_push < LET_GO_S
                self.last_push = now
                if pushed and (self.drive_off or before["state"] in ("stopped", "none")):
                    self.drive_off = True
                    return
                self.stops += 1
            else:
                self.last_push = 0.0     # let go: the next push is a new one
            self.drive_off = False
            self.t.drive(v, w)
        if v or w:
            self._end_ask("cancelled", "Driven by hand instead.")
        if (v or w) and before["state"] != "manual":
            self._audit({"by": by, "cmd": "drive", "trolley": [before["lat"], before["lon"]],
                         "state_before": before["state"], "ok": True, "msg": "Manual driving"})

    def heartbeat(self):
        self.t.heartbeat()

    def status(self):
        return {**self.t.status(), "ask": self.asking()}

    def _audit(self, entry):
        entry = {"t": datetime.datetime.now().isoformat(timespec="seconds"), **entry}
        with self.log_lock:
            try:
                os.makedirs(os.path.dirname(self.log_path), exist_ok=True)
                if os.path.exists(self.log_path) and os.path.getsize(self.log_path) > 5_000_000:
                    os.replace(self.log_path, self.log_path + ".1")  # keep one old file
                with open(self.log_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(entry) + "\n")
            except OSError as e:
                # logging must never block a command (STOP above all); say so and carry on
                print(f"audit log write failed: {e}", flush=True)


class MockTrolley:
    """Pretend trolley: drives planned paths at the speed in Settings, drains a
    battery, and stops itself if the screen's heartbeat stops while it's moving."""
    MS_PER_MPH = 0.44704
    HEARTBEAT_TIMEOUT_S = 3.0
    DRIVE_TIMEOUT_S = 0.6        # remote sends every 0.2 s while an arrow is held
    TURN_DPS = 45.0

    def __init__(self, keepout, start, speedup=1.0, speeds=lambda: {"hand": 1.5, "self": 1.5}):
        self.k = keepout
        self.speedup, self.speeds = speedup, speeds
        self.lock = threading.Lock()
        self.pos = start
        self.heading = 0.0
        self.state, self.msg = "idle", "Ready"
        self.goal, self.label, self.path = None, None, []
        self.battery = 100.0
        self.last_hb = 0.0
        self.vw, self.last_drive = (0.0, 0.0), 0.0
        threading.Thread(target=self._run, daemon=True).start()

    def _ms(self, which):
        return self.speeds()[which] * self.MS_PER_MPH * self.speedup

    def status(self):
        with self.lock:
            left = self.k.length_m([self.pos] + self.path) if self.path else 0.0
            return {"lat": self.pos[0], "lon": self.pos[1], "heading": round(self.heading, 1),
                    "state": self.state, "msg": self.msg, "label": self.label,
                    "goal": self.goal, "path": [self.pos] + self.path if self.path else [],
                    "eta_s": round(left / self._ms("self")) if self.path else None,
                    "battery": round(self.battery), "mock": True, "t": time.time()}

    def goto(self, lat, lon, label, route=None):
        """route: an approved library route starting near here; else plan one."""
        if route:
            lead = self.k.plan(self.pos, route[0]) or [self.pos, route[0]]
            path = lead + route[1:]
        else:
            path = self.k.plan(self.pos, (lat, lon))
        if not path:
            return False, f"No route to {label}."
        with self.lock:
            self.goal, self.label, self.path = (lat, lon), label, path[1:]
            self.state, self.msg = "driving", f"Driving to {label}"
            self.last_hb = max(self.last_hb, time.time())
        return True, f"On the way to {label}."

    def stop(self, why):
        with self.lock:
            self._halt(why)

    def heartbeat(self):
        with self.lock:
            self.last_hb = time.time()

    def drive(self, v, w):
        with self.lock:
            if not (v or w):
                if self.state == "manual":
                    self.state, self.msg = "idle", "Ready"
                return
            self.goal, self.label, self.path = None, None, []  # hand control beats a planned move
            self.state, self.msg = "manual", "Driven from the remote"
            self.vw, self.last_drive = (v, w), time.time()

    def _halt(self, why):
        self.goal, self.label, self.path = None, None, []
        self.state, self.msg = "stopped", why

    def _run(self):
        dt = 0.2
        while True:
            time.sleep(dt)
            with self.lock:
                if self.state == "manual":
                    self._steer(dt)
                    continue
                if self.state != "driving":
                    continue
                if time.time() - self.last_hb > self.HEARTBEAT_TIMEOUT_S:
                    self._halt("Stopped: lost contact with the screen")  # never auto-resumes
                    continue
                step = self._ms("self") * dt
                while step > 0 and self.path:
                    a, b = self.k.xy(self.pos), self.k.xy(self.path[0])
                    d = math.hypot(b[0] - a[0], b[1] - a[1])
                    if d > 0:
                        self.heading = math.degrees(math.atan2(b[0] - a[0], b[1] - a[1])) % 360
                    if d <= step:
                        self.pos = self.path.pop(0)
                        step -= d
                    else:
                        k = step / d
                        self.pos = self.k.latlon((a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k))
                        step = 0
                self.battery = max(0.0, self.battery - 0.0015 * dt * self.speedup)
                if not self.path:
                    self.state, self.msg = "idle", f"Arrived at {self.label}"
                    self.goal, self.label = None, None

    def _steer(self, dt):
        if time.time() - self.last_drive > self.DRIVE_TIMEOUT_S:
            return self._halt("Stopped: lost contact with the remote")
        v, w = self.vw
        self.heading = (self.heading + w * self.TURN_DPS * dt * self.speedup) % 360
        step = v * self._ms("hand") * dt * (0.5 if v < 0 else 1)
        if not step:
            return
        a, h = self.k.xy(self.pos), math.radians(self.heading)
        nxt = self.k.latlon((a[0] + math.sin(h) * step, a[1] + math.cos(h) * step))
        ok, why = self.k.check(nxt)
        if not ok and self.k.check(self.pos)[0]:  # already in keep-out ground: let it drive out
            return self._halt(f"Stopped: {why} ahead")
        self.pos = nxt
        self.battery = max(0.0, self.battery - 0.0015 * dt * self.speedup)
