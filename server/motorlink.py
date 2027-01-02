"""The real cart's wheels: a trolley backend for TrolleyGate that talks to the
motor controller (motor/, an ESP32-S3) over a UART on the Pi's header
(/dev/golfmap-motor, set up by pi/gpio-serial.sh). The messages are in
motor/README.md ("The link to the Pi"); keep in step with motor/src/pilink.h.

Hand driving from the remote's joystick: the golfer steers by eye. Driving itself
to a spot (steer.py) only when switched on (pi/self-drive.sh, for field tests), at
SELF_MAX_MPH at most and SELF_MAX_GOAL_M away at most. It sees no obstacles: someone
walks beside it with STOP in hand.

Timers stop the wheels: here, DRIVE_TIMEOUT_S after the remote's last command (hand)
or the steering's (itself), BEAT_S after the screen's last heartbeat (itself); and in
the motor controller, 0.6 s after the last command from here.
"""
import binascii
import os
import re
import threading
import time

from remote import find_bridge, open_serial, read_lines
import steer

PORT = "/dev/golfmap-motor"
SEND_S = 0.1                # repeat a drive command this often
COPIES = 5                  # of a stop or a let-go: the line may garble one
DRIVE_TIMEOUT_S = 0.6       # the remote sends every 0.2 s while the stick is pushed
HEARD_S = 1.0               # it reports every 0.2 s: silent this long = no contact
FIX_STALE_S = 10.0
ODO_STALE_S = 1.0          # the S3 sends P every 0.2 s
REVERSE = 0.5               # of the top speed
TURN = 0.4                  # stick hard over: each wheel this much of it faster / slower
TURN_MPH = 0.6              # but never more: a high top speed mustn't make it spin
BATT_STALE_S = 3.0          # it sends the battery's volts every second
STILL_S = 1.0               # after moving: the compass is believed again this long after
REST_S = 3.0                # the voltage dips under load: only believed this long after moving
BATT_SMOOTH_S = 20.0
BATT_SWAP_V = 1.0           # up this much at rest: another battery, or charged
# 10 lithium-ion cells in a row at rest: volts -> percent. Nearly flat in the middle, so
# the percent is a guide, not a fuel gauge.
BATT_CURVE = ((30.0, 0), (34.5, 5), (36.8, 10), (37.4, 20), (37.7, 30), (37.9, 40), (38.2, 50),
              (38.7, 60), (39.2, 70), (39.8, 80), (40.6, 90), (41.8, 100))
FAULTS = {1: "a wheel isn't turning"}
SELF_MAX_MPH = 1.0          # driving itself: slower than Settings until it's proven
SELF_MAX_GOAL_M = 30.0
BEAT_S = 3.0                # driving itself: the screen's heartbeat (every second) must keep coming


def frame(text):
    """$<text>*<CRC-16, 4 hex digits>"""
    return f"${text}*{binascii.crc_hqx(text.encode('ascii'), 0xFFFF):04X}\n".encode("ascii")


def unframe(line):
    """-> the text, or None if it isn't whole and intact."""
    m = re.fullmatch(rb"\$([ -~]*)\*([0-9A-F]{4})", line.strip())
    if not m or binascii.crc_hqx(m[1], 0xFFFF) != int(m[2], 16):
        return None
    return m[1].decode("ascii")


def wheels(v, w, top):
    """Stick (v forward, w right, -1 to 1), top speed in mph -> left, right in 1/100 mph."""
    if v < 0:
        v *= REVERSE
    turn = w * min(TURN * top, TURN_MPH)
    left, right = v * top + turn, v * top - turn
    k = 100 / max(1, abs(left) / top, abs(right) / top)   # too fast for one wheel: slow both, same curve
    return round(left * k), round(right * k)


def percent(volts):
    if volts <= BATT_CURVE[0][0]:
        return 0
    for (v0, p0), (v1, p1) in zip(BATT_CURVE, BATT_CURVE[1:]):
        if volts <= v1:
            return round(p0 + (p1 - p0) * (volts - v0) / (v1 - v0))
    return 100


