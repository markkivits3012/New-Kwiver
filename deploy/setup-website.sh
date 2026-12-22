#!/bin/bash
# Put the Kwiver Golf website (website/) on the machine that already runs the
# course admin site (setup-admin.sh). Safe to re-run: it's also how the website
# is updated. It listens on 127.0.0.1:8100 only; the Cloudflare Tunnel brings
# visitors to it (HOSTING.md, "The Kwiver website").
#
#   sudo bash deploy/setup-website.sh [contact email to show on the public page]
#
# The first run makes the website's key on the admin site and restarts it
# (everyone signed in there signs in again), and asks for the first staff account.
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then echo "run with sudo"; exit 1; fi
SRC=$(cd "$(dirname "$0")/.." && pwd)
DEST=/opt/kwiver-website
STATE=/var/lib/kwiver-website
ENV=/etc/kwiver-website.env
ADMIN=/opt/kwiver-admin/builder/builder.py
[ -f "$SRC/website/website.py" ] || { echo "not a Kwiver repo: $SRC"; exit 1; }
[ -f "$ADMIN" ] || { echo "the admin site isn't here: run deploy/setup-admin.sh first"; exit 1; }
grep -q -- "--new-site-key" "$ADMIN" || { echo "the admin site is too old: run deploy/setup-admin.sh again first"; exit 1; }
CONTACT=${1:-}
case "$CONTACT" in ""|*[!a-zA-Z0-9.@_+-]*) [ -z "$CONTACT" ] || { echo "Bad email address: $CONTACT"; exit 1; } ;; esac

echo "== user kwiverweb"
if id kwiverweb >/dev/null 2>&1; then echo "   exists"; else
  useradd --system --no-create-home --shell /usr/sbin/nologin kwiverweb; echo "   added"; fi

echo "== code -> $DEST"
rm -rf "$DEST.new"
mkdir -p "$DEST.new"
cp -r "$SRC/website/website.py" "$SRC/website/web" "$DEST.new/"
chown -R root:root "$DEST.new"
chmod -R u=rwX,go=rX "$DEST.new"
sync
rm -rf "$DEST.old"
[ ! -d "$DEST" ] || mv "$DEST" "$DEST.old"
mv "$DEST.new" "$DEST"
rm -rf "$DEST.old"
install -d -o kwiverweb -g kwiverweb -m 0700 "$STATE"

echo "== settings $ENV"
[ -f "$ENV" ] || install -m 0600 /dev/null "$ENV"
if grep -q '^KWIVER_SITE_KEY=.' "$ENV"; then
  echo "   keeping the site key"
else
  # the key is on a line of its own, indented
  KEY=$(sudo -u kwiveradmin python3 -B "$ADMIN" --work /var/lib/kwiver-admin --new-site-key | sed -n 's/^    \([A-Za-z0-9_-]\{40,\}\)$/\1/p')
  [ -n "$KEY" ] || { echo "   couldn't make a site key"; exit 1; }
  echo "KWIVER_SITE_KEY=$KEY" >> "$ENV"
  systemctl restart kwiver-admin
  echo "   made a site key; admin site restarted: $(systemctl is-active kwiver-admin)"
fi
if [ -n "$CONTACT" ]; then
  sed -i '/^KWIVER_CONTACT=/d' "$ENV"
  echo "KWIVER_CONTACT=$CONTACT" >> "$ENV"
  echo "   contact: $CONTACT"
fi

if [ ! -s "$STATE/owners.json" ]; then
  echo "== first staff account (makes invite links for owners)"
  read -r -p "   Your email: " EMAIL
  read -r -p "   Your name: " NAME
  sudo -u kwiverweb python3 -B "$DEST/website.py" --work "$STATE" --add-staff "$EMAIL" "$NAME"
fi

echo "== service kwiver-website"
install -m 0644 "$SRC/deploy/kwiver-website.service" /etc/systemd/system/kwiver-website.service
systemctl daemon-reload
systemctl enable kwiver-website >/dev/null 2>&1
systemctl restart kwiver-website

echo "== check"
OK=
for i in $(seq 1 15); do OK=$(curl -fs http://127.0.0.1:8100/api/info) && break; sleep 1; done
if [ -z "$OK" ]; then echo "   NOT ANSWERING: journalctl -u kwiver-website -n 50"; exit 1; fi
echo "   website answers on 127.0.0.1:8100"
# the admin site restarted a moment ago; ask it with the key, kept off the command line
for i in $(seq 1 15); do
  CODE=$(sed -n 's/^KWIVER_SITE_KEY=\(.*\)/header = "Authorization: Kwiver-Site \1"/p' "$ENV" \
         | curl -s -o /dev/null -w '%{http_code}' -K - http://127.0.0.1:8090/api/site/courses || true)
  [ "$CODE" = 000 ] || break; sleep 1
done
if [ "$CODE" = 200 ]; then echo "   admin site accepts its key"
else echo "   ADMIN SITE REFUSED THE KEY ($CODE): delete the KWIVER_SITE_KEY line in $ENV and run this again"; exit 1; fi
echo
echo "WEBSITE READY. Next: the tunnel routes for kwivergolf.com (HOSTING.md, \"The Kwiver website\")."
