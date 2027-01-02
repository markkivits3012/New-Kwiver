#!/usr/bin/env python3
"""Test server/steer.py (drive to a point) against a simulated cart, on a PC.

    python motor/sim/test_steer.py            # about half a minute
    python motor/sim/test_steer.py --plot runs.png   # also draws some runs (matplotlib)

The simulated cart is meant to be worse than the real one: GPS that wanders 1-2 m and
jitters (1 fix a second), wheels that slip, a compass a few degrees off that only
reads standing still, motors that take a moment to speed up and coast after a stop,
and a wheel spacing that isn't quite what steer.py thinks.
"""
import argparse
import math
import os
import random
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "server"))
import steer  # noqa: E402

LAT, LON = 41.2885, -73.2497       # Tashua's first tee
MM_PULSE = 20.25 * 25.4 / 15       # the real wheel: 34.3 mm a hall pulse


class Cart:
    def __init__(self, rnd, heading=0.0, slip=(1.0, 1.0), track=0.52, compass_bias=3.0,
                 gps_wander=1.5, gps_jitter=0.4, acc=2.0):
        self.r = rnd
        self.x = self.y = 0.0
        self.h = math.radians(heading)
        self.v = [0.0, 0.0]            # wheel surface speeds, m/s
        self.turned = [0.0, 0.0]       # wheel distance, m (what the hall pulses see)
        self.slip, self.track, self.cbias = slip, track, compass_bias
        self.wander, self.jitter, self.acc = gps_wander, gps_jitter, acc
        self.bias = [rnd.gauss(0, gps_wander), rnd.gauss(0, gps_wander)]
        self.still = 0.0
        self.fix = None
        self.gps_on, self.gps_jump = True, None
        self.stuck = False
        self.local = steer.Local(LAT, LON)
        self.path = [(0.0, 0.0)]
        self.fixes = []

    def step(self, dt, left_mph, right_mph, t):
        for i, goal in enumerate((left_mph, right_mph)):
            goal *= steer.MPS_PER_MPH
            tau = 0.12 if goal == 0 else 0.3           # brakes bite faster than it speeds up
            self.v[i] += (goal - self.v[i]) * min(1, dt / tau)
            self.turned[i] += self.v[i] * dt
        g = [0.0, 0.0] if self.stuck else [self.v[i] * self.slip[i] for i in range(2)]
        ds, dh = (g[0] + g[1]) / 2 * dt, (g[0] - g[1]) / self.track * dt
        self.x += ds * math.sin(self.h + dh / 2)
        self.y += ds * math.cos(self.h + dh / 2)
        self.h += dh
        self.path.append((self.x, self.y))
        self.vmax = max(getattr(self, "vmax", 0.0), *map(abs, self.v))
        self.still = self.still + dt if max(map(abs, self.v)) < 0.02 else 0.0
        # GPS: a slowly wandering error plus jitter, one fix a second
        k = dt / 30
        for i in range(2):
            self.bias[i] += -self.bias[i] * k + self.r.gauss(0, self.wander * math.sqrt(2 * k))
        if self.gps_on and (self.fix is None or t - self.fix["t"] >= 1.0):
            ex = self.bias[0] + self.r.gauss(0, self.jitter)
            ey = self.bias[1] + self.r.gauss(0, self.jitter)
            if self.gps_jump:
                ex, ey = ex + self.gps_jump, ey
            lat, lon = self.local.latlon(self.x + ex, self.y + ey)
            self.fix = {"lat": lat, "lon": lon, "acc": self.acc, "t": t}
            self.fixes.append((self.x + ex, self.y + ey))

    def odo(self):
        # what the S3 sends: whole pulses, in mm
        return tuple(round(round(d * 1000 / MM_PULSE) * MM_PULSE) / 1000 for d in self.turned)

    def compass(self):
        # as motorlink gives it: only standing still for a second
        if self.still < 1.0:
            return None
        return (math.degrees(self.h) + self.cbias + self.r.gauss(0, 1.0)) % 360


