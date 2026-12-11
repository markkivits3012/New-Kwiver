#!/bin/bash
# Pairing key for the handheld remote, and the radio bridge it talks through.
#
#   sudo bash pi/pair-remote.sh                         # make (or keep) the key
#   sudo bash pi/pair-remote.sh /media/fampi/7CC9-3CC7  # also write the pairing line to the stick
#
# The remote reaches the Pi through the radio bridge: a small ESP32 on the Pi's
# USB that talks to it over ESP-NOW (bridge/README.md). The Pi's own Wi-Fi isn't
# used for the remote any more: its chip couldn't hold a link with the remote
# either way round (as a hotspot its replies never went out; as a client its
# joins timed out and the link dropped every few seconds). This script removes
# that old Wi-Fi setup if it's still there.
#
# Safe to re-run: keeps the pairing key, so a paired remote stays paired. Delete
# /var/lib/golf-map/remote.key and re-run to make a new key (then pair the remote
# again).
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then echo "run with sudo"; exit 1; fi
STATE=/var/lib/golf-map
KEY=$STATE/remote.key
OUT=${1:-}
[ -z "$OUT" ] || [ -d "$OUT" ] || { echo "no such folder: $OUT"; exit 1; }

echo "== pairing key"
mkdir -p "$STATE"
if [ -s "$KEY" ]; then
  echo "   kept $KEY"
else
  head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n' > "$KEY"
  echo "   made a new key in $KEY (pair the remote again)"
fi
id golfmap >/dev/null 2>&1 && chown golfmap:golfmap "$STATE" "$KEY"
chmod 600 "$KEY"

echo "== old Wi-Fi link to the remote"
UNIT=golfmap-remote-wifi
gone=0
if systemctl list-unit-files "$UNIT.timer" >/dev/null 2>&1 && [ -e "/etc/systemd/system/$UNIT.timer" ]; then
  systemctl disable --now "$UNIT.timer" >/dev/null 2>&1 || true
  rm -f "/etc/systemd/system/$UNIT.timer" "/etc/systemd/system/$UNIT.service"
  systemctl daemon-reload
  echo "   removed the timer that joined the remote's Wi-Fi"
  gone=1
fi
if [ -e /usr/local/sbin/golfmap-remote-wifi ]; then
  rm -f /usr/local/sbin/golfmap-remote-wifi
  gone=1
fi
if command -v nmcli >/dev/null; then
  for con in golfmap-remote golfmap-hotspot; do
    if nmcli -t -f NAME connection show | grep -qx "$con"; then
      nmcli connection delete "$con" >/dev/null
      echo "   removed Wi-Fi profile $con"
      gone=1
    fi
  done
fi
[ "$gone" = 1 ] || echo "   none (nothing to remove)"

echo "== radio bridge"
BRIDGE=$(ls /dev/serial/by-id/*Espressif* 2>/dev/null | head -1 || true)
if [ -n "$BRIDGE" ]; then
  echo "   plugged in: $BRIDGE"
else
  echo "   not plugged in (flash bridge/ to an ESP32-C3 or S3 and plug it into the Pi)"
fi

LINE="PAIR $(cat "$KEY")"
if [ -n "$OUT" ]; then
  printf '%s\n' "$LINE" > "$OUT/golfmap-remote.txt"
  sync
  echo "   wrote the pairing line to $OUT/golfmap-remote.txt"
fi
echo
echo "Pair the remote (remote/README.md): send it this line over USB serial:"
echo "  $LINE"
echo "The map server picks the key up by itself within a few seconds."
