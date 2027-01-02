#!/bin/bash
# Update the installed cart map from this folder: no internet needed, unlike
# pi/install.sh (which also installs packages and sets up the Pi; run that
# once on a new Pi). Backs up the current install first.
#
#   cd ~ && tar xzf /media/fampi/<stick>/golfmap-update.tgz
#   sudo bash tashua-golf-map/pi/update.sh
#   sudo reboot
#
# Undo: the command to restore the backup is printed at the end.
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then echo "run with sudo"; exit 1; fi
SRC=$(cd "$(dirname "$0")/.." && pwd)
DEST=/opt/tashua-golf-map
USER_HOME=$(getent passwd "${SUDO_USER:-pi}" | cut -d: -f6)
BACKUP="$USER_HOME/golfmap-backups/$(date +%Y%m%d-%H%M%S)"

[ -f "$SRC/app/index.html" ] && [ -f "$SRC/server/gps_server.py" ] || { echo "not a cart map folder: $SRC"; exit 1; }
[ -d "$DEST" ] || { echo "nothing installed at $DEST; run pi/install.sh first"; exit 1; }

echo "== backup -> $BACKUP"
mkdir -p "$BACKUP"
tar czf "$BACKUP/opt.tgz" -C /opt tashua-golf-map
cp /etc/systemd/system/golf-map.service "$BACKUP/"
chown -R "${SUDO_USER:-pi}:" "$(dirname "$BACKUP")"

echo "== new files -> $DEST"
# build the new copy beside the old one, then swap, so a failed copy leaves
# the running install untouched
rm -rf "$DEST.new"
mkdir -p "$DEST.new"
cp -r "$SRC/app" "$SRC/server" "$DEST.new/"
[ -d "$SRC/courses" ] && cp -r "$SRC/courses" "$DEST.new/"
install -m 0755 "$SRC/pi/kiosk.sh" "$DEST.new/kiosk.sh"
chown -R root:root "$DEST.new"
chmod -R u=rwX,go=rX "$DEST.new"   # service user can read, not write
# On disk before the swap: a power cut soon after an update once left every
# copied file empty (ext4 hadn't written them yet) and the map wouldn't start.
sync
rm -rf "$DEST.old"
mv "$DEST" "$DEST.old"
mv "$DEST.new" "$DEST"
rm -rf "$DEST.old"
sync

echo "== map server"
# The remote's radio bridge is a USB serial (ttyACM) device. Its driver must be
# loaded before the server starts, or the sandbox's DeviceAllow=char-ttyACM finds
# no such device type and a bridge plugged in later stays blocked.
# i2c-dev too, for the same reason: DeviceAllow=char-i2c (the compass). And the
# i2c group the service joins must exist, or systemd won't start the map at all.
printf 'cdc_acm\ni2c-dev\n' > /etc/modules-load.d/golf-map.conf
modprobe i2c-dev 2>/dev/null || true
getent group i2c >/dev/null || { groupadd --system i2c; echo "   added group i2c"; }
modprobe cdc_acm 2>/dev/null || true
install -m 0644 "$SRC/pi/golf-map.service" /etc/systemd/system/golf-map.service
# On disk now, like the app files: written but unsaved, a reboot right after left
# it empty (Dec 5), which systemd reads as "masked" and the map never started.
sync
systemctl daemon-reload
systemctl restart golf-map
echo "== Wi-Fi helper (Settings > Wi-Fi on the screen)"
install -m 0644 "$SRC/pi/wifi_helper.py" "$DEST/wifi_helper.py"
for u in golf-map-wifi.path golf-map-wifi.service; do
  install -m 0644 "$SRC/pi/$u" "/etc/systemd/system/$u"
done
sync
systemctl daemon-reload
systemctl enable --now golf-map-wifi.path
echo "   golf-map-wifi.path: $(systemctl is-active golf-map-wifi.path)"

for i in $(seq 1 15); do
  curl -fs -o /dev/null http://127.0.0.1:8080/api/courses && break
  sleep 1
done
if curl -fs http://127.0.0.1:8080/api/courses >/dev/null; then
  echo "   map server is up"
else
  echo "   MAP SERVER NOT ANSWERING: check with: systemctl status golf-map"
fi

echo
echo "Done. Reboot so the screen loads it: sudo reboot"
echo "To undo:"
echo "  sudo rm -rf $DEST && sudo tar xzf $BACKUP/opt.tgz -C /opt && sudo cp $BACKUP/golf-map.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo reboot"
