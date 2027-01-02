#!/bin/bash
# The GPS, the remote's radio bridge and the motor controller on the Pi's GPIO
# header instead of USB (the USB 3 ports' noise drowns the GPS). The GPS and
# bridge use pins 27-40, chosen when the old 5" screen covered pins 1-26 (the 7" DSI screen uses its ribbon
# and leaves the whole header free):
#
#   GPS on UART5     GPS TX -> pin 33 (GPIO13)   GPS RX -> pin 32 (GPIO12)
#                    GPS GND -> pin 34
#   bridge on UART2  bridge TX -> pin 28 (GPIO1) bridge RX -> pin 27 (GPIO0)
#                    bridge GND -> pin 30        (wiring: bridge/README.md)
#   motors on UART3  S3 GPIO17 -> pin 29 (GPIO5) S3 GPIO18 -> pin 7 (GPIO4)
#                    S3 GND -> pin 9             (wiring: motor/README.md)
#   GPS compass, I2C GPS SDA -> pin 3 (GPIO2)    GPS SCL -> pin 5 (GPIO3)
#                    (ground through the GPS's pin 34; check: python3 server/compass.py)
#
# Grounds go to the Pi too, also when the 5 V comes from elsewhere. gpsd reads
# /dev/gps-uart; the map server finds /dev/golfmap-bridge and /dev/golfmap-motor
# by itself.
#
#   sudo bash pi/gpio-serial.sh
#   sudo reboot
#
# The cart's GPS (Beitian BK-880) talks at 115200 baud, and gpsd doesn't find
# that speed on this UART by itself (it sits at 9600, hearing nothing), so gpsd
# is told. For a GPS at another speed: sudo GPS_BAUD=9600 bash pi/gpio-serial.sh
#
# Safe to re-run; prints what it changed.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }

CFG=/boot/firmware/config.txt
RULE=/etc/udev/rules.d/99-golf-map-serial.rules
GPS_BAUD=${GPS_BAUD:-115200}
REBOOT=0

# add_cfg <line> <comment>: append under [all] unless the line is already there
add_cfg() {
  if grep -qx "$1" "$CFG"; then
    echo "   $1: already on"
  else
    [ -f "$CFG.golfmap-bak" ] || cp "$CFG" "$CFG.golfmap-bak"
    # [all] first: the line must not land inside a [pi5]/[cm4] section
    printf '\n[all]\n# tashua-golf-map: %s\n%s\n' "$2" "$1" >> "$CFG"
    echo "   added $1 (old file: $CFG.golfmap-bak)"
    REBOOT=1
  fi
}

echo "== $CFG"
add_cfg "dtoverlay=uart5" "GPS on UART5 (pins 32/33)"
add_cfg "dtoverlay=uart2" "radio bridge on UART2 (pins 27/28)"
add_cfg "dtoverlay=uart3" "motor controller on UART3 (pins 7/29)"
add_cfg "dtparam=i2c_arm=on" "I2C for the GPS's compass (pins 3/5)"
# Pins 27/28 are the HAT EEPROM's: at boot the firmware probes them for one,
# which would put junk on the bridge's line.
add_cfg "force_eeprom_read=0" "no HAT EEPROM probe on pins 27/28 (the bridge's)"
# The old Elecrow 5" screen's touch overlay holds GPIO25 and SPI CE1 (pins 22
# and 26). A 7" DSI screen does its touch over the ribbon, so with one plugged
# in the overlay is switched off (kept as a comment).
if grep -q '^dtoverlay=ads7846' "$CFG"; then
  if grep -qs '^connected' /sys/class/drm/card*-DSI-*/status; then
    cp "$CFG" "$CFG.golfmap-bak-ads7846"
    sed -i 's/^dtoverlay=ads7846.*/# tashua-golf-map: off, the 7" DSI screen does touch over its ribbon\n#&/' "$CFG"
    echo "   old 5\" screen's touch overlay (ads7846) off (old file: $CFG.golfmap-bak-ads7846)"
    REBOOT=1
  else
    echo "   ads7846 touch overlay kept: no DSI screen connected"
  fi
fi

echo "== /dev/gps-uart, /dev/golfmap-bridge, /dev/golfmap-motor ($RULE)"
# By the UART's address, not ttyAMAn: the numbering shifts with other UARTs.
NEW='# Written by tashua-golf-map pi/gpio-serial.sh
# UART5 (GPIO12/13): the GPS
SUBSYSTEM=="tty", KERNELS=="fe201a00.serial", SYMLINK+="gps-uart", GROUP="dialout", MODE="0660"
# UART2 (GPIO0/1): the remote'"'"'s radio bridge
SUBSYSTEM=="tty", KERNELS=="fe201400.serial", SYMLINK+="golfmap-bridge", GROUP="dialout", MODE="0660"
# UART3 (GPIO4/5): the motor controller
SUBSYSTEM=="tty", KERNELS=="fe201600.serial", SYMLINK+="golfmap-motor", GROUP="dialout", MODE="0660"'
if [ -f "$RULE" ] && [ "$(cat "$RULE")" = "$NEW" ]; then
  echo "   unchanged"
else
  printf '%s\n' "$NEW" > "$RULE"
  udevadm control --reload-rules
  udevadm trigger --subsystem-match=tty --action=change
  echo "   written"
fi

echo "== gpsd -> /dev/gps-uart at $GPS_BAUD baud"
OPTS="-n -s $GPS_BAUD"
if grep -q '^DEVICES="/dev/gps-uart"' /etc/default/gpsd 2>/dev/null &&
   grep -qx "GPSD_OPTIONS=\"$OPTS\"" /etc/default/gpsd; then
  echo "   already"
else
  OLD=$(sed -n 's/^DEVICES="\(.*\)"/\1/p' /etc/default/gpsd 2>/dev/null || true)
  OLDOPTS=$(sed -n 's/^GPSD_OPTIONS="\(.*\)"/\1/p' /etc/default/gpsd 2>/dev/null || true)
  cat > /etc/default/gpsd <<EOF
# Written by tashua-golf-map pi/gpio-serial.sh
DEVICES="/dev/gps-uart"
GPSD_OPTIONS="$OPTS"
USBAUTO="true"
EOF
  echo "   was: ${OLD:-none} (${OLDOPTS:-no options})"
  # both: the socket alone would start gpsd again with its old options
  systemctl stop gpsd.socket gpsd || true
  systemctl start gpsd.socket gpsd || true
fi

sync  # config.txt and the udev rules on disk before the reboot this asks for

for d in /dev/gps-uart /dev/golfmap-bridge /dev/golfmap-motor; do
  [ -e "$d" ] && echo "$d -> $(readlink -f "$d")"
done
if [ "$REBOOT" = 1 ] || [ ! -e /dev/gps-uart ] || [ ! -e /dev/golfmap-bridge ] || [ ! -e /dev/golfmap-motor ]; then
  echo "Reboot to switch the UARTs on: sudo reboot"
fi
