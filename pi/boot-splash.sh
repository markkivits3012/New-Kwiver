#!/bin/bash
# Show the Kwiver logo while the Pi starts, instead of the rainbow square, the
# raspberries, the Raspberry Pi splash and the desktop. Needs no internet.
#
#   sudo bash pi/boot-splash.sh          then: sudo reboot
#   sudo bash pi/boot-splash.sh --undo   puts everything back
#
# Safe to re-run; prints what it changed. Copy the SD card first: this edits the
# boot files. If the Pi won't start afterwards, put the card in a PC and, on its
# small "bootfs" drive, copy cmdline.txt.before-splash over cmdline.txt.
#
# Five things show during a start, in this order:
#   1 rainbow square      off (disable_splash in config.txt)
#   2 the kernel's logo   ours: logo.tga inside the initramfs, asked for in
#                         cmdline.txt (what Raspberry Pi's configure-splash does)
#   3 Plymouth's splash   ours, as a theme
#   4 desktop wallpaper   ours (it shows for a moment before 5)
#   5 Chromium loading    covered by splash/cover.py, started by kiosk.sh
set -euo pipefail

R=${GOLFMAP_TEST_ROOT:-}     # only for trying this out on a copy of the files
[ -n "$R" ] || [ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
SRC=$(cd "$(dirname "$0")/.." && pwd)
IMG="$SRC/pi/splash"
BOOT=$R/boot/firmware
CFG=$BOOT/config.txt
CMD=$BOOT/cmdline.txt
KEEP=$CMD.before-splash
SHARE=$R/usr/local/share/golfmap-splash
THEME=$R/usr/share/plymouth/themes/kwiver
HOOK=$R/etc/initramfs-tools/hooks/golfmap-splash
LOGO=$R/lib/firmware/golfmap-logo.tga
MARK="# tashua-golf-map: no rainbow square at power on"
PARAMS="fullscreen_logo=1 fullscreen_logo_name=golfmap-logo.tga vt.global_cursor_default=0"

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

wallpapers() { ls "$DESK"/desktop-items-*.conf.before-splash 2>/dev/null || true; }

if [ "${1:-}" = --undo ]; then
  # cmdline.txt first: from then on nothing asks for the logo
  echo "== boot files"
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
  echo "== logo and Plymouth theme"
  if [ "$(plymouth-set-default-theme)" = kwiver ]; then
    plymouth-set-default-theme "$(cat "$SHARE/old-theme" 2>/dev/null || echo pix)"
  fi
  rm -rf "$THEME" "$HOOK" "$LOGO"
  rebuild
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

echo "== checks"
for f in kwiver-boot.png kwiver-boot.tga kwiver.plymouth kwiver.script cover.py; do
  [ -s "$IMG/$f" ] || die "missing $IMG/$f"
done
[ -s "$CFG" ] && [ -s "$CMD" ] || die "no config.txt / cmdline.txt in $BOOT"
# without the initramfs the kernel can't find the logo, and a CM5 wouldn't start at all
grep -qx 'auto_initramfs=1' "$CFG" || die "auto_initramfs=1 isn't on in $CFG"
grep -q 'root=' "$CMD" || die "$CMD doesn't look right (no root=)"
for c in update-initramfs lsinitramfs plymouth-set-default-theme; do
  command -v $c >/dev/null || die "$c not installed"
done
[ -n "$H" ] || die "no home folder for user $U"
echo "   fine; desktop user $U"

echo "== logo files -> $SHARE"
mkdir -p "$SHARE" "$THEME" "$(dirname "$HOOK")"
install -m 0644 "$IMG/kwiver-boot.png" "$IMG/cover.py" "$SHARE/"
install -m 0644 "$IMG/kwiver-boot.png" "$IMG/kwiver.plymouth" "$IMG/kwiver.script" "$THEME/"
install -m 0644 "$IMG/kwiver-boot.tga" "$LOGO"
cat > "$HOOK" <<'EOF'
#!/bin/sh
# Written by tashua-golf-map pi/boot-splash.sh: the startup logo, for the kernel
[ "$1" = prereqs ] && { echo; exit 0; }
. /usr/share/initramfs-tools/hook-functions
add_firmware golfmap-logo.tga
EOF
chmod 0755 "$HOOK"

echo "== Plymouth theme"
OLD=$(plymouth-set-default-theme)
if [ "$OLD" = kwiver ]; then
  echo "   already kwiver"
else
  echo "$OLD" > "$SHARE/old-theme"
  plymouth-set-default-theme kwiver
  echo "   was: $OLD"
fi
sync
rebuild
# The logo must really be in there before cmdline.txt asks for it.
N=0
for f in "$BOOT"/initramfs*; do
  [ -f "$f" ] || continue
  lsinitramfs "$f" > "$SHARE/list" || die "can't read $f; undo with: sudo bash $0 --undo"
  grep -q 'firmware/golfmap-logo.tga' "$SHARE/list" || die "the logo isn't in $f; undo with: sudo bash $0 --undo"
  N=$((N + 1))
done
rm -f "$SHARE/list"
[ "$N" -gt 0 ] || die "no initramfs in $BOOT; undo with: sudo bash $0 --undo"
echo "   logo is in $N initramfs file(s)"

echo "== $CMD"
# tr: it must stay one line. console=tty1 goes, or boot text prints over the logo.
NEW=
for w in $(tr -d '\r' < "$CMD"); do
  case "$w" in
    console=tty1|fullscreen_logo=*|fullscreen_logo_name=*|vt.global_cursor_default=*) ;;
    *) NEW="$NEW$w " ;;
  esac
done
NEW="$NEW$PARAMS"
if [ "$NEW" = "$(cat "$CMD")" ]; then
  echo "   already set"
else
  [ -f "$KEEP" ] || put "$KEEP" < "$CMD"
  echo "$NEW" | put "$CMD"
  echo "   now: $NEW"
  echo "   old file: $KEEP"
fi

echo "== $CFG"
if grep -qx 'disable_splash=1' "$CFG"; then
  echo "   rainbow square already off"
else
  # [all] first: the line must not land inside a [pi5]/[cm4] section
  { cat "$CFG"; printf '\n[all]\n%s\ndisable_splash=1\n' "$MARK"; } | put "$CFG"
  echo "   rainbow square off"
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
echo "Done. See it with: sudo reboot"
echo "To undo: sudo bash $0 --undo"
