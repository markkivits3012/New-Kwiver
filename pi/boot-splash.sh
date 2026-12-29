#!/bin/bash
# Show the Kwiver logo while the Pi starts, instead of the rainbow square, the
# raspberries, the Raspberry Pi splash and the desktop. Needs no internet.
#
#   sudo bash pi/boot-splash.sh          set it up, for one trial start:
#   sudo reboot "0 tryboot"              the trial. If it fails, unplug the Pi and
#                                        plug it in: it starts the old way again
#   sudo bash pi/boot-splash.sh --keep   after a good trial: use it from now on
#   sudo bash pi/boot-splash.sh --undo   puts everything back
#
# Safe to re-run; prints what it changed. Copy the SD card first: this edits the
# boot files. If the Pi won't start after --keep, put the card in a PC and, on its
# small "bootfs" drive, copy cmdline.txt.before-splash over cmdline.txt, then add
# " plymouth.enable=0" to the end of its one line.
#
# What shows during a start, in this order:
#   1 rainbow square      off (disable_splash in config.txt)
#   2 startup text        mostly off ("quiet"), then covered by our logo:
#                         splash/hold.py paints it until the desktop is up
#   3 Plymouth's splash   off (plymouth.enable=0). The first version gave it our
#                         logo as a theme, and it crashed (Dec 29 2026).
#   4 desktop wallpaper   ours (it shows for a moment before 5)
#   5 Chromium loading    covered by splash/cover.py, started by kiosk.sh
#
# The kernel can draw a logo itself, earlier (fullscreen_logo=1, what Raspberry Pi's
# configure-splash uses). Not on kernels before Oct 18 2026: it draws from memory it
# has already freed, and a trial with it never came up (Dec 29 2026).
set -euo pipefail

