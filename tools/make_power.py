"""Writes power.svg: the cart's power, from the battery to every board (WIRING.md).

    python tools/make_power.py power.svg

Only the + side is drawn; every - goes back to the battery's -.
"""
import sys

HV, V5, CTL, INK, SUB = "#bc4c00", "#cf222e", "#57606a", "#24292f", "#57606a"
o = []
a = o.append


def box(x, y, w, h, title, sub="", fill="#f6f8fa", sub2=""):
    a(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill}" stroke="{INK}" stroke-width="1.5"/>')
    n = 1 + bool(sub) + bool(sub2)
    ty = y + h / 2 + 5 - (n - 1) * 8
    a(f'<text x="{x + w / 2}" y="{ty}" text-anchor="middle" font-weight="600" fill="{INK}">{title}</text>')
    for i, s in enumerate(t for t in (sub, sub2) if t):
        a(f'<text x="{x + w / 2}" y="{ty + 16 * (i + 1)}" text-anchor="middle" font-size="12" fill="{SUB}">{s}</text>')


def wire(pts, col, width=3, dash=False, dots=True):
    d = " ".join(f"{x},{y}" for x, y in pts)
    extra = ' stroke-dasharray="6 4"' if dash else ""
    a(f'<polyline points="{d}" fill="none" stroke="{col}" stroke-width="{width}"{extra}/>')
    if dots:
        for x, y in (pts[0], pts[-1]):
            a(f'<circle cx="{x}" cy="{y}" r="4" fill="{col}"/>')


def label(x, y, text, col=SUB, anchor="middle"):
    a(f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-size="12" fill="{col}">{text}</text>')


a('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1100 770" font-family="Segoe UI, Arial, sans-serif" font-size="13">')
a('<rect width="1100" height="770" fill="#ffffff"/>')
a(f'<text x="550" y="30" text-anchor="middle" font-size="18" font-weight="600" fill="{INK}">Kwiver cart: power (plan)</text>')
label(550, 50, "Thick orange: battery voltage, 30-42 V. Red: 5 V. Dashed: control. Only the + side is drawn.")

# battery -> main fuse -> master switch -> bus
box(30, 70, 180, 70, "Battery", "Ryobi 40 V, 8 Ah", "#fff8c5", "30-42 V (36 V nominal)")
box(245, 88, 90, 34, "Fuse 40 A")
box(370, 78, 130, 54, "Master switch", "by hand, in reach")
wire([(210, 105), (245, 105)], HV, 5)
wire([(335, 105), (370, 105)], HV, 5)
wire([(500, 105), (550, 105), (550, 430)], HV, 5)
label(450, 150, "cuts everything, also in storage")

# motors
box(610, 180, 150, 70, "Motor relay", "60 V DC, 40 A", "#f6f8fa", "5 V coil")
wire([(550, 215), (610, 215)], HV, 5)
wire([(760, 215), (785, 215), (785, 180), (810, 180)], HV, 4)
wire([(785, 215), (785, 250), (810, 250)], HV, 4, dots=False)
a(f'<circle cx="810" cy="250" r="4" fill="{HV}"/>')
box(810, 163, 80, 34, "Fuse 20 A")
box(810, 233, 80, 34, "Fuse 20 A")
box(920, 156, 160, 48, "Motor board, left", "ZS-X11H, to the wheel")
box(920, 226, 160, 48, "Motor board, right", "ZS-X11H, to the wheel")
wire([(890, 180), (920, 180)], HV, 4)
wire([(890, 250), (920, 250)], HV, 4)
label(845, 125, "Battery voltage straight to the motor boards:", INK)
label(845, 141, "no 36 V converter (see WIRING.md)", INK)

# 5 V
box(590, 413, 80, 34, "Fuse 5 A")
box(700, 392, 190, 76, "5 V converter", "in: 20-60 V", "#ddf4ff", "out: 5 V, 5 A or more")
wire([(550, 430), (590, 430)], HV, 3)
wire([(670, 430), (700, 430)], HV, 3)
box(700, 305, 190, 48, "Power button", "latching, in the Pi's enclosure")
wire([(795, 353), (795, 392)], CTL, 2, dash=True)
label(803, 377, "on / off input", CTL, "start")

# relay coil from the 5 V
wire([(890, 430), (950, 430), (950, 290), (685, 290), (685, 250)], CTL, 2, dash=True)
label(960, 345, "5 V to the relay's coil:", CTL, "start")
label(960, 361, "the motors only get", CTL, "start")
label(960, 377, "power while 5 V is up", CTL, "start")

# 5 V rail and loads
RAIL = 545
wire([(795, 468), (795, RAIL)], V5, 3)
wire([(160, RAIL), (880, RAIL)], V5, 3, dots=False)
label(500, RAIL - 8, "5 V rail", V5)
LOADS = [(60, "Raspberry Pi + screen", "USB-C, up to 3 A"), (300, "Radio bridge", "ESP32-S3, 5V pin"),
         (540, "GPS", "BK-880, VCC"), (780, "Motor controller", "NodeMCU, VIN")]
for x, t, s in LOADS:
    wire([(x + 100, RAIL), (x + 100, 595)], V5, 3)
    box(x, 595, 200, 54, t, s)

a(f'<rect x="60" y="672" width="980" height="84" rx="8" fill="#f6f8fa" stroke="#d0d7de"/>')
NOTES = [
    "Every - goes back to the battery's -: the motor boards' and the converter's by their own wires, joined at one point.",
    "The data grounds (Pi, bridge, GPS, motor controller) are joined too.",
    "Fuses sit close to the battery. Wire: 12 AWG to the relay, 14 AWG to each motor board, 18 AWG for the 5 V side.",
    "The button only switches a signal; it never carries the motors' or the Pi's current.",
]
for i, n in enumerate(NOTES):
    label(76, 692 + i * 18, n, INK, "start")
a('</svg>')
open(sys.argv[1], "w", encoding="utf-8", newline="\n").write("\n".join(o) + "\n")
print("ok")
