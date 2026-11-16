"""Make ../src/logo.h, the startup logo, from kwiver-boot-240x280.png.

    python remote/logo/make_logo.py

Needs Pillow (PC only). The image must be the screen's size, 240x280. Stored as
run-length pairs (count, RGB565 colour): the logo is flat colours, so about
20 KB instead of 134 KB. Drawn by showLogo() in ../src/main.cpp.
"""
import os

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "kwiver-boot-240x280.png")
OUT = os.path.join(HERE, "..", "src", "logo.h")
W, H = 240, 280


def main():
    im = Image.open(SRC).convert("RGB")
    if im.size != (W, H):
        raise SystemExit(f"{SRC} is {im.size[0]}x{im.size[1]}, needs {W}x{H}")
    px = [((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3) for r, g, b in im.get_flattened_data()]
    runs = []
    for c in px:
        if runs and runs[-1][1] == c and runs[-1][0] < 0xFFFF:
            runs[-1][0] += 1
        else:
            runs.append([1, c])
    words = [v for run in runs for v in run]
    lines = [", ".join(f"0x{v:04x}" for v in words[i:i + 12]) for i in range(0, len(words), 12)]
    with open(OUT, "w", newline="\n") as f:
        f.write("// Startup logo, made by logo/make_logo.py from kwiver-boot-240x280.png: don't edit.\n")
        f.write(f"// {W}x{H}, {len(runs)} runs of (count, RGB565 colour), left to right, top to bottom.\n")
        f.write("#pragma once\n#include <stdint.h>\n\n")
        f.write(f"static const int LOGO_W = {W}, LOGO_H = {H}, LOGO_RUNS = {len(runs)};\n")
        f.write("static const uint16_t LOGO[] = {\n  " + ",\n  ".join(lines) + "\n};\n")
    print(f"wrote {OUT}: {len(runs)} runs, {len(words) * 2} bytes")


if __name__ == "__main__":
    main()
