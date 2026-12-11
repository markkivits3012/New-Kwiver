"""Writes wiring.svg: the Pi's free header pins, the radio bridge and the GPS."""
import sys

PINS = [  # pin, label, use ('' = free)
    (27, "GPIO0", "UART2 TX"), (28, "GPIO1", "UART2 RX"), (29, "GPIO5", ""),
    (30, "GND", "ground"), (31, "GPIO6", ""), (32, "GPIO12", "UART5 TX"),
    (33, "GPIO13", "UART5 RX"), (34, "GND", "ground"), (35, "GPIO19", ""),
    (36, "GPIO16", ""), (37, "GPIO26", ""), (38, "GPIO20", ""),
    (39, "GND", ""), (40, "GPIO21", ""),
]
Y0, DY = 130, 30
PX0, PX1 = 350, 550          # the Pi's pin column
BLUE, GREEN, RED, BLACK, GREY = "#1f6feb", "#1a7f37", "#cf222e", "#24292f", "#8c959f"
y = {p: Y0 + i * DY for i, (p, _, _) in enumerate(PINS)}
o = []
a = o.append
a('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 700" font-family="Segoe UI, Arial, sans-serif" font-size="13">')
a('<rect width="900" height="700" fill="#ffffff"/>')
a('<text x="450" y="30" text-anchor="middle" font-size="18" font-weight="600" fill="#24292f">Kwiver cart: Pi, radio bridge and GPS wiring</text>')
a('<text x="450" y="50" text-anchor="middle" fill="#57606a">Data lines are 3.3 V on every board: wire them straight. TX always goes to RX.</text>')

# the Pi's header
a(f'<rect x="{PX0 - 10}" y="66" width="{PX1 - PX0 + 20}" height="{len(PINS) * DY + 62}" rx="8" fill="#f6f8fa" stroke="#24292f" stroke-width="1.5"/>')
a(f'<text x="450" y="84" text-anchor="middle" font-weight="600" fill="#24292f">Raspberry Pi 4 header</text>')
a(f'<rect x="{PX0}" y="92" width="{PX1 - PX0}" height="20" rx="3" fill="#d0d7de"/>')
a(f'<text x="450" y="106" text-anchor="middle" font-size="12" fill="#24292f">pins 1-26: free (screen on the DSI ribbon)</text>')
for p, name, use in PINS:
    yy = y[p]
    fill = "#ffffff" if use else "#eaeef2"
    a(f'<rect x="{PX0}" y="{yy - 12}" width="{PX1 - PX0}" height="24" rx="3" fill="{fill}" stroke="#8c959f"/>')
    a(f'<text x="{PX0 + 10}" y="{yy + 5}" font-weight="600" fill="#24292f">{p}</text>')
    a(f'<text x="{PX0 + 40}" y="{yy + 5}" fill="#24292f">{name}</text>')
    a(f'<text x="{PX1 - 8}" y="{yy + 5}" text-anchor="end" fill="{"#24292f" if use else "#8c959f"}">{use or "free"}</text>')


def box(x, yy, w, h, title, sub):
    a(f'<rect x="{x}" y="{yy}" width="{w}" height="{h}" rx="8" fill="#f6f8fa" stroke="#24292f" stroke-width="1.5"/>')
    a(f'<text x="{x + w / 2}" y="{yy + 22}" text-anchor="middle" font-weight="600" fill="#24292f">{title}</text>')
    a(f'<text x="{x + w / 2}" y="{yy + 39}" text-anchor="middle" font-size="12" fill="#57606a">{sub}</text>')


def wire(pts, col, label=None, lx=0, ly=0):
    d = " ".join(f"{x},{yy}" for x, yy in pts)
    a(f'<polyline points="{d}" fill="none" stroke="{col}" stroke-width="2.5"/>')
    for x, yy in (pts[0], pts[-1]):
        a(f'<circle cx="{x}" cy="{yy}" r="4" fill="{col}"/>')
    if label:
        a(f'<text x="{lx}" y="{ly}" text-anchor="middle" font-size="12" fill="{col}">{label}</text>')


