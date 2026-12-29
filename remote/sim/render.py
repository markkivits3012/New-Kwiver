#!/usr/bin/env python3
"""Draw the remote's screens on a PC, exactly as the firmware will, into one PNG.

    python remote/sim/render.py                 # -> remote/screens.png
    python remote/sim/render.py out.png

Compiles src/ui.cpp, src/font_score.c, sim/render.cpp and LVGL (from PlatformIO's download in
.pio/libdeps; run `pio pkg install` in remote/ once) with zig, a C/C++ compiler
that installs with pip:  python -m pip install ziglang
The screen's rounded corners are drawn approximately.
"""
import os
import struct
import subprocess
import sys
import tempfile
import zlib
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
REMOTE = os.path.dirname(HERE)
LVGL = os.path.join(REMOTE, ".pio", "libdeps", "remote", "lvgl")
OBJ = os.path.join(REMOTE, ".pio", "sim")
W, H, CORNER = 240, 280, 36
NAMES = ["Home", "Score", "GPS", "Next tee", "Follow", "Map marker", "Drive", "Drive, STOP pressed"]
FLAGS = ["-DLV_CONF_INCLUDE_SIMPLE", "-I", os.path.join(REMOTE, "include"), "-I", LVGL,
         "-I", os.path.join(REMOTE, "src"), "-O1", "-w"]


def zig(*args):
    if subprocess.run([sys.executable, "-m", "ziglang", *args]).returncode:
        sys.exit(f"zig {args[0]} failed (see above)")


def build():
    """Compile LVGL once (objects are kept in .pio/sim), then the UI, and link."""
    if not os.path.isdir(LVGL):
        sys.exit(f"no LVGL in {LVGL}: run `pio pkg install` in remote/ first")
    os.makedirs(OBJ, exist_ok=True)
    srcs = [os.path.join(d, f) for d, _, fs in os.walk(os.path.join(LVGL, "src")) for f in fs if f.endswith(".c")]

    conf = os.path.getmtime(os.path.join(REMOTE, "include", "lv_conf.h"))  # e.g. a font turned on

    def cc(src):
        o = os.path.join(OBJ, os.path.relpath(src, LVGL).replace(os.sep, "_")[:-2] + ".o")
        if not os.path.exists(o) or os.path.getmtime(o) < max(os.path.getmtime(src), conf):
            zig("cc", "-c", src, "-o", o, *FLAGS)
        return o

    with ThreadPoolExecutor(os.cpu_count()) as ex:
        objs = list(ex.map(cc, srcs))
    font = os.path.join(OBJ, "font_score.o")  # the Score screen's big digits
    zig("cc", "-c", os.path.join(REMOTE, "src", "font_score.c"), "-o", font, *FLAGS)
    objs.append(font)
    exe = os.path.join(OBJ, "render.exe")
    zig("c++", "-std=c++17", os.path.join(HERE, "render.cpp"), os.path.join(REMOTE, "src", "ui.cpp"),
        *objs, "-o", exe, *FLAGS)
    return exe


def png(path, w, h, rows):
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    raw = b"".join(b"\0" + bytes(r) for r in rows)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def outside_corner(x, y):
    cx = CORNER if x < CORNER else W - 1 - CORNER if x >= W - CORNER else None
    cy = CORNER if y < CORNER else H - 1 - CORNER if y >= H - CORNER else None
    return cx is not None and cy is not None and (x - cx) ** 2 + (y - cy) ** 2 > CORNER ** 2


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(REMOTE, "screens.png")
    exe = build()
    gap, bg = 16, (34, 34, 34)
    with tempfile.TemporaryDirectory() as tmp:
        if subprocess.run([exe, tmp]).returncode:
            sys.exit("render.exe failed")
        shots = []
        for i in range(len(NAMES)):
            px = struct.unpack(f"<{W * H}H", open(os.path.join(tmp, f"screen{i}.raw"), "rb").read())
            shots.append(px)
    tw = len(shots) * W + (len(shots) + 1) * gap
    rows = []
    for y in range(-gap, H + gap):
        row = list(bg) * gap
        for px in shots:
            for x in range(W):
                if 0 <= y < H and not outside_corner(x, y):
                    v = px[y * W + x]
                    row += [(v >> 11) * 255 // 31, ((v >> 5) & 63) * 255 // 63, (v & 31) * 255 // 31]
                else:
                    row += bg
            row += list(bg) * gap
        rows.append(row)
    png(out, tw, H + 2 * gap, rows)
    print(f"wrote {out}: {', '.join(NAMES)}")


if __name__ == "__main__":
    main()
