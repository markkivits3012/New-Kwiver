#!/bin/bash
# Set (or replace) the Anthropic API key the admin site reads scorecard photos
# with. Asks for it without showing it, so it isn't left in the shell history.
# Installs the Anthropic SDK if it's missing. Safe to re-run.
#
#   sudo bash deploy/set-api-key.sh
set -euo pipefail
ENV=/etc/kwiver-admin.env
SDK=/opt/kwiver-admin-sdk   # its own folder: Ubuntu's Python packages stay as they are
[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
systemctl cat kwiver-admin >/dev/null 2>&1 || { echo "run deploy/setup-admin.sh first"; exit 1; }

if PYTHONPATH=$SDK python3 -c 'import anthropic' 2>/dev/null; then echo "== Anthropic SDK already there"; else
  echo "== installing the Anthropic SDK in $SDK"
  python3 -m pip --version >/dev/null 2>&1 || apt-get install -y -q --no-install-recommends python3-pip
  rm -rf "$SDK"
  python3 -m pip install -q --root-user-action=ignore --target "$SDK" anthropic
  chmod -R u=rwX,go=rX "$SDK"
fi
sudo -u kwiveradmin env PYTHONPATH="$SDK" python3 -c 'import anthropic; print("   version", anthropic.__version__)'

read -rsp "New Anthropic API key (nothing shows as you paste): " KEY; echo
KEY=$(printf %s "$KEY" | tr -d '[:space:]')
case "$KEY" in sk-ant-*) ;; *) echo "That isn't an Anthropic key (they start with sk-ant-). Nothing changed."; exit 1 ;; esac
case "$KEY" in *[!A-Za-z0-9_-]*) echo "The key has odd characters in it. Nothing changed."; exit 1 ;; esac

# Listing models costs nothing. The key goes in by stdin, not the command line, where ps would show it.
CODE=$(printf 'header = "x-api-key: %s"\nheader = "anthropic-version: 2023-06-01"\n' "$KEY" |
  curl -s -m 20 -o /dev/null -w '%{http_code}' -K - https://api.anthropic.com/v1/models || true)
case "$CODE" in
  200) echo "== key works" ;;
  401|403) echo "Anthropic refused that key ($CODE). Nothing changed."; exit 1 ;;
  *) echo "Couldn't check the key with Anthropic (answer: $CODE). Nothing changed."; exit 1 ;;
esac

umask 077
{ [ ! -f "$ENV" ] || grep -vE '^(ANTHROPIC_API_KEY|PYTHONPATH)=' "$ENV" || true; printf 'ANTHROPIC_API_KEY=%s\nPYTHONPATH=%s\n' "$KEY" "$SDK"; } > "$ENV.tmp"
chmod 600 "$ENV.tmp"
sync "$ENV.tmp"
mv "$ENV.tmp" "$ENV"
systemctl restart kwiver-admin
sleep 2
echo "== saved in $ENV (root only); site: $(systemctl is-active kwiver-admin)"
echo "KEY SET"
