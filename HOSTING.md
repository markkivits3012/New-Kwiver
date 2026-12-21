# Hosting the course admin site

The Kwiver Golf course admin site (`builder/`) on a small Linux server, so carts
on any Wi-Fi or phone hotspot can fetch their courses (Settings › Course
updates, [DELIVERY.md](DELIVERY.md)). Courses are built, edited and published
there too: one library for everyone.

```
 cart ──HTTPS──> Caddy (:443, certificate from Let's Encrypt) ──> builder.py --hosted (127.0.0.1:8090)
                                                                    /var/lib/kwiver-admin: library, accounts, carts
```

## What you need

- A VPS, or a machine of your own, with **Ubuntu 24.04+ or Debian 12+**, 2 GB RAM (course builds use it),
  20 GB disk. Any provider (Hetzner, DigitalOcean, AWS Lightsail, ...).
  Open ports **22, 80, 443** (80 is only for the certificate).
- A **subdomain** you own, e.g. `admin.example.com`, with a DNS **A record**
  pointing at the server's address. Set it before step 2: Caddy needs it to
  get the certificate.

**On a machine of your own:** reserve its address in the router. Without a
domain, use `lan` in place of the domain in step 2: plain http, not encrypted,
and refused to anyone outside the local network. To reach carts elsewhere:
point the domain at your internet address, forward ports **80 and 443** (not
22) from the router to the machine, and run step 2 again with the domain.
Ubuntu Desktop needs `sudo apt install openssh-server` first.

At home, in this order:

1. Compare the router's WAN address with what `curl -4 https://api.ipify.org`
   prints on the machine. Different: the provider shares one address between
   customers, forwarding can't work, use a tunnel or a VPS instead.
2. Router: reserve the machine's address, forward TCP 80 and 443 to it. Not 22.
3. DNS: add an **A record** for the subdomain with that WAN address (TTL 600).
   Leave the domain's other records alone (website, email).
4. When `nslookup admin.example.com` gives the WAN address:
   `sudo bash kwiver/deploy/setup-admin.sh admin.example.com`.
5. Check it from a phone with Wi-Fi off. Some routers can't open their own
   outside address from inside: then add the machine's local address and the
   name to `/etc/hosts` on the computers (and carts) at home.
6. Point the carts at `https://admin.example.com` (step 4 below).

A home address can change; the A record must then change with it.

### At home without opening ports: Cloudflare Tunnel

What we use for `admin.kwivergolf.com` (DNS moved from GoDaddy to Cloudflare,
Dec 2026). A program on the machine (`cloudflared`) connects **out** to
Cloudflare; visitors to `https://admin.kwivergolf.com` come down that
connection. No ports forwarded, the home address stays hidden, it keeps working
when the address changes or the provider shares one, and Cloudflare provides
the HTTPS certificate. Free.

```
 cart / phone ──HTTPS──> Cloudflare ──tunnel──> cloudflared ──> builder.py (127.0.0.1:8090)
 at home: browser ──http──> Caddy :80 (local network only) ──> builder.py
```

Leave the site set up with `lan` (step 2): Caddy keeps serving the home network
over http, and the site marks its sign-in cookie secure for those who come in
over HTTPS. Through the tunnel it takes each visitor's address from
Cloudflare's `CF-Connecting-IP` header (Caddy strips that header), so ten wrong
passwords lock out that visitor, not everyone.

1. **Note the domain's DNS records at GoDaddy** (Domain › DNS): the website's
   A/CNAME records, and for email the MX, TXT (SPF, verification) and any
   autodiscover / DKIM CNAMEs. A screenshot is enough.
2. **Cloudflare:** sign up (free), Add a domain, `kwivergolf.com`, Free plan.
   It reads the records from GoDaddy: compare with step 1 and add any it
   missed, **email ones especially**. Leave records it calls "proxied" for the
   website as they are.
3. **GoDaddy:** if DNSSEC is on for the domain, turn it off first. Then
   Domain › Nameservers › Change › "I'll use my own", enter Cloudflare's two
   (shown in step 2). The domain stays registered at GoDaddy; only who answers
   for its names moves. Cloudflare emails when it's active (minutes to a day).
   The website and email should carry on; check both.
4. **Tunnel:** Cloudflare dashboard › Zero Trust › Networks › Tunnels ›
   Create a tunnel › Cloudflared, name it `kwiver-admin`. Pick Debian /
   64-bit: it shows an install command with a long token. Run it on the
   machine (it installs `cloudflared` as a service that starts at boot). The
   tunnel shows **Healthy**.