def run(goal_xy, seed=0, secs=120, top=1.5, events=None, **cart):
    rnd = random.Random(seed)
    c = Cart(rnd, **cart)
    c.still = 2.0                         # parked before it was asked
    s = steer.Steer(c.local.latlon(*goal_xy), top_mph=top)
    t, dt, cmd = 0.0, 0.02, (0.0, 0.0)
    for n in range(int(secs / dt)):
        t = n * dt
        for at, f in (events or {}).items():
            if abs(t - at) < dt / 2:
                f(c)
        if n % 5 == 0:                    # the Pi's 10 Hz
            cmd = s.tick(t, c.fix if c.gps_on else c.fix, c.odo(), c.compass())
            if s.state in ("arrived", "stopped"):
                break
        c.step(dt, *cmd, t)
    for _ in range(int(2 / dt)):          # coast to a stop
        c.step(dt, 0, 0, t)
    miss = math.hypot(goal_xy[0] - c.x, goal_xy[1] - c.y)
    return {"state": s.state, "msg": s.msg, "miss": miss, "t": t, "cart": c, "goal": goal_xy, "steer": s}


FAILS = []


def ok(name, cond, got=""):
    print(f"{'ok  ' if cond else 'FAIL'} {name} {got}")
    if not cond:
        FAILS.append(name)


def many(name, goal, n=40, miss=6.0, **kw):
    """Arrives every time, thinks it's within PASSED_M, and really is within `miss` (the
    GPS error in the simulation decides most of that: 1.5 m wander, as the real one)."""
    rs = [run(goal, seed=i, **kw) for i in range(n)]
    arrived = [r for r in rs if r["state"] == "arrived"]
    if len(arrived) < n:
        ok(f"{name}: arrives {len(arrived)}/{n}", False,
           [r["msg"] for r in rs if r["state"] != "arrived"][:3])
        return rs
    m = sorted(r["miss"] for r in rs)
    ok(f"{name}: arrives {n}/{n}, within {miss} m", m[-1] <= miss,
       f"(median {statistics.median(m):.1f}, worst {m[-1]:.1f} m; slowest {max(r['t'] for r in rs):.0f} s)")
    return rs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plot", help="draw some runs into this PNG")
    a = ap.parse_args()
    show = []

    print("-- arriving")
    show += many("straight ahead 40 m", (0, 40))[:1]
    show += many("behind it, 30 m (turns first)", (0, -30))[:1]
    show += many("to its left, 25 m", (-25, 0))[:1]
    many("close, 5 m ahead", (0, 5))
    many("far, 150 m at an angle", (100, 110), secs=400)
    # one seed has the GPS 3.8 m off as it stops, plus the up-to-3 m PASSED_M: 7 m
    show += many("left wheel slips 3%", (20, 35), slip=(0.97, 1.0), miss=7.5)[:1]
    many("right wheel slips 5%", (-15, 45), slip=(1.0, 0.95))
    show += many("compass 20 deg off", (30, 30), compass_bias=20)[:1]
    many("wheel spacing 15% wider than steer.py thinks", (-20, 30), track=steer.TRACK_M * 1.15)
    many("wheel spacing 15% narrower", (-20, 30), track=steer.TRACK_M * 0.85)
    many("faster: 3 mph", (10, 60), top=3.0)
    many("GPS wanders 3 m", (15, 40), gps_wander=3.0, miss=13)

    print("-- stopping instead")
    def off(c): c.gps_on = False
    r = run((0, 60), events={15: off})
    ok("GPS lost on the way: stops", r["state"] == "stopped" and "Lost the GPS" in r["msg"], r["msg"])
    ok("... within 3 s of the last fix", r["t"] < 15 + steer.FIX_STALE_S + 1.1, f"{r['t']:.1f} s")
    def jump(c): c.gps_jump = 15
    r = run((0, 60), events={15: jump})
    ok("GPS jumps 15 m: stops", r["state"] == "stopped" and "jumped" in r["msg"], r["msg"])
    def stick(c): c.stuck = True
    r = run((0, 60), events={12: stick})
    ok("stuck (wheels turn, cart doesn't): stops", r["state"] == "stopped", r["msg"])
    r = run((0, 40), acc=8.0)
    ok("GPS too rough to start: stays put", r["state"] == "stopped" and r["cart"].path[-1] == (0.0, 0.0), r["msg"])
    rnd = random.Random(1)
    c0 = Cart(rnd)
    s = steer.Steer(c0.local.latlon(0, 40))
    for n in range(100):
        cmd = s.tick(n * 0.1, c0.fix, c0.odo(), None)
        c0.step(0.1, *cmd, n * 0.1)
        if s.state == "stopped":
            break
    ok("no compass heading: never moves", s.state == "stopped" and "compass" in s.msg
       and c0.path[-1] == (0.0, 0.0), s.msg)
    s = steer.Steer((LAT + 0.001, LON))
    for n in range(100):
        cmd = s.tick(n * 0.1, None, (0.0, 0.0), 90.0)
        if s.state == "stopped" or cmd != (0.0, 0.0):
            break
    ok("no GPS at all: never moves", s.state == "stopped" and cmd == (0.0, 0.0), s.msg)
    def detour(c): c.slip = (1.0, 0.5)   # one wheel nearly free: it circles
    r = run((0, 80), events={5: detour}, secs=300)
    ok("a wheel nearly spinning free: stops, doesn't wander off",
       r["state"] == "stopped" or (r["state"] == "arrived" and r["miss"] < 4), r["msg"])
    fastest = max(run(g, seed=i, top=1.5)["cart"].vmax for i, g in enumerate([(0, 40), (-25, 0), (30, 30)]))

    print("-- speeds")
    ok("no wheel ever faster than the setting (1.5 mph)", fastest / steer.MPS_PER_MPH <= 1.5 + 0.01,
       f"{fastest / steer.MPS_PER_MPH:.2f} mph")

    if a.plot:
        plot(show, a.plot)
    print("FAILED" if FAILS else "all passed")
    sys.exit(1 if FAILS else 0)


