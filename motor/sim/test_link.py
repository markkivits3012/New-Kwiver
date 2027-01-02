#!/usr/bin/env python3
"""Test the Pi's link to the motor controller on a PC: the real src/main.cpp, built
with a stand-in Arduino.h, against the real server/motorlink.py and TrolleyGate.

    python motor/sim/test_link.py        # takes about a minute

Needs zig:  python -m pip install ziglang
"""
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "server"))
import motorlink  # noqa: E402
from trolley import TrolleyGate  # noqa: E402

MAIN = r'''
#include "../src/main.cpp"
int pins[64], pwm[4];
float batteryV = -1;
bool pulledDown = false;
Port Serial, Serial1;

// Wheels that turn: pulses follow the power as measured on the bench, times a load factor
// (1 = as measured, less = harder to turn, 0 = no pulses at all). stick: percent of power
// a standing wheel needs before it moves (grass, turning on the spot); moving, it loses
// 40% of that to the ground.
float load[2] = {1, 1};
float stick = 0;
void turnWheels() {
  static float speed[2], part[2];
  static uint32_t last = micros();
  uint32_t now = micros();
  float dt = (now - last) / 1e6f;
  last = now;
  for (int i = 0; i < 2; i++) {
    bool braked = !pins[motors[i].brake];
    float pct = pwm[i] / 10.23f;
    if (speed[i] < 0.5f && pct < stick) pct = 0;           // not enough to get it going
    else pct = pct > stick * 0.4f ? pct - stick * 0.4f : 0;
    float goal = braked ? 0 : pct * PPS_PER_PCT * load[i];
    speed[i] += (goal - speed[i]) * min(1.0f, dt / (braked ? 0.03f : 0.15f));
    part[i] += speed[i] * dt;
    if (part[i] >= 1) part[i] -= 1, pulses[i] = pulses[i] + 1, pulseUs[i] = now - part[i] / speed[i] * 1e6f;
  }
}

int main(int argc, char **argv) {
  for (int i = 0; i < 2 && i + 1 < argc; i++) load[i] = atof(argv[i + 1]);
  if (argc > 3) batteryV = atof(argv[3]);
  if (argc > 4) stick = atof(argv[4]);
#ifdef _WIN32
  timeBeginPeriod(1);  // or a 1 ms sleep takes 16
  _setmode(0, _O_BINARY), _setmode(1, _O_BINARY);
#endif
  Serial.out = stderr, Serial1.out = stdout;
  std::thread([] {
    char c;
    while (fread(&c, 1, 1, stdin) == 1) Serial1.ring[Serial1.head % sizeof Serial1.ring] = c, Serial1.head++;
    exit(0);
  }).detach();
  setup();
  for (uint32_t last = 0;; delay(1)) {
    turnWheels();
    loop();
    if (millis() - last >= 20) last = millis(), fprintf(stderr, "PINS %d %d %d %d %d %d\n",
        pwm[0], pins[5], pins[6], pwm[1], pins[2], pins[42]), fflush(stderr);
  }
}
'''


class S3:
    """The firmware, running."""
    def __init__(self, exe, *load):
        self.p = subprocess.Popen([exe, *map(str, load)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, bufsize=0)
        self.pins, self.said, self.pct = [0] * 6, [], [0]   # pct: the most power a wheel got
        threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self):
        for line in self.p.stderr:
            if line.startswith(b"PINS"):
                self.pins = [int(x) for x in line.split()[1:]]
                self.pct.append(max(self.pins[0], self.pins[3]) / 10.23)
            else:
                self.said.append(line.decode().strip())

    def raw(self, b):
        self.p.stdin.write(b)

    # what the pins mean to a wheel: S3 high on DIR = forward, high on BRAKE = released
    def wheel(self, i):
        pwm, fwd, off = self.pins[3 * i:3 * i + 3]
        return "braked" if not off else (1 if fwd else -1) * round(pwm / 10.23)


bad = 0


def ok(name, cond, got=""):
    global bad
    bad += not cond
    print("ok  " if cond else "FAIL", name, got)


def until(f, secs):
    t = time.time()
    while time.time() - t < secs:
        if f():
            return round(time.time() - t, 2)
        time.sleep(0.01)
    return None


