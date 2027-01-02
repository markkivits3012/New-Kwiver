"""The compass in the cart's GPS (Beitian BK-880), on the Pi's I2C (pins 3 and 5).

GPS gives a direction only while the cart moves; to set off toward a goal the
cart must know which way it faces standing still. Boards of the same name carry
different chips, so it finds out which: QMC5883L (0x0D), QMC5883P (0x2C),
IST8310 (0x0C-0x0F) or HMC5883L (0x1E).

On the Pi (I2C switched on by pi/gpio-serial.sh):
    python3 server/compass.py                 which chip, then live readings
    sudo python3 server/compass.py --calibrate   turn the cart two full circles (shows progress)
    sudo python3 server/compass.py --front 90    the cart's front faces 90 deg now

Calibration (in /var/lib/golf-map/compass.json) takes out the field of the
cart's own steel and magnets (offsets), the chip's uneven axes (scales), which
way it's mounted (sign) and where the cart's front is (front). The map server
reads it with Reader and picks up a new calibration by itself.

Standard library only: I2C through /dev/i2c-1 with ioctl.
"""
import argparse
import fcntl
import json
import math
import os
import sys
import threading
import time

BUS = "/dev/i2c-1"
I2C_SLAVE = 0x0703
CAL_FILE = "/var/lib/golf-map/compass.json"


class Bus:
    def __init__(self, path=BUS):
        self.fd = os.open(path, os.O_RDWR)

    def _at(self, addr):
        fcntl.ioctl(self.fd, I2C_SLAVE, addr)

    def read(self, addr, reg, n):
        self._at(addr)
        os.write(self.fd, bytes([reg]))
        return os.read(self.fd, n)

    def write(self, addr, reg, val):
        self._at(addr)
        os.write(self.fd, bytes([reg, val]))

    def close(self):
        os.close(self.fd)


def s16(lo, hi):
    v = lo | hi << 8
    return v - 65536 if v >= 32768 else v


class QMC5883L:
    name = "QMC5883L"

    def __init__(self, bus, addr=0x0D):
        self.b, self.a = bus, addr
        bus.write(addr, 0x0B, 0x01)   # set/reset period, as the datasheet asks
        bus.write(addr, 0x09, 0x1D)   # continuous, 50 Hz, 8 G, oversample 512

    @staticmethod
    def found(bus, addr=0x0D):
        return bus.read(addr, 0x0D, 1)[0] == 0xFF

    def xyz(self):
        d = self.b.read(self.a, 0x00, 6)
        return s16(d[0], d[1]), s16(d[2], d[3]), s16(d[4], d[5])


class QMC5883P:
    name = "QMC5883P"

    def __init__(self, bus, addr=0x2C):
        self.b, self.a = bus, addr
        bus.write(addr, 0x0B, 0x08)   # set/reset on, 8 G
        bus.write(addr, 0x0A, 0x55)   # normal, 50 Hz, oversample 4, downsample 2

    @staticmethod
    def found(bus, addr=0x2C):
        return bus.read(addr, 0x00, 1)[0] == 0x80

    def xyz(self):
        d = self.b.read(self.a, 0x01, 6)
        return s16(d[0], d[1]), s16(d[2], d[3]), s16(d[4], d[5])


class IST8310:
    name = "IST8310"

    def __init__(self, bus, addr):
        self.b, self.a = bus, addr
        bus.write(addr, 0x41, 0x24)   # average 16 samples
        bus.write(addr, 0x42, 0xC0)   # pulse duration, as the datasheet asks

    @staticmethod
    def found(bus, addr):
        return bus.read(addr, 0x00, 1)[0] == 0x10

    def xyz(self):
        self.b.write(self.a, 0x0A, 0x01)   # one measurement; ready in 6 ms
        time.sleep(0.01)
        d = self.b.read(self.a, 0x03, 6)
        return s16(d[0], d[1]), s16(d[2], d[3]), s16(d[4], d[5])