def plot(runs, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    names = ["40 m ahead", "30 m behind", "25 m left", "left wheel slips 3%", "compass 20 deg off"]
    fig, axs = plt.subplots(1, len(runs), figsize=(3.6 * len(runs), 4.2))
    for ax, r, name in zip(axs, runs, names):
        c, (gx, gy) = r["cart"], r["goal"]
        fx, fy = zip(*c.fixes)
        ax.scatter(fx, fy, s=6, color="#9aa5b1", label="GPS fixes")
        px, py = zip(*c.path)
        ax.plot(px, py, color="#2f6fdb", lw=2, label="where the cart went")
        ax.add_patch(plt.Circle((gx, gy), steer.ARRIVE_M, color="#e8590c", fill=False, lw=1.5))
        ax.plot([gx], [gy], marker="+", color="#e8590c", ms=12, mew=2, label="goal")
        ax.plot([0], [0], marker="o", color="#2f6fdb", ms=6)
        ax.set_title(f"{name}\nends {r['miss']:.1f} m from the goal, {r['t']:.0f} s", fontsize=10)
        xs = [p[0] for p in c.path] + [gx, 0]
        ys = [p[1] for p in c.path] + [gy, 0]
        cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
        half = max(max(xs) - min(xs), max(ys) - min(ys)) / 2 + 4
        ax.set_xlim(cx - half, cx + half)
        ax.set_ylim(cy - half, cy + half)
        ax.set_aspect("equal")
        ax.grid(alpha=0.3)
        ax.set_xlabel("m east")
    axs[0].set_ylabel("m north")
    axs[0].legend(fontsize=8, loc="upper left")
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    print(f"plot: {path}")


if __name__ == "__main__":
    main()
