#!/bin/bash
# Let the cart drive itself to a spot held on the map, or stop letting it. For field
# tests: someone walks beside it with STOP on the remote in hand. It sees no obstacles.
#
#   sudo bash pi/self-drive.sh field    empty area, no course: only the distance is checked
#   sudo bash pi/self-drive.sh course   on the course showing: legal spots, a straight
#                                       line that crosses no green, tee, bunker or water
#   sudo bash pi/self-drive.sh off      back to hand driving only (the default)
#   sudo bash pi/self-drive.sh          says which it is
#
# At most 1 mph (less if Settings > Cart speed says so), no closer distance limit (Mark,
# Jan 2: hard to pick a spot that close on the screen; easy to stop at 1 mph); GO on the remote
# starts each drive. Restarts the map server. Safe to re-run; prints what it changed.
set -euo pipefail
FILE=/var/lib/golf-map/self-drive

now() { [ -f "$FILE" ] && cat "$FILE" || echo off; }

case "${1:-}" in
  "") echo "self-drive: $(now)"; exit 0 ;;
  field|course|off) ;;
  *) echo "use: sudo bash $0 field|course|off"; exit 1 ;;
esac
[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }

was=$(now)
if [ "$1" = "$was" ]; then
  echo "self-drive: already $1"
  exit 0
fi
if [ "$1" = off ]; then
  rm -f "$FILE"
else
  printf '%s\n' "$1" > "$FILE.tmp"
  chown golfmap:golfmap "$FILE.tmp" 2>/dev/null || true
  chmod 0644 "$FILE.tmp"
  sync "$FILE.tmp"
  mv "$FILE.tmp" "$FILE"
fi
sync
echo "self-drive: $was -> $1"
systemctl restart golf-map
echo "map server restarted"