def main():
    tmp = tempfile.mkdtemp()
    cpp, exe = os.path.join(HERE, ".test_main.cpp"), os.path.join(tmp, "fw.exe")
    with open(cpp, "w") as f:
        f.write(MAIN)
    try:
        r = subprocess.run([sys.executable, "-m", "ziglang", "c++", "-std=c++17", "-O1", "-w", "-DESP32", cpp,
                            "-o", exe, "-I", os.path.join(HERE, "arduino")]
                           + (["-lwinmm"] if os.name == "nt" else []))
    finally:
        os.remove(cpp)
    if r.returncode:
        sys.exit("didn't compile")

    s3 = S3(exe)
    ends = {"s3": s3}

    # ---- the firmware alone: what it must refuse
    good = motorlink.frame("V 75 75")
    for name, line in {"no checksum": b"$V 75 75\n", "wrong checksum": good.replace(b"75 75", b"75 95"),
                       "too fast": motorlink.frame("V 401 0"), "old percent message": motorlink.frame("D 50 50"), "junk after": motorlink.frame("V 75 75 1"),
                       "cut short": good[:-4] + b"\n", "too long": b"$" + b"D" * 90 + b"\n",
                       "bench command": b"F 20\n"}.items():
        s3.raw(line)
        time.sleep(0.12)
        ok(f"refuses: {name}", s3.wheel(0) == s3.wheel(1) == "braked")
    s3.raw(b"\x00\xff$$V 1" + good)
    time.sleep(0.45)
    # 0.75 mph: the first guess 12%, a little more until the wheel has turned (start boost)
    ok("takes a good line after noise", s3.wheel(0) == s3.wheel(1) and 12 <= s3.wheel(0) <= 16, s3.pins)
    t = until(lambda: s3.wheel(0) == s3.wheel(1) == "braked", 3)
    ok("Pi goes silent: slows and brakes by itself", t and t < 0.8, f"{t} s more")

    # ---- with the Pi's code on the other end; a pipe instead of the UART
    motorlink.find_bridge = lambda p: p
    motorlink.open_serial = lambda p: os.dup(ends["s3"].p.stdin.fileno())

    def read_lines(fd, quiet):
        q, s = queue.Queue(), ends["s3"]
        threading.Thread(target=lambda: [q.put(x) for x in s.p.stdout] + [q.put(b"")], daemon=True).start()
        while True:
            try:
                x = q.get(timeout=quiet)
            except queue.Empty:
                x = None
            if x == b"":
                return
            yield x and x.rstrip(b"\n")
    motorlink.read_lines = read_lines

    top = {"hand": 1.5}
    m = motorlink.MotorTrolley(lambda: None, speeds=lambda: top)
    g = TrolleyGate(m, None, None, tmp, lambda: None)
    st = lambda: g.status()["state"]  # noqa: E731
    ok("hears the controller", until(lambda: st() == "idle", 3) is not None, g.status()["msg"])

    def push(v, w, secs):
        for _ in range(round(secs / 0.2)):
            g.drive(v, w)
            time.sleep(0.2)

    both = lambda: (s3.wheel(0), s3.wheel(1))  # noqa: E731
    mph = lambda: g.status()["mph"]  # noqa: E731

    def near(l, r, tol=0.12):   # measured speeds; they have no sign, the power does
        return all(abs(a - b) <= tol for a, b in zip(mph(), (l, r)))

    push(1, 0, 3)
    ok("full forward: 1.5 mph", near(1.5, 1.5) and min(both()) > 0 and st() == "manual", (mph(), both()))
    g.drive(0, 0), g.drive(0, 0)
    t = until(lambda: both() == ("braked", "braked"), 2)
    ok("let go: slows, then brakes", t and 0.2 < t < 0.9 and st() == "idle", f"{t} s")
    push(-1, 0, 3)
    ok("back, at half speed", near(0.75, 0.75) and max(both()) < 0, (mph(), both()))
    g.drive(0, 0), time.sleep(0.8)
    push(0, 1, 3)
    ok("stick right: turns right on the spot", near(0.6, 0.6) and both()[0] > 0 > both()[1], (mph(), both()))
    g.drive(0, 0), time.sleep(0.8)
    push(0, 0.3, 3)
    ok("a little right: slowest speed, not dead", near(0.3, 0.3) and both()[0] > 0 > both()[1], (mph(), both()))
    g.drive(0, 0), time.sleep(0.8)
    push(0.05, 0, 1)
    ok("hardly pushed: stays braked", both() == ("braked", "braked"), both())
    g.drive(0, 0), time.sleep(0.8)
    push(1, -0.5, 3)
    ok("forward and left: right wheel faster", near(1.0, 1.5) and min(both()) > 0, (mph(), both()))

    g.drive(0, 0), time.sleep(0.8)

    top["hand"] = 0.5
    push(1, 0, 3)
    ok("Settings at 0.5: full stick is 0.5 mph", near(0.5, 0.5), (mph(), both()))
    top["hand"] = 4.0
    push(1, 0, 5)
    ok("raised to 4 while driving: 4 mph", near(4, 4, 0.25), (mph(), both()))
    g.drive(0, 0)
    t = until(lambda: both() == ("braked", "braked"), 4)
    ok("let go at 4 mph: slows, then brakes", t and t < 2, f"{t} s")
    time.sleep(0.5), push(0, 1, 3)
    ok("at 4, turning on the spot is no faster", near(0.6, 0.6), (mph(), both()))
    g.drive(0, 0), time.sleep(0.8)
    push(1, 0, 4)
    g.command({"cmd": "stop"}, by="remote")
    t = until(lambda: both() == ("braked", "braked"), 1)
    ok("STOP at 4 mph brakes at once", t is not None and t < 0.15, f"{t} s")
    g.drive(0, 0), time.sleep(0.8)
    top["hand"] = 1.5

    push(1, 0, 0.6)
    g.command({"cmd": "stop"}, by="remote")
    t = until(lambda: both() == ("braked", "braked"), 1)
    ok("STOP brakes at once", t is not None and t < 0.15, f"{t} s")
    push(1, 0, 1)
    ok("still pushed after STOP: stays braked", both() == ("braked", "braked") and st() == "stopped")
    g.drive(0, 0)
    push(1, 0, 1)
    ok("let go and pushed again: drives", min(both()) > 0, both())
    t = until(lambda: both() == ("braked", "braked"), 3)
    ok("remote goes silent: stops", t and t < 1.5 and "remote" in g.status()["msg"], f"{t} s, {g.status()['msg']}")

    # how far each wheel went: P lines, + forward
    odo = lambda: g.status()["odo"]  # noqa: E731
    time.sleep(1)
    o0 = odo()
    ok("wheel distances arrive", o0 is not None, g.status())
    push(1, 0, 3), g.drive(0, 0), time.sleep(1.5)
    o1 = odo()
    d = (o1[0] - o0[0], o1[1] - o0[1])
    ok("forward 3 s at 1.5 mph: both wheels about 1.5-2 m on", all(1.2 < x < 2.3 for x in d)
       and abs(d[0] - d[1]) < 0.1, d)
    push(-1, 0, 3), g.drive(0, 0), time.sleep(1.5)
    o2 = odo()
    d = (o2[0] - o1[0], o2[1] - o1[1])
    ok("back 3 s at half speed: both wheels about 0.6-1 m back", all(-1.2 < x < -0.5 for x in d), d)
    push(0, 1, 3), g.drive(0, 0), time.sleep(1.5)
    o3 = odo()
    d = (o3[0] - o2[0], o3[1] - o2[1])
    ok("turning right on the spot: left on, right back, the same", d[0] > 0.5 and d[1] < -0.5
       and abs(d[0] + d[1]) < 0.1, d)
    time.sleep(1)
    ok("standing still: no change", odo() == o3, (odo(), o3))

    for cmd in ({"cmd": "goto", "target": "next_tee", "hole": 1}, {"cmd": "check", "lat": 41, "lon": -73},
                {"cmd": "ask", "lat": 41, "lon": -73}):
        ok(f"refuses to drive itself: {cmd['cmd']}", g.command(cmd)[0] is False, g.command(cmd)[1])

    # a report with a fault stops the Pi's side until the stick is let go
    push(1, 0, 0.4)
    m._got(motorlink.frame("M 1 5 5 0.00 0.00 99999999 1").strip())
    push(1, 0, 0.6)
    ok("fault: stopped until let go", st() == "stopped" and both() == ("braked", "braked"), g.status()["msg"])
    g.drive(0, 0)

    push(1, 0, 0.6)          # the controller dies mid-drive, then comes back
    s3.p.kill()
    push(1, 0, 1.4)
    ok("controller gone: no contact", st() == "none", g.status()["msg"])
    ends["s3"] = s3 = S3(exe)
    ok("comes back", until(lambda: st() != "none", 5) is not None, g.status()["msg"])

    def swap(*load):         # the same cart, with wheels that turn less easily
        ends["s3"].p.kill()
        until(lambda: st() == "none", 3)
        ends["s3"] = S3(exe, *load)
        until(lambda: st() != "none", 5)
        g.drive(0, 0), time.sleep(0.3)
        return ends["s3"]

    s3 = swap(1, 0.7)
    push(0.5, 0, 6)
    ok("right wheel harder to turn: same speed", near(0.75, 0.75) and both()[0] < both()[1], (mph(), both()))
    g.drive(0, 0)
    s3 = swap(1, 0)
    push(1, 0, 4)
    ok("right hall wire off: both stop", both() == ("braked", "braked") and "turning" in g.status()["msg"],
       g.status()["msg"])
    ok("... and the monitor says why", any("no pulses from the right" in x for x in s3.said))

    batt = lambda: (g.status()["battery"], g.status()["volts"])  # noqa: E731
    ok("battery pin not connected: no reading", batt() == (None, None), batt())
    s3 = swap(1, 1, 38.2)
    ok("battery at 38.2 V: 50%", until(lambda: batt()[1] == 38.2, 3) is not None, batt())
    pct = batt()[0]
    ok("... give or take 1", abs(pct - 50) <= 1, pct)
    push(1, 0, 3)
    ok("... and it still drives", near(1.5, 1.5), mph())
    m._got(motorlink.frame("B 3500").strip())
    ok("dips under load: volts show it, the percent doesn't move", batt() == (pct, 35.0), batt())

    # on grass: a standing wheel needs 25% before it moves (Jan 2: 0.6 mph only buzzed)
    s3 = swap(1, 1, -1, 25)
    push(0, 1, 4)
    ok("grass, turning on the spot at 0.6 mph: both wheels get going", near(0.6, 0.6, 0.25)
       and g.status()["state"] == "manual", (mph(), g.status()["msg"]))
    g.drive(0, 0), time.sleep(1.5)
    g.drive(0.2, 0), time.sleep(0.3)
    push(0.2, 0, 4)
    ok("grass, creeping forward at 0.3 mph: gets going, holds it", near(0.3, 0.3, 0.15)
       and "turning" not in g.status()["msg"], (mph(), g.status()["msg"]))
    g.drive(0, 0), time.sleep(1.5)
    s3 = swap(1, 0, -1, 0)
    push(0, 1, 5)
    t0 = max(s3.pct)
    ok("hall wire off: stops within 3 s, never over the start cap", "turning" in g.status()["msg"]
       and t0 <= 36, (t0, g.status()["msg"]))
    g.drive(0, 0)
    s3 = swap(1, 1, 0)
    time.sleep(3)
    ok("battery switched off: no reading, not 0%", batt() == (None, None), batt())
    s3 = swap(1, 1, 42)
    ok("full one fitted: 100% at once", until(lambda: batt() == (100, 42.0), 3) is not None, batt())
    time.sleep(1.1)
    m.moved_at, m.rested = 0, 36.8
    ok("swapped without a gap: the percent jumps up too", until(lambda: batt()[0] == 100, 2) is not None, batt())
    curve = [motorlink.percent(v / 10) for v in range(280, 430)]
    ok("percent only goes up with the volts, 0 to 100", curve == sorted(curve) and curve[0] == 0 and curve[-1] == 100)
    print("FAILED" if bad else "all passed")
    s3.p.kill()
    sys.stdout.flush()
    os._exit(bad > 0)


main()