R=${GOLFMAP_TEST_ROOT:-}     # only for trying this out on a copy of the files
[ -n "$R" ] || [ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
SRC=$(cd "$(dirname "$0")/.." && pwd)
IMG="$SRC/pi/splash"
BOOT=$R/boot/firmware
CFG=$BOOT/config.txt
CMD=$BOOT/cmdline.txt
KEEP=$CMD.before-splash
TRY=$BOOT/cmdline-logo.txt     # the trial's cmdline.txt, named in tryboot.txt,
TRYCFG=$BOOT/tryboot.txt      # which the Pi reads instead of config.txt, once
SHARE=$R/usr/local/share/golfmap-splash
THEME=$R/usr/share/plymouth/themes/kwiver
HOOK=$R/etc/initramfs-tools/hooks/golfmap-splash
UNIT=$R/etc/systemd/system/golfmap-splash.service
WANT=$R/etc/systemd/system/sysinit.target.wants/golfmap-splash.service
LOGO=$R/lib/firmware/golfmap-logo.tga    # HOOK and LOGO: earlier versions only
MARK="# tashua-golf-map: no rainbow square at power on"
PARAMS="quiet vt.global_cursor_default=0 plymouth.enable=0 golfmap.logo=1"
JCONF=$R/etc/systemd/journald.conf.d/zz-golfmap-trial.conf

U=${SUDO_USER:-$(stat -c %U "$SRC")}
H=$(getent passwd "$U" | cut -d: -f6)
DESK=$R$H/.config/pcmanfm/default

die() { echo "STOPPED: $*"; exit 1; }

# put <file>: replace it with stdin in one step, so a power cut can't leave half
put() {
  cat > "$1.new"
  [ -s "$1.new" ] || { rm -f "$1.new"; die "would have written an empty $1"; }
  sync "$1.new"
  mv "$1.new" "$1"
  sync
}

rebuild() {
  echo "   rebuilding the initramfs (a minute or so)"
  update-initramfs -u -k all
  sync
}

# the first version's Plymouth theme: put the old one back
no_theme() {
  if [ "$(plymouth-set-default-theme)" = kwiver ]; then
    plymouth-set-default-theme "$(cat "$SHARE/old-theme" 2>/dev/null || echo pix)"
    echo "   Plymouth theme back to $(plymouth-set-default-theme)"
  fi
  rm -rf "$THEME" "$SHARE/old-theme"
}

# earlier versions' logo for the kernel, inside the initramfs
no_kernel_logo() {
  [ -e "$HOOK" ] || [ -e "$LOGO" ] || return 0
  rm -f "$HOOK" "$LOGO"
  echo "   taking the kernel's logo out"
  rebuild
}

# The Pi keeps its log in memory; during a trial keep it on the card, so a failed
# one can be looked into. log_on_card on|off
log_on_card() {
  if [ "$1" = on ]; then
    mkdir -p "$(dirname "$JCONF")"
    printf '[Journal]\nStorage=persistent\nSyncIntervalSec=2s\nSystemMaxUse=50M\n' > "$JCONF"
  else
    [ -e "$JCONF" ] || return 0
    rm -f "$JCONF"
  fi
  [ -n "$R" ] || { systemctl restart systemd-journald && journalctl --flush; } || true
  echo "   log on the card: $1"
}

wallpapers() { ls "$DESK"/desktop-items-*.conf.before-splash 2>/dev/null || true; }

if [ "${1:-}" = --undo ]; then
  # cmdline.txt first: from then on nothing asks for the logo
  echo "== boot files"
  rm -f "$TRYCFG" "$TRY"
  if [ -f "$KEEP" ]; then
    put "$CMD" < "$KEEP"
    rm -f "$KEEP"
    echo "   cmdline.txt put back"
  else
    echo "   cmdline.txt: nothing to undo"
  fi
  if grep -qxF "$MARK" "$CFG"; then
    grep -vxF "$MARK" "$CFG" | grep -vx 'disable_splash=1' | put "$CFG"
    echo "   rainbow square back on"
  fi
  echo "== logo"
  no_theme
  rm -f "$WANT" "$UNIT"
  no_kernel_logo
  log_on_card off
  echo "== desktop"
  for f in $(wallpapers); do
    # an empty copy means there was no file before
    if [ -s "$f" ]; then mv "$f" "${f%.before-splash}"; else rm -f "$f" "${f%.before-splash}"; fi
    echo "   wallpaper put back: $(basename "${f%.before-splash}")"
  done
  rm -rf "$SHARE"     # kiosk.sh shows the cover only if this is there
  sync
  echo
  echo "Done. sudo reboot"
  exit 0
fi

if [ "${1:-}" = --keep ]; then
  [ -s "$TRY" ] || die "no trial set up; run this without --keep first"
  # the running system must be the trial, or nobody has seen it start
  grep -qF "$PARAMS" "$R/proc/cmdline" ||
    die 'this start was not the trial. Run: sudo reboot "0 tryboot"'
  # ...of what is set up now, and the map must have opened
  [ "$(awk '/^btime/ {print $2}' "$R/proc/stat")" -gt "$(stat -c %Y "$TRY")" ] ||
    die 'set up again since this start. Run: sudo reboot "0 tryboot"'
  [ -n "$R" ] || pgrep -f -- '--kiosk http' >/dev/null || die "the map isn't open, so this trial wasn't a good one"
  [ -f "$KEEP" ] || put "$KEEP" < "$CMD"
  put "$CMD" < "$TRY"
  rm -f "$TRYCFG" "$TRY"
  log_on_card off
  sync
  echo "The logo is now used at every start (old file: $KEEP)"
  exit 0
fi
[ $# -eq 0 ] || die "unknown option $1"

echo "== checks"
for f in kwiver-boot.png kwiver-boot.tga cover.py hold.py golfmap-splash.service; do
  [ -s "$IMG/$f" ] || die "missing $IMG/$f"
done
[ -s "$CFG" ] && [ -s "$CMD" ] || die "no config.txt / cmdline.txt in $BOOT"
grep -q 'root=' "$CMD" || die "$CMD doesn't look right (no root=)"
for c in update-initramfs plymouth-set-default-theme; do
  command -v $c >/dev/null || die "$c not installed"
done
[ -n "$H" ] || die "no home folder for user $U"
echo "   fine; desktop user $U"

echo "== logo files -> $SHARE"
mkdir -p "$SHARE" "$(dirname "$WANT")"
install -m 0644 "$IMG/kwiver-boot.png" "$IMG/kwiver-boot.tga" "$IMG/cover.py" "$IMG/hold.py" "$SHARE/"
install -m 0644 "$IMG/golfmap-splash.service" "$UNIT"
ln -sfn /etc/systemd/system/golfmap-splash.service "$WANT"
no_theme
no_kernel_logo
sync

echo "== $CFG"
if grep -qx 'disable_splash=1' "$CFG"; then
  echo "   rainbow square already off"
else
  # [all] first: the line must not land inside a [pi5]/[cm4] section
  { cat "$CFG"; printf '\n[all]\n%s\ndisable_splash=1\n' "$MARK"; } | put "$CFG"
  echo "   rainbow square off"
fi

echo "== trial start"
# From the untouched file if there is one: cmdline.txt may have been repaired by hand.
FROM=$CMD
[ -f "$KEEP" ] && FROM=$KEEP
# tr: it must stay one line. console=tty1 must stay, and last: Raspberry Pi's tool
# drops it, but with the serial port off (no enable_uart) that leaves the system no
# console at all, and this Pi didn't start (Dec 29 2026).
NEW=
for w in $(tr -d '\r' < "$FROM"); do
  case "$w" in
    console=tty1|quiet|loglevel=*|splash|plymouth.*|fullscreen_logo=*|fullscreen_logo_name=*|vt.global_cursor_default=*|golfmap.logo=*) ;;
    *) NEW="$NEW$w " ;;
  esac