class HMC5883L:
    name = "HMC5883L"

    def __init__(self, bus, addr=0x1E):
        self.b, self.a = bus, addr
        bus.write(addr, 0x00, 0x70)   # 8 samples, 15 Hz
        bus.write(addr, 0x01, 0x20)   # 1.3 G
        bus.write(addr, 0x02, 0x00)   # continuous

    @staticmethod
    def found(bus, addr=0x1E):
        return bus.read(addr, 0x0A, 3) == b"H43"

    def xyz(self):
        d = self.b.read(self.a, 0x03, 6)   # X, Z, Y, high byte first
        return s16(d[1], d[0]), s16(d[5], d[4]), s16(d[3], d[2])


CHIPS = [(QMC5883L, 0x0D), (QMC5883P, 0x2C), (IST8310, 0x0C), (IST8310, 0x0D),
         (IST8310, 0x0E), (IST8310, 0x0F), (HMC5883L, 0x1E)]


def find(bus):
    """The compass on the bus, or None. Addresses with nothing there raise OSError."""
    for cls, addr in CHIPS:
        try:
            if cls.found(bus, addr):
                return cls(bus, addr)
        except OSError:
            pass
    return None


def load_cal(path=None):
    try:
        path = path or CAL_FILE
        with open(path) as f:
            c = json.load(f)
        return {k: float(c[k]) for k in ("ox", "oy", "sx", "sy", "sign", "front")}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def save_cal(cal, path=None):
    path = path or CAL_FILE
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cal, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def raw_angle(x, y, cal=None):
    """Angle of the field in the chip's own x/y, degrees, after offsets and scales."""
    if cal:
        x, y = (x - cal["ox"]) / cal["sx"], (y - cal["oy"]) / cal["sy"]
    return math.degrees(math.atan2(y, x)) % 360


def heading(x, y, cal):
    """Which way the cart's front faces, degrees clockwise from north (0-360)."""
    return (cal["sign"] * raw_angle(x, y, cal) + cal["front"]) % 360


def fit(samples, partial=False):
    """Offsets and scales from readings taken over full circles; sign from which
    way the angle went while the cart turned clockwise (seen from above)."""
    xs, ys = [s[0] for s in samples], [s[1] for s in samples]
    ox, oy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    rx, ry = (max(xs) - min(xs)) / 2, (max(ys) - min(ys)) / 2
    if min(rx, ry) <= 0:
        raise ValueError("the reading didn't change: did the cart turn?")
    r = (rx + ry) / 2
    cal = {"ox": ox, "oy": oy, "sx": rx / r, "sy": ry / r, "sign": 1.0, "front": 0.0}
    turned = 0.0
    prev = raw_angle(*samples[0][:2], cal)
    for s in samples[1:]:
        a = raw_angle(s[0], s[1], cal)
        turned += (a - prev + 180) % 360 - 180
        prev = a
    if abs(turned) < 300 and not partial:
        raise ValueError(f"turned only {abs(turned):.0f} deg: turn at least one full circle")
    cal["sign"] = 1.0 if turned > 0 else -1.0
    return cal, abs(turned), (rx, ry)


class Reader:
    """The compass for the map server: read in the background, a few times a second.
    heading() is None when there is no compass, no calibration, or no recent reading;
    the caller decides whether to trust it (the motors swing it while driving)."""
    EVERY_S = 0.2
    RETRY_S = 10.0
    STALE_S = 2.0
    KEEP = 5                      # readings averaged

    def __init__(self, path=BUS):
        self.path = path
        self.lock = threading.Lock()
        self.chip, self.cal, self.cal_mtime = None, None, None
        self.recent, self.at = [], 0.0
        threading.Thread(target=self._loop, daemon=True).start()

    def heading(self):
        with self.lock:
            if not self.recent or time.time() - self.at > self.STALE_S:
                return None
            # average as vectors: 359 and 1 make 0, not 180
            x = sum(math.cos(math.radians(h)) for h in self.recent)
            y = sum(math.sin(math.radians(h)) for h in self.recent)
            return round(math.degrees(math.atan2(y, x)) % 360, 1)

    def status(self):
        return {"chip": self.chip.name if self.chip else None, "calibrated": bool(self.cal),
                "heading": self.heading()}

    def _cal(self):
        # re-read after --calibrate or --front, without restarting the server
        try:
            m = os.stat(CAL_FILE).st_mtime
        except OSError:
            m = None
        if m != self.cal_mtime:
            self.cal_mtime, self.cal = m, load_cal()

    def _loop(self):
        bus, n = None, 0
        while True:
            try:
                if not self.chip:
                    bus = bus or Bus(self.path)
                    self.chip = find(bus)
                    if not self.chip:
                        raise OSError("no compass")
                if n % 25 == 0:
                    self._cal()
                n += 1
                x, y, _ = self.chip.xyz()
                with self.lock:
                    if self.cal:
                        self.recent = (self.recent + [heading(x, y, self.cal)])[-self.KEEP:]
                        self.at = time.time()
                    else:
                        self.recent = []
                time.sleep(self.EVERY_S)
            except OSError:
                self.chip = None
                with self.lock:
                    self.recent = []
                if bus:
                    bus.close()
                    bus = None
                time.sleep(self.RETRY_S)