class MotorTrolley:
    max_goal_m = SELF_MAX_GOAL_M
    straight_only = True     # steer.py drives in a straight line: the gate checks the line

    def __init__(self, fix, port=PORT, speeds=lambda: {"hand": 1.5}, compass=None, self_drive=False):
        self.fix, self.port, self.speeds, self.compass = fix, port, speeds, compass
        self.self_drive = self_drive
        self.hand_only = not self_drive   # TrolleyGate refuses every go-to
        self.steer, self.goal, self.label, self.beat = None, None, None, 0.0
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.fd = None
        self.state, self.msg = "idle", "Ready"
        self.heard, self.report = 0.0, None   # when it last reported, and what
        self.odo, self.odo_at = None, 0.0     # metres each wheel went (+ forward) since the S3 started
        self.volts, self.volts_at = None, 0.0  # the battery now, dips and all
        self.rested, self.moved_at = None, 0.0 # ... and at rest, smoothed: for the percent
        self.want, self.last_drive = (0, 0), 0.0
        self.ending = []                       # stops and let-gos still to send
        for f in (self._read, self._write, self._steering):
            threading.Thread(target=f, daemon=True).start()

    # ---- what TrolleyGate calls ------------------------------------------------------
    def status(self):
        with self.lock:
            on = self._contact()
            batt = on and time.time() - self.volts_at < BATT_STALE_S
            fix = self.fix() or {}
            if time.time() - fix.get("t", 0) > FIX_STALE_S:
                fix = {}
            driving = self.state == "driving"
            return {"lat": fix.get("lat"), "lon": fix.get("lon"), "heading": self._heading(on),
                    "state": self.state if on else "none",
                    "msg": self.msg if on else "No contact with the motors",
                    "label": self.label if driving else None, "goal": self.goal if driving else None,
                    "path": [], "eta_s": None, "self": self.self_drive,
                    "battery": percent(self.rested) if batt else None,
                    "volts": round(self.volts, 1) if batt else None,
                    "mph": self.report["mph"] if on else None,
                    "odo": self.odo if on and time.time() - self.odo_at < ODO_STALE_S else None,
                    "hand": True, "mock": False, "t": time.time()}

    def _heading(self, on):
        """Which way the cart faces, from the compass, only while it stands still: the
        motors' current swings the compass tens of degrees (Jan 2, GPS 30 cm away).
        Lock held."""
        if not self.compass or not on:
            return None
        if (self.report or {}).get("moving") or time.time() - self.moved_at < STILL_S:
            return None
        return self.compass.heading()

    def goto(self, lat, lon, label, route=None):
        if not self.self_drive:
            return False, "The cart can't drive itself yet."
        top = min(self.speeds().get("self", SELF_MAX_MPH), SELF_MAX_MPH)
        with self.lock:
            if not self._contact():
                return False, "No contact with the motors."
            if self.state in ("manual", "driving"):
                return False, "The cart is moving. Stop it first."
            if self.odo is None or time.time() - self.odo_at > ODO_STALE_S:
                return False, "The motor controller sends no wheel distances: update its firmware."
            self.steer = steer.Steer((lat, lon), top_mph=top)
            self.goal, self.label = [lat, lon], label
            self.ending, self.want = [], (0, 0)
            self.state, self.msg = "driving", "Getting ready"
            self.beat = self.last_drive = time.time()
        self.wake.set()
        return True, f"Driving to {label} at {top:g} mph"

    def heartbeat(self):
        with self.lock:
            self.beat = time.time()

    def stop(self, why):
        with self.lock:
            self._end("S", "stopped", why)

    def _steering(self):
        """Driving itself: steer.py's speeds ten times a second, and its reasons to stop."""
        while True:
            time.sleep(steer.TICK_S)
            with self.lock:
                if self.state != "driving" or not self.steer:
                    continue
                now = time.time()
                if now - self.beat > BEAT_S:
                    self._end("S", "stopped", "Stopped: the screen went quiet")
                    continue
                odo = self.odo if now - self.odo_at < ODO_STALE_S else None
                if odo is None:
                    self._end("S", "stopped", "Stopped: no wheel distances from the motors")
                    continue
                fix = self.fix()
                l, r = self.steer.tick(now, fix, odo, self._heading(True))
                st = self.steer
                if st.state == "arrived":
                    self._end("V 0 0", "idle", "Arrived")
                elif st.state == "stopped":
                    self._end("S", "stopped", st.msg)
                else:
                    self.msg = st.msg
                    self.want, self.last_drive = (round(l * 100), round(r * 100)), now

    def drive(self, v, w):
        top = self.speeds()["hand"]      # Settings; read every time, so a change works at once
        with self.lock:
            if not (v or w):
                if self.state == "manual":
                    self._end("V 0 0", "idle", "Ready")
            elif self._contact():
                self.ending, self.steer = [], None   # the stick takes over from driving itself
                self.state, self.msg = "manual", "Driven from the remote"
                self.want, self.last_drive = wheels(v, w, top), time.time()
        self.wake.set()

    # ---- the link --------------------------------------------------------------------
    def _contact(self):
        return time.time() - self.heard < HEARD_S

    def _end(self, text, state, msg):
        """Stop moving (lock held): S brakes at once, V 0 0 slows down first."""
        self.want, self.ending = (0, 0), [text] * COPIES
        self.state, self.msg, self.steer = state, msg, None
        self.wake.set()

    def _next(self):
        """The line to send now, or None (lock held). Quiet at rest, so the motor
        controller can still be tried out from its own USB monitor."""
        if self.state in ("manual", "driving"):
            if not self._contact():
                self._end("S", "stopped", "Stopped: lost contact with the motors")
            elif time.time() - self.last_drive > DRIVE_TIMEOUT_S:
                self._end(*(("V 0 0", "stopped", "Stopped: lost contact with the remote") if self.state == "manual"
                            else ("S", "stopped", "Stopped: the steering went quiet")))
            else:
                return "V %d %d" % self.want
        return self.ending.pop() if self.ending else None

    def _write(self):
        while True:
            self.wake.wait(SEND_S)
            self.wake.clear()
            with self.lock:
                text = self._next()
                if text and self.fd is not None:
                    try:
                        os.write(self.fd, frame(text))
                    except OSError:
                        pass          # _read notices and opens it again
            time.sleep(0.02)          # at most 50 a second, however fast commands come

    def _read(self):
        while True:
            path, fd = find_bridge(self.port), None
            try:
                if path:
                    fd = open_serial(path)
                    with self.lock:
                        self.fd = fd
                    for line in read_lines(fd, HEARD_S):
                        if line:
                            self._got(line)
            except OSError:
                pass
            with self.lock:
                self.fd = None
            if fd is not None:
                os.close(fd)
            time.sleep(1)

    def _got(self, line):
        """A report: M <moving> <left %> <right %> <left mph> <right mph> <ms up> <fault>,
        the battery: B <1/100 V>, or how far the wheels went: P <left mm> <right mm>"""
        f = (unframe(line) or "").split()
        try:
            if len(f) == 2 and f[0] == "B":
                return self._battery(int(f[1]) / 100)
            if len(f) == 3 and f[0] == "P":
                with self.lock:
                    self.odo, self.odo_at = (int(f[1]) / 1000, int(f[2]) / 1000), time.time()
                return
            if len(f) != 8 or f[0] != "M":
                return
            r = {"moving": f[1] == "1", "pct": (int(f[2]), int(f[3])),
                 "mph": (float(f[4]), float(f[5])), "up": int(f[6]), "fault": int(f[7])}
        except ValueError:
            return
        with self.lock:
            old, self.report, self.heard = self.report, r, time.time()
            if r["moving"]:
                self.moved_at = self.heard
            if self.state not in ("manual", "driving"):
                return
            if old and r["up"] < old["up"]:
                self._end("S", "stopped", "Stopped: the motor controller restarted")
            elif r["fault"]:
                self._end("S", "stopped", f"Stopped: {FAULTS.get(r['fault'], 'motor fault')}")

    def _battery(self, volts):
        with self.lock:
            now = time.time()
            gap, self.volts, self.volts_at = now - self.volts_at, volts, now
            if self.rested is None or gap > BATT_STALE_S:
                self.rested = volts           # just started, or another battery
            elif now - self.moved_at > REST_S:
                diff = volts - self.rested
                self.rested += diff if diff > BATT_SWAP_V else diff * min(1, gap / BATT_SMOOTH_S)
