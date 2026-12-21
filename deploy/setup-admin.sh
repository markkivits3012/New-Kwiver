#!/bin/bash
# Put the Kwiver Golf course admin site on an Ubuntu 24.04+ / Debian 12+
# server (rented, or a machine of your own), with HTTPS from Caddy (Let's Encrypt, renewed by itself). Safe to
# re-run: it's also how the site is updated (copy in a newer repo, run again).
#
#   (point a DNS A record, e.g. admin.example.com, at the server first)
#   sudo bash deploy/setup-admin.sh admin.example.com
#   sudo -u kwiveradmin python3 /opt/kwiver-admin/builder/builder.py --work /var/lib/kwiver-admin --add-user <name>
#   sudo systemctl restart kwiver-admin
#
# No domain yet: "lan" instead of the domain serves plain http to the local
# network only. Run it again with the domain later to switch to HTTPS.
#   sudo bash deploy/setup-admin.sh lan
#
# See HOSTING.md.
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then echo "run with sudo"; exit 1; fi
[ $# -eq 1 ] || { echo "Usage: sudo bash deploy/setup-admin.sh <domain, e.g. admin.example.com> | lan"; exit 1; }
DOMAIN=$1
case "$DOMAIN" in *[!a-zA-Z0-9.-]*|*..*|.*|*.|"") echo "Bad domain name: $DOMAIN"; exit 1 ;; esac
SRC=$(cd "$(dirname "$0")/.." && pwd)
DEST=/opt/kwiver-admin
[ -f "$SRC/builder/builder.py" ] && [ -d "$SRC/tools" ] && [ -d "$SRC/server" ] || { echo "not a Kwiver repo: $SRC"; exit 1; }

echo "== packages"
apt-get update -q
apt-get install -y -q python3 python3-pil caddy curl

echo "== user kwiveradmin"
if id kwiveradmin >/dev/null 2>&1; then echo "   exists"; else
  useradd --system --no-create-home --shell /usr/sbin/nologin kwiveradmin; echo "   added"; fi

echo "== code -> $DEST"
rm -rf "$DEST.new"
mkdir -p "$DEST.new"
cp -r "$SRC/builder" "$SRC/server" "$SRC/tools" "$DEST.new/"
rm -rf "$DEST.new/builder/work"   # a library copied in by mistake; the real one is /var/lib/kwiver-admin
chown -R root:root "$DEST.new"
chmod -R u=rwX,go=rX "$DEST.new"
sync
rm -rf "$DEST.old"
[ -d "$DEST" ] && mv "$DEST" "$DEST.old"
mv "$DEST.new" "$DEST"
rm -rf "$DEST.old"
echo "   from $(cd "$SRC" && git log -1 --format='%h %s' 2>/dev/null || echo "$SRC")"

echo "== service kwiver-admin"
install -m 0644 "$SRC/deploy/kwiver-admin.service" /etc/systemd/system/kwiver-admin.service
[ "$DOMAIN" != lan ] || sed -i 's/ --hosted / --hosted --http /' /etc/systemd/system/kwiver-admin.service
systemctl daemon-reload
systemctl enable kwiver-admin >/dev/null 2>&1
systemctl restart kwiver-admin
echo "   $(systemctl is-active kwiver-admin)"

echo "== web server: Caddy for $DOMAIN"
CF=/etc/caddy/Caddyfile
WANT="# Written by Kwiver deploy/setup-admin.sh
$DOMAIN {
	encode gzip
	# course files from the admin page's import can be large
	request_body {
		max_size 320MB
	}
	reverse_proxy 127.0.0.1:8090
}"
if [ "$DOMAIN" = lan ]; then
  # not encrypted, so refuse the internet even if the router forwards port 80
  # CF-Connecting-IP is stripped: only a Cloudflare Tunnel (straight to 8090)
  # may tell the site a visitor's address that way
  WANT="# Written by Kwiver deploy/setup-admin.sh
:80 {
	@outside not remote_ip private_ranges
	respond @outside 403
	encode gzip
	request_body {
		max_size 320MB
	}
	reverse_proxy 127.0.0.1:8090 {
		header_up -CF-Connecting-IP
	}
}"
fi
if [ -f "$CF" ] && ! grep -q "Written by Kwiver" "$CF" && grep -qv '^\s*\(#.*\)\?$' "$CF" && ! grep -q "file_server" "$CF"; then
  # someone else's Caddyfile: don't overwrite it
  echo "   $CF has other sites in it; add this block to it yourself, then: systemctl reload caddy"
  echo "$WANT"
else
  if [ "$(cat "$CF" 2>/dev/null)" != "$WANT" ]; then
    if [ -f "$CF" ] && ! grep -q "Written by Kwiver" "$CF"; then cp "$CF" "$CF.before-kwiver"; fi
    printf '%s\n' "$WANT" > "$CF"
    echo "   wrote $CF"
  else
    echo "   unchanged"
  fi
  systemctl enable caddy >/dev/null 2>&1
  systemctl reload caddy 2>/dev/null || systemctl restart caddy
fi

echo "== check"
for i in $(seq 1 15); do curl -fs -o /dev/null http://127.0.0.1:8090/api/me && break; sleep 1; done
if curl -fs -o /dev/null http://127.0.0.1:8090/api/me; then echo "   site answers on 127.0.0.1:8090"
else echo "   SITE NOT ANSWERING: journalctl -u kwiver-admin -n 50"; fi
if ! ls /var/lib/kwiver-admin/users.json >/dev/null 2>&1; then
  echo "   no accounts yet: sudo -u kwiveradmin python3 $DEST/builder/builder.py --work /var/lib/kwiver-admin --add-user <name>"
  echo "   then: sudo systemctl restart kwiver-admin"
fi
echo
if [ "$DOMAIN" = lan ]; then
  echo "Done. On this network, open http://$(hostname -I | awk '{print $1}')"
  echo "Not encrypted and local only. For carts elsewhere: get a domain, then run this again with it."
  exit 0
fi
echo "Done. Open https://$DOMAIN (the certificate can take a minute the first time)."
echo "Ports 80 and 443 must be open to the internet (and 22 for you)."