def open_compass():
    try:
        bus = Bus()
    except OSError as e:
        sys.exit(f"Can't open {BUS} ({e.strerror}). Switch I2C on: sudo bash pi/gpio-serial.sh, then reboot.")
    c = find(bus)
    if not c:
        sys.exit("No compass found on I2C. Check SDA -> pin 3, SCL -> pin 5, and that the GPS has power.")
    print(f"Compass: {c.name} at 0x{c.a:02X}")
    return c


def watch(c):
    cal = load_cal()
    print("Calibrated." if cal else "Not calibrated yet: headings are rough (run --calibrate).")
    print("Ctrl+C to stop.")
    while True:
        x, y, z = c.xyz()
        mag = math.sqrt(x * x + y * y + z * z)
        h = f"heading {heading(x, y, cal):5.1f}" if cal else f"raw angle {raw_angle(x, y):5.1f}"
        print(f"x {x:6d}  y {y:6d}  z {z:6d}  size {mag:7.0f}  {h}", flush=True)
        time.sleep(0.5)


def calibrate(c, secs):
    print("Turn the cart on the spot, to the RIGHT (clockwise), slowly: two full circles.")
    print(f"It stops by itself after two circles (or {secs:.0f} s). Starting in 3 s.")
    time.sleep(3)
    print("Go.", flush=True)
    samples, t0, shown, turned = [], time.time(), 0, 0.0
    try:
        while time.time() - t0 < secs and turned < 720:
            samples.append(c.xyz())
            time.sleep(0.05)
            if time.time() - t0 >= shown + 2:
                shown += 2
                turned = turned_so_far(samples)
                print(f"  {shown:3d} s: turned about {turned:3.0f} of 720 deg", flush=True)
    except KeyboardInterrupt:
        print("  stopped early: saving if it turned a full circle")
    try:
        cal, turned, (rx, ry) = fit(samples)
    except ValueError as e:
        sys.exit(f"Not saved: {e}.")
    old = load_cal()
    if old:
        cal["front"] = old["front"]   # still mounted the same way
    save_cal(cal)
    print(f"Saved to {CAL_FILE}: turned {turned:.0f} deg, offsets {cal['ox']:.0f} / {cal['oy']:.0f}, "
          f"axes {rx:.0f} / {ry:.0f} ({rx / ry:.2f}), sign {cal['sign']:+.0f}.")
    print("Axes far apart (below 0.8 or above 1.25) mean steel or a magnet too close to the GPS.")
    print("Next: point the cart's front at a known bearing and run --front <degrees>.")


def turned_so_far(samples):
    try:
        return fit(samples, partial=True)[1]
    except ValueError:
        return 0.0


def front(c, bearing):
    cal = load_cal()
    if not cal:
        sys.exit("Calibrate first: sudo python3 server/compass.py --calibrate")
    xs, ys = zip(*[c.xyz()[:2] for _ in range(10)])
    a = cal["sign"] * raw_angle(sum(xs) / 10, sum(ys) / 10, cal)
    cal["front"] = (bearing - a) % 360
    save_cal(cal)
    print(f"Saved: the cart faces {bearing:.0f} deg now.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--calibrate", action="store_true", help="record while the cart turns two circles")
    ap.add_argument("--secs", type=float, default=60, help="how long --calibrate records (default 60)")
    ap.add_argument("--front", type=float, metavar="DEG", help="the bearing the cart's front faces now")
    a = ap.parse_args()
    c = open_compass()
    try:
        if a.calibrate:
            calibrate(c, a.secs)
        elif a.front is not None:
            front(c, a.front % 360)
        else:
            watch(c)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
