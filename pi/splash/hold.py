#!/usr/bin/env python3
"""Show the Kwiver logo from early in the start until the desktop has the screen.

    hold.py <image.tga>        (run by golfmap-splash.service, as root)

Startup text, the login prompt and low-voltage warnings would show over it, and the
full display driver (vc4) wipes the screen when it takes over from the simple one. So:
keep painting it, and make the text screen's colours all navy, so text doesn't show.
Always puts the colours back, and gives up after a minute.

Never put the text screen in graphics mode (KDSETMODE) to hide its text: the kernel
then ignores the switch to the desktop's screen, and the desktop never starts
(Dec 29 2026).
"""
import fcntl, os, signal, struct, sys, time

FB = "/sys/class/graphics/fb0/"
KDGETMODE, KD_GRAPHICS = 0x4B3B, 1
NAVY = b"".join(b"\033]P%X16264A" % i for i in range(16))    # each of the 16 colours
NORMAL = b"\033]R"
LIMIT = 60
SETTLE = 0.3


def read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def pixels(tga, bpp, w, h, stride):
    """The image as the screen's own bytes, or None if it doesn't fit this screen."""
    tw, th = struct.unpack_from("<HH", tga, 12)
    if (tw, th) != (w, h) or bpp not in (16, 32) or len(tga) < 18 + w * h * 3:
        return None
    if bpp == 16:
        conv = lambda p: struct.pack("<H", (p[2] >> 3) << 11 | (p[1] >> 2) << 5 | p[0] >> 3)
    else:
        conv = lambda p: p + b"\0"
    seen, rows = {}, []
    for y in range(h):
        row = tga[18 + y * w * 3:18 + (y + 1) * w * 3]
        out = []
        for x in range(0, w * 3, 3):
            p = row[x:x + 3]
            if p not in seen:
                seen[p] = conv(p)
            out.append(seen[p])
        rows.append(b"".join(out).ljust(stride, b"\0"))
    return b"".join(rows)


def screen(tty, text=b""):
    """True if a program is drawing on this screen itself; writes text to it first.
    Opened each time: getty's start hangs up anything that has the screen open."""
    fd = os.open(f"/dev/{tty}", os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        if text:
            os.write(fd, text)
        return struct.unpack("i", fcntl.ioctl(fd, KDGETMODE, struct.pack("i", 0)))[0] == KD_GRAPHICS
    finally:
        os.close(fd)


def hold(tga):
    w, h = struct.unpack_from("<HH", tga, 12)
    made, last, painted, since = {}, None, 0, None
    end = time.monotonic() + LIMIT
    while time.monotonic() < end:
        tty = read("/sys/class/tty/tty0/active")
        name = read(FB + "name")
        # each driver gets a moment to settle first
        if not name or (last and name != last[0]):
            since = last = None
        elif since is None:
            since = time.monotonic()
        if since is None or time.monotonic() - since < SETTLE:
            time.sleep(0.05)
            continue
        try:
            if tty and screen(tty):
                return "the desktop has the screen"
            # only once on the simple driver, to stay clear of its removal
            if (name, tty) != last or (name != "simple" and time.monotonic() - painted > 0.2):
                size = (int(read(FB + "bits_per_pixel")), *map(int, read(FB + "virtual_size").split(",")),
                        int(read(FB + "stride")))
                if size not in made:
                    made[size] = pixels(tga, *size)
                if made[size] is None:
                    return f"the logo doesn't fit this screen {size}"
                with open("/dev/fb0", "r+b", buffering=0) as f:
                    f.write(made[size])
                if (name, tty) != last:
                    if tty == "tty1":
                        screen(tty, NAVY)
                    print(f"painted: {name} {tty}", flush=True)
                last, painted = (name, tty), time.monotonic()
                # vc4's version (16 bit) ready before it's needed: it takes a moment
                if (16, w, h, w * 2) not in made:
                    made[16, w, h, w * 2] = pixels(tga, 16, w, h, w * 2)
        except (OSError, ValueError):
            pass    # the screen is changing hands: try again
        time.sleep(0.05)
    return "gave up waiting for the desktop"


def main():
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
    with open(sys.argv[1], "rb") as f:
        tga = f.read()
    try:
        print(hold(tga), flush=True)
    finally:
        screen("tty1", NORMAL)


if __name__ == "__main__":
    main()