def term(x, yy, text, anchor):
    dx = 8 if anchor == "start" else -8
    a(f'<text x="{x + dx}" y="{yy + 5}" text-anchor="{anchor}" fill="#24292f">{text}</text>')


# the bridge (left)
BX, BW = 40, 200
box(BX, 66, BW, 290, "Radio bridge", "ESP32-S3 DevKitC-1")
R = BX + BW
term(R, y[27], "GPIO18 (RX)", "end")
term(R, y[28], "GPIO17 (TX)", "end")
term(R, y[30], "GND", "end")
wire([(R, y[27]), (PX0, y[27])], BLUE, "Pi sends", 295, y[27] - 7)
wire([(R, y[28]), (PX0, y[28])], GREEN, "bridge sends", 295, y[28] + 16)
wire([(R, y[30]), (PX0, y[30])], BLACK, "ground", 295, y[30] - 7)
a(f'<text x="{BX + 14}" y="262" font-size="12" fill="#57606a">Not TX/RX (GPIO43/44):</text>')
a(f'<text x="{BX + 14}" y="278" font-size="12" fill="#57606a">those are the USB chip\'s.</text>')
a(f'<text x="{BX + 14}" y="298" font-size="12" fill="#57606a">Antenna on before power.</text>')
term(90, 340, "5V", "start")
term(160, 340, "GND", "start")

# the GPS (right)
GX, GW = 660, 200
box(GX, 216, GW, 220, "GPS", "Beitian BK-880, 115200 baud")
term(GX, y[32], "RX", "start")
term(GX, y[33], "TX", "start")
term(GX, y[34], "GND", "start")
wire([(PX1, y[32]), (GX, y[32])], BLUE, "Pi sends", 605, y[32] - 7)
wire([(PX1, y[33]), (GX, y[33])], GREEN, "GPS sends", 605, y[33] + 16)
wire([(PX1, y[34]), (GX, y[34])], BLACK, "ground", 605, y[34] + 16)
a(f'<text x="{GX + 14}" y="376" font-size="12" fill="#57606a">SDA / SCL (compass):</text>')
a(f'<text x="{GX + 14}" y="392" font-size="12" fill="#57606a">not connected, ends insulated.</text>')
term(740, 420, "GND", "end")
term(810, 420, "VCC", "end")

# power
SY5, SYG = 610, 650
a(f'<rect x="385" y="590" width="130" height="80" rx="8" fill="#fff8c5" stroke="#24292f" stroke-width="1.5"/>')
a('<text x="450" y="612" text-anchor="middle" font-weight="600" fill="#24292f">5 V supply</text>')
a('<text x="450" y="630" text-anchor="middle" font-size="12" fill="#57606a">enclosure</text>')
a(f'<text x="392" y="{SY5 + 4}" font-size="12" fill="{RED}"> </text>')
wire([(90, 356), (90, SY5), (385, SY5)], RED, "5 V", 240, SY5 - 7)
wire([(160, 356), (160, SYG), (385, SYG)], BLACK, "ground", 270, SYG - 7)
wire([(810, 436), (810, SY5), (515, SY5)], RED, "5 V", 660, SY5 - 7)
wire([(740, 436), (740, SYG), (515, SYG)], BLACK, "ground", 630, SYG - 7)
a(f'<text x="450" y="{len(PINS) * DY + 150}" text-anchor="middle" font-size="12" fill="#57606a">The Pi has its own 5 V 3 A supply (USB-C).</text>')
a(f'<text x="450" y="{len(PINS) * DY + 166}" text-anchor="middle" font-size="12" fill="#57606a">All grounds are joined: Pi, bridge, GPS, supply.</text>')
a('</svg>')
open(sys.argv[1], "w", encoding="utf-8", newline="\n").write("\n".join(o) + "\n")
print("ok")
