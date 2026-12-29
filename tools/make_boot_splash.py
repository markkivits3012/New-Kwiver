#!/usr/bin/env python3
"""Make the Pi's startup screen from builder/Images/kwiver-boot-240x280.svg.

    python tools/make_boot_splash.py        (PC only: needs Edge or Chrome, and Pillow)

Writes pi/splash/kwiver-boot.png (Plymouth, wallpaper, the cover while Chromium
loads) and kwiver-boot.tga (the kernel's own logo). The kernel wants a 24-bit
uncompressed TGA of at most 224 colours and doesn't scale it, hence 800x480.
"""
import pathlib, shutil, struct, subprocess, sys, tempfile
from PIL import Image

W, H, NAVY = 800, 480, (0x16, 0x26, 0x4A)
ROOT = pathlib.Path(__file__).resolve().parent.parent
SVG = ROOT / "builder/Images/kwiver-boot-240x280.svg"
OUT = ROOT / "pi/splash"
BROWSERS = ["msedge", "chrome", "chromium",
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe"]


def render(png, tmp):
    exe = next((b for b in map(shutil.which, BROWSERS) if b), None) or sys.exit("no Edge or Chrome found")
    page = pathlib.Path(tmp, "p.html")
    page.write_text(f"<body style='margin:0;background:rgb{NAVY};height:{H}px;overflow:hidden;display:flex;"
                    f"align-items:center;justify-content:center'><img src='{SVG.as_uri()}' height='{H - 20}'>")
    subprocess.run([exe, "--headless", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
                    f"--window-size={W},{H + 200}", f"--user-data-dir={tmp}/profile", f"--screenshot={png}",
                    page.as_uri()], check=True, capture_output=True, timeout=60)


def main():
    OUT.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        shot = pathlib.Path(tmp, "shot.png")
        render(shot, tmp)
        im = Image.open(shot).convert("RGB")
        im.load()
    im = im.crop((0, 0, W, H))  # shot taller: headless Edge leaves the last rows unpainted
    im = im.quantize(200, dither=Image.Dither.NONE).convert("RGB")
    near = lambda p: max(abs(a - b) for a, b in zip(p, NAVY)) <= 2
    px = im.load()
    for x, y in ((x, y) for x in range(W) for y in range(H)):
        if near(px[x, y]):
            px[x, y] = NAVY  # exactly navy, so no edge shows
    colours = len(im.getcolors())
    assert colours <= 224, colours
    im.save(OUT / "kwiver-boot.png", optimize=True)
    # type 2 = uncompressed colour, stored blue-green-red; 0x20 = top row first
    head = struct.pack("<BBBHHBHHHHBB", 0, 0, 2, 0, 0, 0, 0, 0, W, H, 24, 0x20)
    r, g, b = im.split()
    (OUT / "kwiver-boot.tga").write_bytes(head + Image.merge("RGB", (b, g, r)).tobytes())
    back = Image.open(OUT / "kwiver-boot.tga").convert("RGB")
    assert back.tobytes() == im.tobytes()
    print(f"{OUT}: {W}x{H}, {colours} colours")


main()
