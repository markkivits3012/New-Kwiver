"""Drive to a point: where the cart is and which way it faces, and the wheel speeds
that take it to a goal. Pure logic, no I/O: the caller (the motor link) feeds it the
GPS fix, the wheels' distances and the compass ten times a second and sends the
speeds it returns (every call with the same clock: now, fix["t"]). Tested against a simulated cart in motor/sim/test_steer.py.

Where it is (Pose): the wheels' distances move it between GPS fixes (smooth but they
drift, more so when a wheel slips); each fix pulls it a little toward the GPS (right
on average, but jumps a metre or two). Which way it faces: the compass, read only
standing still (the motors swing it); then the wheels, turned to fit the GPS path
of the last few metres (see Pose).

What it does (Steer): face the goal turning in a tight forward arc, drive toward it steering as
it goes, stop within ARRIVE_M of it (or within PASSED_M, once past it
or no longer getting closer). It stops and says why instead if the GPS is
lost, poor or jumps, if the cart isn't getting closer, or if it drives much further
than the goal is. It sees no obstacles: someone must be watching, STOP in hand.
"""
import math

TRACK_M = 0.50          # tyre centre to tyre centre: the test rig (Jan 2); re-measure on the real cart
TICK_S = 0.1

ARRIVE_M = 1.0          # close enough by its own estimate (the GPS itself is +-2-3 m)
PASSED_M = 3.0          # this close and gone past, or no closer for NEAR_STALL_S: call it there
NEAR_STALL_S = 4.0      # (close up, the GPS moving the estimate keeps it circling)
FACE_DEG = 12           # facing the goal this well: drive
REFACE_DEG = 50         # this far off while driving: stop and turn again
ARC_INNER_MPH = 0.4     # turning: the outer wheel at the top speed, the inner one at this,
                        # both forward: a tight arc (about 0.6 m radius). Not on the spot:
                        # the tyres scrub sideways, and on grass the wheels wouldn't start (Jan 2)
SLOW_M = 6.0            # start slowing this far from the goal
MIN_MPH = 0.4
STEER_GAIN = 1.2        # turn rate (rad/s) per radian of heading error
MAX_TURN_RADS = 0.5     # while driving

FIX_STALE_S = 2.0       # no fix this long: stop
MAX_ACC_M = 5.0         # GPS worse than this: don't start, or stop
JUMP_M = 8.0            # a fix this far from where the wheels say: stop
NO_PROGRESS_S = 12.0    # not closer by PROGRESS_M in this long: stop
PROGRESS_M = 1.0
DETOUR = 1.5            # driven more than this x the straight distance + 10 m: stop
SETTLE_S = 1.5          # after turning: still this long before the compass is read
TURN_TRIES = 4

GPS_PULL = 0.15         # each fix moves the position this share of the way to it
TRACK_MIN_M = 4.0       # wheels' path laid over the GPS path over this far: the heading
TRACK_PULL = 0.5        # share of the way to it at each fix
M_PER_DEG = 111320.0
MPS_PER_MPH = 0.44704


def wrap(a):
    """An angle in radians into -pi..pi."""
    return (a + math.pi) % (2 * math.pi) - math.pi


class Local:
    """Metres east (x) and north (y) of a point: flat is fine over a golf hole."""

    def __init__(self, lat, lon):
        self.lat, self.lon, self.k = lat, lon, math.cos(math.radians(lat))

    def xy(self, lat, lon):
        return (lon - self.lon) * M_PER_DEG * self.k, (lat - self.lat) * M_PER_DEG

    def latlon(self, x, y):
        return self.lat + y / M_PER_DEG, self.lon + x / (M_PER_DEG * self.k)