5. **Public hostname** on the tunnel: subdomain `admin`, domain
   `kwivergolf.com`, service **HTTP**, URL `127.0.0.1:8090`. Cloudflare makes
   the DNS record itself.
6. **Check it** from a phone with Wi-Fi off: `https://admin.kwivergolf.com`
   shows the sign-in page, and signing in works.
7. **Carts** (step 4 below): `https://admin.kwivergolf.com`. The Kwiver
   website uses that address for the API too.

Limits: Cloudflare's free plan takes uploads of **100 MB** at most, so import
a bigger course file at home (`http://<machine's address>`). Course downloads
to carts are a few MB. Stopping it: `sudo systemctl stop cloudflared` (the site
is then home-only again).

## 1. Copy the repo to the server

From the PC (repo root, committed work only):

```bash
git archive --format=tar.gz --prefix=kwiver/ -o kwiver.tgz HEAD
scp kwiver.tgz <you>@<server>:
ssh <you>@<server> "tar xzf kwiver.tgz"
```

## 2. Set it up

```bash
sudo bash kwiver/deploy/setup-admin.sh admin.example.com
sudo -u kwiveradmin python3 /opt/kwiver-admin/builder/builder.py --work /var/lib/kwiver-admin --add-user <name>
sudo systemctl restart kwiver-admin
```

The script installs `python3`, `python3-pil` and `caddy`, copies `builder/`,
`server/` and `tools/` to `/opt/kwiver-admin` (read-only), runs the site as the
sandboxed service `kwiver-admin` (user `kwiveradmin`, writes only
`/var/lib/kwiver-admin`), and points Caddy at it. It prints what it did and is
safe to re-run. Then open `https://admin.example.com` and sign in.

`--hosted` makes the site safe for the internet: no sign-up page (accounts only
with `--add-user`, which also resets a password), cookies only over HTTPS, 10
wrong passwords from one address lock it out for 15 minutes, client addresses
taken from Caddy, and no "Copy into the repo" (there is none on the server).

Reading scorecard photos needs an Anthropic API key and SDK:
`sudo bash kwiver/deploy/set-api-key.sh` asks for the key without showing it,
checks it with Anthropic, installs the SDK in `/opt/kwiver-admin-sdk`, saves the key in
`/etc/kwiver-admin.env` (root only) and restarts the site. Run it again to
replace a key that expires.

## 3. Move the library up (once)

The PC's library, accounts and carts are in `builder/work/`. Copy them to the
server and restart (this replaces whatever the server has):

```bash
# on the PC, repo root
tar czf work.tgz -C builder work
scp work.tgz <you>@<server>:
# on the server
sudo systemctl stop kwiver-admin
sudo tar xzf work.tgz --strip-components=1 -C /var/lib/kwiver-admin
sudo chown -R kwiveradmin:kwiveradmin /var/lib/kwiver-admin
sudo systemctl start kwiver-admin
```

After that, work on the hosted site, not the PC's copy.

## 4. Point the carts at it

On each Pi (with the current package installed):

```bash
sudo bash tashua-golf-map/pi/set-update-server.sh https://admin.example.com
```

Then on the cart: Settings › Wi-Fi to get online, Settings › Updates › Pair
with a code from the site's Carts page, Check for updates.

## 5. The Kwiver website's key

The Kwiver website asks for courses through the admin site's API
([DELIVERY.md](DELIVERY.md) section 6). Make its key on the server, give it to
whoever runs the website (it's shown only once), and restart:

```bash
sudo -u kwiveradmin python3 /opt/kwiver-admin/builder/builder.py --work /var/lib/kwiver-admin --new-site-key
sudo systemctl restart kwiver-admin
```

Running it again makes a new key and the old one stops working.

## Updating the site

Copy in a newer repo (step 1) and run `setup-admin.sh` again: it swaps the code
and restarts; the library in `/var/lib/kwiver-admin` stays.

## Backups

Everything is in `/var/lib/kwiver-admin`. For example, nightly:
`sudo tar czf /root/kwiver-admin-$(date +%F).tgz -C /var/lib kwiver-admin`
and copy it off the server. Losing `carts.json` means every cart pairs again.

## Checking on it

```bash
systemctl status kwiver-admin caddy
journalctl -u kwiver-admin -n 50
journalctl -u caddy -n 50        # certificate problems: DNS not pointing here, port 80 closed
systemctl status cloudflared      # the tunnel (Cloudflare's dashboard also shows Healthy / Down)
```
