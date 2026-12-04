#!/bin/bash
# Wi-Fi link to the handheld remote, and its pairing key.
#
#   sudo bash pi/hotspot.sh                         # set up (or check) the link
#   sudo bash pi/hotspot.sh /media/fampi/7CC9-3CC7  # also write the pairing line to the stick
#   sudo bash pi/hotspot.sh off                     # stop joining the remote
#
# The remote runs a small WPA2 network (channel 11) and the Pi joins it as
# 10.42.0.1; the remote is 10.42.0.2 and sends to UDP 8091 (remote/PROTOCOL.md).
# It used to be the other way round, but the Pi's Wi-Fi chip made a poor hotspot
# (WPA3 replies never sent, stale stations that locked the remote out until a
# restart); as a client it's solid. This script makes the network name, password
# and key, and the remote takes them from the PAIR line.
#
# A timer joins the remote's network whenever it's in range, even if the Pi is on
# another Wi-Fi (home, office) at the time; with the remote off, the Pi keeps its
# other Wi-Fi.
#
# Safe to re-run: keeps the network name, password and pairing key, so a paired
# remote stays paired. Delete /var/lib/golf-map/remote.key and re-run to make a
# new key (then pair the remote again).
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then echo "run with sudo"; exit 1; fi
command -v nmcli >/dev/null || { echo "NetworkManager (nmcli) not found"; exit 1; }
CON=golfmap-remote
OLD=golfmap-hotspot          # the Pi's own hotspot, before the swap
IFACE=wlan0
STATE=/var/lib/golf-map
KEY=$STATE/remote.key
HELPER=/usr/local/sbin/golfmap-remote-wifi
UNIT=golfmap-remote-wifi

has_con() { nmcli -t -f NAME connection show | grep -qx "$1"; }

if [ "${1:-}" = "off" ]; then
  systemctl disable --now "$UNIT.timer" >/dev/null 2>&1 || true
  if has_con "$CON"; then
    nmcli connection modify "$CON" connection.autoconnect no
    nmcli connection down "$CON" >/dev/null 2>&1 || true
    echo "stopped joining the remote. Turn it back on with: sudo bash pi/hotspot.sh"
  else
    echo "no remote link set up; nothing to do"
  fi
  exit 0
fi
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

echo "== the remote's network"
if has_con "$CON"; then
  SRC=$CON
elif has_con "$OLD"; then
  SRC=$OLD                   # same name and password as the old hotspot: the remote stays paired
fi
if [ -n "${SRC:-}" ]; then
  SSID=$(nmcli -g 802-11-wireless.ssid connection show "$SRC")
  PASS=$(nmcli -s -g 802-11-wireless-security.psk connection show "$SRC")
  echo "   kept network $SSID and its password"
else
  MAC=$(tr -d ':' < "/sys/class/net/$IFACE/address" 2>/dev/null || echo 0000)
  SSID="golfmap-${MAC: -4}"
  PASS=$(tr -dc 'a-km-np-z2-9' < /dev/urandom | head -c 12)  # no l, o, 0, 1: easy to type
  echo "   new network $SSID"
fi
if has_con "$OLD"; then
  nmcli connection delete "$OLD" >/dev/null
  echo "   removed the Pi's old hotspot ($OLD)"
fi
rfkill unblock wifi 2>/dev/null || true
nmcli connection delete "$CON" >/dev/null 2>&1 || true
# Fixed address, no gateway: the remote's network never becomes the default route.
nmcli connection add type wifi ifname "$IFACE" con-name "$CON" ssid "$SSID" \
  wifi-sec.key-mgmt wpa-psk wifi-sec.psk "$PASS" \
  ipv4.method manual ipv4.addresses 10.42.0.1/24 ipv4.never-default yes ipv6.method disabled \
  connection.autoconnect yes connection.autoconnect-priority 100 connection.autoconnect-retries 0 \
  802-11-wireless.powersave disable >/dev/null
echo "   the Pi joins $SSID as 10.42.0.1 when the remote is on"

echo "== timer: join the remote when it's in range"
cat > "$HELPER" <<'EOF'
#!/bin/sh
# Run by golfmap-remote-wifi.timer (pi/hotspot.sh): NetworkManager won't leave
# another Wi-Fi for the remote, and backs off scanning when nothing is in range.
CON=golfmap-remote
nmcli -t -f NAME connection show --active | grep -qx "$CON" && exit 0
SSID=$(nmcli -g 802-11-wireless.ssid connection show "$CON") || exit 0
# Only when it's in range.
nmcli -t -f SSID device wifi list --rescan yes 2>/dev/null | grep -qxF "$SSID" || exit 0
# Leave the other Wi-Fi first and give the chip a moment: going straight from
# one network to the remote, the Pi's chip is still tied to the old access point
# and every try is refused (status 16, from the old network's BSSID).
if nmcli -t -f DEVICE,STATE device | grep -qx "wlan0:connected"; then
  nmcli device disconnect wlan0 >/dev/null 2>&1
  sleep 3
fi
if ! nmcli --wait 20 connection up "$CON" >/dev/null 2>&1; then
  # let NetworkManager go back to the home Wi-Fi; the next run tries again
  nmcli device set wlan0 autoconnect yes >/dev/null 2>&1
fi
exit 0
EOF
chmod 755 "$HELPER"
cat > "/etc/systemd/system/$UNIT.service" <<EOF
[Unit]
Description=Join the golf remote's Wi-Fi when it's in range
After=NetworkManager.service

[Service]
Type=oneshot
ExecStart=$HELPER
EOF
cat > "/etc/systemd/system/$UNIT.timer" <<EOF
[Unit]
Description=Join the golf remote's Wi-Fi when it's in range

[Timer]
OnBootSec=20
OnUnitActiveSec=20

[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now "$UNIT.timer" >/dev/null 2>&1
echo "   $UNIT.timer on (every 20 s)"
"$HELPER"
if nmcli -t -f NAME connection show --active | grep -qx "$CON"; then
  echo "   joined the remote now"
else
  echo "   remote not in range yet (switch it on; the Pi joins within about 20 s)"
fi

LINE="PAIR $SSID $PASS $(cat "$KEY")"
if [ -n "$OUT" ]; then
  printf '%s\n' "$LINE" > "$OUT/golfmap-remote.txt"
  sync
  echo "   wrote the pairing line to $OUT/golfmap-remote.txt"
fi
echo
echo "Pair the remote (remote/README.md): send it this line over USB serial:"
echo "  $LINE"
echo "The map server picks the key up by itself within a few seconds."
