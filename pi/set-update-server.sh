#!/bin/sh
# Tell the cart where the Kwiver course admin site is, for Settings > Course
# updates (see DELIVERY.md, HOSTING.md). Safe to re-run.
#
#   sudo bash pi/set-update-server.sh https://admin.example.com
#   sudo bash pi/set-update-server.sh off      # no update server
set -e
DROPIN=/etc/systemd/system/golf-map.service.d/updates.conf
[ "$(id -u)" = 0 ] || { echo "Run it with sudo."; exit 1; }
[ $# -eq 1 ] || { echo "Usage: sudo bash pi/set-update-server.sh https://<admin site> | off"; exit 1; }

if [ "$1" = off ]; then
  rm -f "$DROPIN"
  echo "Update server removed."
else
  case "$1" in
    https://*|http://*) ;;
    *) echo "Give the full address, e.g. https://admin.example.com"; exit 1 ;;
  esac
  case "$1" in *[!a-zA-Z0-9.:/_-]*) echo "Bad address: $1"; exit 1 ;; esac
  case "$1" in http://*) echo "Warning: plain http sends the cart's secret unencrypted; use https on the internet." ;; esac
  mkdir -p "$(dirname "$DROPIN")"
  printf '[Service]\nEnvironment=GOLFMAP_UPDATES_URL=%s\n' "${1%/}" > "$DROPIN"
  echo "Update server set to ${1%/} ($DROPIN)."
fi
sync
systemctl daemon-reload
systemctl restart golf-map
echo "Map server restarted: $(systemctl is-active golf-map)."