class Pose:
    """Position (x, y metres) and heading (h, radians clockwise from north).

    The wheels keep their own path (oh: their heading since the start), smooth but
    turning slowly away from the truth (slip, uneven tyres, the wheel spacing). The
    world heading is that plus an offset, found by laying the wheels' path over the
    GPS path of the last few metres: the angle between the two chords. The compass,
    standing still, sets the offset outright."""

    def __init__(self, track=TRACK_M):
        self.track = track
        self.x = self.y = None
        self.oh = 0.0              # the wheels' own heading
        self.ox = self.oy = 0.0    # and position, in their own frame
        self.off = None            # world heading - oh
        self.odo = None
        self.fix_t = None
        self.marks = []            # (wheels' distance so far, ox, oy, gps x, gps y) at each fix
        self.dist = 0.0

    @property
    def h(self):
        return None if self.off is None else wrap(self.oh + self.off)

    def ready(self):
        return self.x is not None and self.off is not None

    def wheels(self, odo):
        """Move by what the wheels went since last time."""
        if odo is None:
            return
        if self.odo is None:
            self.odo = odo
            return
        dl, dr = odo[0] - self.odo[0], odo[1] - self.odo[1]
        self.odo = odo
        if abs(dl) > 5 or abs(dr) > 5:     # the S3 restarted: its totals began again
            return
        ds, dh = (dl + dr) / 2, (dl - dr) / self.track    # left faster = turning right
        mid = self.oh + dh / 2
        self.ox += ds * math.sin(mid)
        self.oy += ds * math.cos(mid)
        self.oh = wrap(self.oh + dh)
        self.dist += abs(ds)
        if self.x is not None and self.off is not None:
            w = mid + self.off
            self.x += ds * math.sin(w)
            self.y += ds * math.cos(w)

    def gps(self, x, y, t):
        """A new fix. Returns how far it was from where the wheels put the cart."""
        self.fix_t = t
        if self.x is None:
            self.x, self.y = x, y
            return 0.0
        off = math.hypot(x - self.x, y - self.y)
        self.x += (x - self.x) * GPS_PULL
        self.y += (y - self.y) * GPS_PULL
        self._lay(x, y)
        return off

    def _lay(self, x, y):
        self.marks.append((self.dist, self.ox, self.oy, x, y))
        while len(self.marks) > 2 and self.dist - self.marks[1][0] >= TRACK_MIN_M:
            self.marks.pop(0)              # the window: the last TRACK_MIN_M or a little more
        d0, ox, oy, gx, gy = self.marks[0]
        if self.off is None or self.dist - d0 < TRACK_MIN_M:
            return
        wx, wy, gdx, gdy = self.ox - ox, self.oy - oy, x - gx, y - gy
        if math.hypot(wx, wy) < TRACK_MIN_M * 0.7 or math.hypot(gdx, gdy) < TRACK_MIN_M * 0.5:
            return                          # turned on the spot, or the GPS hardly moved
        est = wrap(math.atan2(gdx, gdy) - math.atan2(wx, wy))
        self.off = wrap(self.off + wrap(est - self.off) * TRACK_PULL)

    def compass(self, deg):
        """Standing still: the compass says which way it faces."""
        self.off = wrap(math.radians(deg) - self.oh)
        self.marks = []


