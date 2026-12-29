"""Writes wiring.svg: the Pi's header with its power, the motor controller, the radio
bridge and the GPS."""
import sys

PINS = [  # pin, label, use ('' = free), in the order drawn; None = a gap
    (2, "5V", "power in"), (6, "GND", "ground"), None,
    (7, "GPIO4", "UART3 TX"), (29, "GPIO5", "UART3 RX"), (9, "GND", "ground"), None, None,
    (27, "GPIO0", "UART2 TX"), (28, "GPIO1", "UART2 RX"),
    (30, "GND", "ground"), (32, "GPIO12", "UART5 TX"),
    (33, "GPIO13", "UART5 RX"), (34, "GND", "ground"),
]
BLUE, GREEN, RED, BLACK, GREY = "#1f6feb", "#1a7f37", "#cf222e", "#24292f", "#57606a"
# the header map: pin -> colour, where its wire goes
MAP = {2: (RED, "supply 5 V"), 6: (BLACK, "supply ground"),
       7: (BLUE, "motor 18"), 29: (GREEN, "motor 17"), 9: (BLACK, "motor GND"),
       27: (BLUE, "bridge 18"), 28: (GREEN, "bridge 17"), 30: (BLACK, "bridge GND"),
       32: (BLUE, "GPS RX"), 33: (GREEN, "GPS TX"), 34: (BLACK, "GPS GND")}
W, H = 1240, 910
PX0, PX1 = 350, 550          # the Pi's pin column
Y0, DY = 118, 38
y = {p[0]: Y0 + i * DY for i, p in enumerate(PINS) if p}
o = []
a = o.append


def text(x, yy, s, col=BLACK, anchor="start", size=13, bold=False):
    w = ' font-weight="600"' if bold else ""
    a(f'<text x="{x}" y="{yy}" text-anchor="{anchor}" font-size="{size}"{w} fill="{col}">{s}</text>')


def box(x, yy, w, h, title, sub="", fill="#f6f8fa"):
    a(f'<rect x="{x}" y="{yy}" width="{w}" height="{h}" rx="8" fill="{fill}" stroke="{BLACK}" stroke-width="1.5"/>')
    text(x + w / 2, yy + 22, title, anchor="middle", bold=True)
    text(x + w / 2, yy + 39, sub, GREY, "middle", 12)


def wire(pts, col, label="", lx=0, ly=0, w=2.5):
    d = " ".join(f"{x},{yy}" for x, yy in pts)
    a(f'<polyline points="{d}" fill="none" stroke="{col}" stroke-width="{w}"/>')
    for x, yy in (pts[0], pts[-1]):
        a(f'<circle cx="{x}" cy="{yy}" r="4.5" fill="{col}"/>')
    if label:
        text(lx, ly, label, col, "middle", 12)


def badge(x, yy, s):
    a(f'<circle cx="{x}" cy="{yy}" r="11" fill="#fff8c5" stroke="{BLACK}" stroke-width="1.5"/>')
    text(x, yy + 4.5, s, anchor="middle", bold=True)


