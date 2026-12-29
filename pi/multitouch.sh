#!/bin/bash
# Two-finger touch (pinch to zoom the map). Raspberry Pi OS tells its desktop,
# labwc, to turn this screen's touches into mouse clicks, and a mouse has only
# one pointer. This adds a rule to the desktop user's own settings that passes
# real touches on. labwc reads that file after the system's and the last rule for
# a screen wins, so no system file changes. Takes effect at once. Safe to re-run.
#
#   bash pi/multitouch.sh          # two fingers on
#   bash pi/multitouch.sh --undo   # back to mouse clicks
#   bash pi/multitouch.sh --check  # show the setting, change nothing
set -euo pipefail

U=${SUDO_USER:-$(id -un)}
[ "$U" != root ] || { echo "Run it as the desktop user (no sudo needed)."; exit 1; }
RC=$(getent passwd "$U" | cut -d: -f6)/.config/labwc/rc.xml

python3 - "$RC" "${1:-}" <<'P'
import os, re, shutil, sys
from xml.dom import minidom
from xml.sax.saxutils import quoteattr

rc, opt = sys.argv[1:]
if opt not in ("", "--undo", "--check"):
    sys.exit("Usage: bash pi/multitouch.sh [--undo | --check]")
SYSTEM = "/etc/xdg/labwc/rc.xml"
MARK = "<!-- golf-map: real touches, for pinch -->"

def rules(path):
    try: doc = minidom.parse(path)
    except FileNotFoundError: return []
    return [t for t in doc.getElementsByTagName("touch") if t.getAttribute("deviceName")]

def mouse(name):    # as labwc decides: the last rule naming the screen
    last = [t for t in rules(SYSTEM) + rules(rc) if t.getAttribute("deviceName").lower() == name.lower()]
    return bool(last) and last[-1].getAttribute("mouseEmulation").lower() in ("yes", "true", "on")

names = re.findall(r'^N: Name="(.*(?:ft5x06|Goodix|ili_v3).*)"$', open("/proc/bus/input/devices").read(), re.M)
if not names: sys.exit("No touchscreen found; nothing changed.")
show = lambda: [print(f"   {n}: {'mouse clicks, one finger' if mouse(n) else 'real touches, two fingers work'}") for n in names]
if opt == "--check":
    show(); sys.exit()

old = open(rc, encoding="utf-8").read() if os.path.exists(rc) else '<?xml version="1.0"?>\n<openbox_config>\n</openbox_config>\n'
new = re.sub(r"[ \t]*" + re.escape(MARK) + r".*\n", "", old)
if not opt:
    out = {t.getAttribute("deviceName"): t.getAttribute("mapToOutput") for t in rules(SYSTEM)}
    lines = "".join(f'\t{MARK} <touch deviceName={quoteattr(n)} mapToOutput={quoteattr(out.get(n) or "DSI-1")} mouseEmulation="no"/>\n' for n in names)
    new, n = re.subn(r"(?=^[ \t]*</(?:openbox|labwc)_config>)", lambda m: lines, new, count=1, flags=re.M)
    if not n: sys.exit(f"{rc} isn't laid out as expected; nothing changed.")
minidom.parseString(new.encode())   # never leave the desktop a file it can't read
if new == old:
    print("Already set."); show(); sys.exit()
os.makedirs(os.path.dirname(rc), exist_ok=True)
own = os.stat(rc if os.path.exists(rc) else os.path.dirname(rc))
if os.path.exists(rc) and not os.path.exists(rc + ".before-multitouch"):
    shutil.copy2(rc, rc + ".before-multitouch")
with open(rc + ".tmp", "w", encoding="utf-8") as f:
    f.write(new); f.flush(); os.fsync(f.fileno())
if os.geteuid() == 0: os.chown(rc + ".tmp", own.st_uid, own.st_gid)
os.replace(rc + ".tmp", rc)
print(f"Changed {rc}:"); show()
P

[ "${1:-}" = --check ] && exit 0
# SIGHUP makes labwc read its settings again
if pkill -HUP -x -u "$U" labwc; then echo "The desktop has reloaded its settings."
else echo "The desktop isn't running; it applies at the next start."; fi