class Steer:
    """One drive to one goal. tick() every TICK_S returns (left mph, right mph); state
    and msg say what it's doing, and why it stopped."""

    def __init__(self, goal, top_mph=1.5, track=TRACK_M):
        self.goal_ll, self.top, self.track = goal, top_mph, track
        self.local = None
        self.pose = Pose(track)
        self.state, self.msg = "starting", "Getting ready"
        self.turn_left = 0.0       # radians still to turn (+ right)
        self.turn_odo = None
        self.tries = 0
        self.still_since = None
        self.best, self.best_t = None, None
        self.start_dist, self.driven, self.last_odo = None, 0.0, None
        self.t0 = None

    # ---- what the motor link calls ----
    def tick(self, now, fix, odo, compass):
        if self.state in ("arrived", "stopped"):
            return 0.0, 0.0
        if self.t0 is None:
            self.t0 = now
        why = self._update(now, fix, odo, compass)
        if why:
            return self._stop(why)
        p = self.pose
        if not p.ready():
            if self.still_since is None:
                self.still_since = now
            if now - self.t0 > SETTLE_S + 5:
                return self._stop("No heading from the compass" if p.x is not None else "No GPS")
            return 0.0, 0.0
        gx, gy = self.goal
        dist = math.hypot(gx - p.x, gy - p.y)
        if self.start_dist is None:
            self.start_dist, self.best, self.best_t = dist, dist, now
        err = wrap(math.atan2(gx - p.x, gy - p.y) - p.h)
        near = self.state == "driving" and dist < PASSED_M
        if dist < ARRIVE_M or (near and (abs(err) > math.pi / 2 or now - self.best_t > NEAR_STALL_S)):
            self.state, self.msg = "arrived", "Arrived"
            return 0.0, 0.0
        if self.state != "driving" or dist < self.best - PROGRESS_M:
            self.best, self.best_t = dist, now   # turning on the spot isn't "no progress"
        elif now - self.best_t > NO_PROGRESS_S:
            return self._stop("Not getting closer")
        if self.driven > self.start_dist * DETOUR + 10:
            return self._stop("Driven much further than the goal is")
        if self.state == "driving" and abs(math.degrees(err)) > REFACE_DEG:
            self.state, self.still_since = "settling", None
        if self.state in ("starting", "settling"):
            return self._settle(now, err, compass)
        if self.state == "turning":
            return self._turn(odo)
        return self._drive(dist, err)

    # ---- inside ----
    def _update(self, now, fix, odo, compass):
        p = self.pose
        if odo is not None:
            if self.last_odo is not None:
                self.driven += (abs(odo[0] - self.last_odo[0]) + abs(odo[1] - self.last_odo[1])) / 2
            self.last_odo = odo
        p.wheels(odo)
        if fix and fix.get("lat") is not None:
            if fix.get("acc") is not None and fix["acc"] > MAX_ACC_M:
                return f"GPS too rough (+-{fix['acc']:.0f} m)"
            if self.local is None:
                self.local = Local(fix["lat"], fix["lon"])
                self.goal = self.local.xy(*self.goal_ll)
            if fix["t"] != p.fix_t:
                off = p.gps(*self.local.xy(fix["lat"], fix["lon"]), fix["t"])
                if off > JUMP_M:
                    return "GPS position jumped"
        if p.fix_t is not None and now - p.fix_t > FIX_STALE_S:
            return "Lost the GPS"
        if compass is not None and self.state in ("starting", "settling") and self.still_since is not None \
                and now - self.still_since >= SETTLE_S:
            p.compass(compass)
        return None

    def _settle(self, now, err, compass):
        if self.still_since is None:
            self.still_since = now
            return 0.0, 0.0
        if now - self.still_since < SETTLE_S or compass is None:
            if now - self.still_since > SETTLE_S + 3:
                return self._stop("No heading from the compass")
            return 0.0, 0.0
        if abs(math.degrees(err)) <= FACE_DEG:
            self.state, self.msg = "driving", "Driving"
            self.pose.marks = []
            return self._drive(None, err)
        self.tries += 1
        if self.tries > TURN_TRIES:
            return self._stop("Couldn't face the goal")
        self.state, self.msg = "turning", "Turning to face the goal"
        self.turn_left, self.turn_odo = err, self.pose.odo
        return self._turn(self.pose.odo)

    def _turn(self, odo):
        if odo is not None and self.turn_odo is not None:
            dl, dr = odo[0] - self.turn_odo[0], odo[1] - self.turn_odo[1]
            turned = (dl - dr) / self.track
            left = self.turn_left - turned
            # the wheels coast a little after the stop: end just short
            if left * math.copysign(1, self.turn_left) < math.radians(4):
                self.state, self.still_since = "settling", None
                return 0.0, 0.0
        fast, slow = self.top, min(ARC_INNER_MPH, self.top)
        return (fast, slow) if self.turn_left > 0 else (slow, fast)

    def _drive(self, dist, err):
        v = self.top * MPS_PER_MPH
        if dist is not None and dist < SLOW_M:
            v = max(MIN_MPH * MPS_PER_MPH, v * dist / SLOW_M)
        w = max(-MAX_TURN_RADS, min(MAX_TURN_RADS, STEER_GAIN * err))
        left, right = v + w * self.track / 2, v - w * self.track / 2
        fast = max(abs(left), abs(right)) / MPS_PER_MPH
        k = self.top / fast if fast > self.top else 1.0   # neither wheel over the setting
        return left / MPS_PER_MPH * k, right / MPS_PER_MPH * k

    def _stop(self, why):
        self.state, self.msg = "stopped", f"Stopped: {why}"
        return 0.0, 0.0

    def where(self):
        """The cart's estimated lat, lon and heading (degrees), or None."""
        p = self.pose
        if not p.ready() or not self.local:
            return None
        return (*self.local.latlon(p.x, p.y), math.degrees(p.h) % 360)