a(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" font-family="Segoe UI, Arial, sans-serif">')
a(f'<rect width="{W}" height="{H}" fill="#ffffff"/>')
text(W / 2, 28, "Kwiver cart: Pi, motor controller, radio bridge, GPS and 5 V wiring", anchor="middle", size=18, bold=True)
text(W / 2, 48, "Data lines are 3.3 V on every board: wire them straight. TX always goes to RX. All grounds are joined.",
     GREY, "middle")

# the Pi's used pins
box(PX0 - 10, 66, PX1 - PX0 + 20, Y0 + len(PINS) * DY - 66 - 8, "Raspberry Pi 4 (pins in use)")
for p in PINS:
    if not p:
        continue
    n, name, use = p
    a(f'<rect x="{PX0}" y="{y[n] - 13}" width="{PX1 - PX0}" height="26" rx="3" fill="#ffffff" stroke="#8c959f"/>')
    text(PX0 + 10, y[n] + 5, n, bold=True)
    text(PX0 + 42, y[n] + 5, name)
    text(PX1 - 10, y[n] + 5, use, anchor="end")

# the motor controller (left, above the bridge)
BX, R, BB = 40, 240, y[34] + 20
box(BX, y[7] - 60, R - BX, y[9] + 52 - y[7] + 60, "Motor controller", "ESP32-S3 DevKitC-1")
for n, s in ((7, "GPIO18 (RX)"), (29, "GPIO17 (TX)"), (9, "GND")):
    text(R - 10, y[n] + 5, s, anchor="end")
wire([(R, y[7]), (PX0, y[7])], BLUE, "Pi sends", 290, y[7] - 7)
wire([(R, y[29]), (PX0, y[29])], GREEN, "motor sends", 290, y[29] - 7)
wire([(R, y[9]), (PX0, y[9])], BLACK, "ground", 290, y[9] - 7)
text(BX + 14, y[9] + 27, "5V, GND: from the 5 V supply.", GREY, size=12)
text(BX + 14, y[9] + 43, "Motors: motor/README.md", GREY, size=12)

# the bridge (left)
box(BX, y[27] - 60, R - BX, BB - y[27] + 60, "Radio bridge", "ESP32-S3 DevKitC-1")
for n, s in ((27, "GPIO18 (RX)"), (28, "GPIO17 (TX)"), (30, "GND")):
    text(R - 10, y[n] + 5, s, anchor="end")
wire([(R, y[27]), (PX0, y[27])], BLUE, "Pi sends", 290, y[27] - 7)
wire([(R, y[28]), (PX0, y[28])], GREEN, "bridge sends", 290, y[28] - 7)
wire([(R, y[30]), (PX0, y[30])], BLACK, "ground", 290, y[30] - 7)
text(BX + 14, y[32] - 4, "Not the pins marked TX/RX.", GREY, size=12)
text(BX + 14, y[32] + 13, "Antenna on before power.", GREY, size=12)
text(90, BB - 10, "5V", anchor="middle")
text(160, BB - 10, "GND", anchor="middle")

# the GPS (right)
GX, GB = 650, y[34] + 66
box(GX, y[32] - 60, 190, GB - y[32] + 60, "GPS", "Beitian BK-880, 115200 baud")
for n, s in ((32, "RX"), (33, "TX"), (34, "GND")):
    text(GX + 10, y[n] + 5, s)
wire([(PX1, y[32]), (GX, y[32])], BLUE, "Pi sends", 600, y[32] - 7)
wire([(PX1, y[33]), (GX, y[33])], GREEN, "GPS sends", 600, y[33] - 7)
wire([(PX1, y[34]), (GX, y[34])], BLACK, "ground", 600, y[34] - 7)
text(GX + 60, y[33] - 3, "SDA / SCL: not", GREY, size=12)
text(GX + 60, y[33] + 13, "connected, insulated", GREY, size=12)
text(720, GB - 10, "GND", anchor="middle")
text(800, GB - 10, "VCC", anchor="middle")

# the 5 V supply; each board has its own pair of wires from it
S = 738
box(375, S - 28, 150, 138, "5 V supply", fill="#fff8c5")
text(450, S + 14, "MW MDR-40-5", GREY, "middle", 12)
text(450, S + 30, "5 V, 5 A", GREY, "middle", 12)
wire([(160, BB), (160, S), (375, S)], BLACK, "ground", 268, S - 7)
wire([(90, BB), (90, S + 30), (375, S + 30)], RED, "5 V", 268, S + 23)
wire([(720, GB), (720, S), (525, S)], BLACK, "ground", 620, S - 7)
wire([(800, GB), (800, S + 30), (525, S + 30)], RED, "5 V", 620, S + 23)
wire([(PX1, y[6]), (862, y[6]), (862, S + 60), (525, S + 60)], BLACK, "Pi ground: 18-20 AWG", 700, S + 53, 5)
wire([(PX1, y[2]), (884, y[2]), (884, S + 90), (525, S + 90)], RED, "Pi 5 V: 18-20 AWG, short", 700, S + 83, 5)
badge(562, S + 75, "A")
badge(610, (y[2] + y[6]) / 2, "B")
text(630, (y[2] + y[6]) / 2 + 5, "measure red to black", GREY, size=12)

text(450, 866, "Low voltage: with the map running, measure at A, then at B. A low: the supply. A fine but B lower by more than 0.1-0.2 V: the Pi's two thick",
     anchor="middle", size=12)
text(450, 884, "wires or their ends. The Pi complains below about 4.6 V; aim for 5.0-5.1 V at B.", anchor="middle", size=12)

# where the pins are on the board
MX, MY, MD = 1062, 142, 24
box(910, 66, 310, 590, "Where they are on the Pi", "seen from above, pin 1 end at the top")
a(f'<rect x="{MX - 14}" y="{MY - 14}" width="{MD + 28}" height="{19 * MD + 28}" rx="4" fill="#d0d7de" stroke="#8c959f"/>')
for n in range(1, 41):
    right = n % 2 == 0
    cx, cy = MX + (MD if right else 0), MY + (n - 1) // 2 * MD
    col, to = MAP.get(n, (None, ""))
    a(f'<circle cx="{cx}" cy="{cy}" r="9" fill="{col or "#ffffff"}" stroke="#8c959f"/>')
    text(cx, cy + 3.5, n, "#ffffff" if col else "#8c959f", "middle", 9.5, bool(col))
    if to:
        text(cx + (18 if right else -18), cy + 4.5, to, col, "start" if right else "end", 12, True)
text(1065, 636, "Even numbers: the board's outside edge", GREY, "middle", 12)
a("</svg>")
open(sys.argv[1], "w", encoding="utf-8", newline="\n").write("\n".join(o) + "\n")
print("ok")