done
NEW="${NEW}console=tty1 $PARAMS"
if [ "$NEW" = "$(cat "$CMD")" ]; then
  TRIAL=
  rm -f "$TRYCFG" "$TRY"
  log_on_card off
  echo "   not needed: the logo is already used at every start"
else
  TRIAL=1
  echo "$NEW" | put "$TRY"
  { cat "$CFG"; printf '\n[all]\ncmdline=%s\n' "$(basename "$TRY")"; } | put "$TRYCFG"
  echo "   $TRY: $NEW"
  echo "   cmdline.txt not changed"
  log_on_card on
fi

echo "== desktop wallpaper"
mkdir -p "$DESK"
FROM=$R/etc/xdg/pcmanfm/default/desktop-items-0.conf
for s in "$R"/sys/class/drm/card*-*/status; do
  [ "$(cat "$s" 2>/dev/null)" = connected ] || continue
  m=$(basename "$(dirname "$s")"); m=${m#card*-}      # card1-DSI-1 -> DSI-1
  f=$DESK/desktop-items-$m.conf
  if [ ! -e "$f.before-splash" ]; then
    if [ -s "$f" ]; then cp "$f" "$f.before-splash"; else : > "$f.before-splash"; fi
  fi
  [ -s "$f" ] || cp "$FROM" "$f"
  sed -i -e "s|^wallpaper=.*|wallpaper=/usr/local/share/golfmap-splash/kwiver-boot.png|" \
         -e 's|^wallpaper_mode=.*|wallpaper_mode=center|' \
         -e 's|^desktop_bg=.*|desktop_bg=#16264A|' \
         -e 's|^show_trash=.*|show_trash=0|' -e 's|^show_mounts=.*|show_mounts=0|' "$f"
  echo "   $m"
done
[ -n "$R" ] || chown -R "$U:" "$H/.config/pcmanfm"

echo "== kiosk launcher"
if [ -d "$R/opt/tashua-golf-map" ]; then
  install -m 0755 "$SRC/pi/kiosk.sh" "$R/opt/tashua-golf-map/kiosk.sh"
  echo "   installed"
fi
sync

echo
if [ -n "$TRIAL" ]; then
  echo 'Done. Try it once with:  sudo reboot "0 tryboot"'
  echo "If it doesn't start, unplug the Pi and plug it back in: it starts the old way."
  echo "If it does, keep it with: sudo bash $0 --keep"
else
  echo "Done. See it with: sudo reboot"
fi
echo "To undo: sudo bash $0 --undo"
