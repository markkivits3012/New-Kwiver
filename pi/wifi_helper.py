#!/usr/bin/env python3
"""Wi-Fi for the cart's touch screen (Settings > Wi-Fi). Run as root by
golf-map-wifi.service whenever the map server drops a request in
/run/golf-map/wifi-request.json (golf-map-wifi.path watches for it). The map
server is sandboxed and can't reach NetworkManager itself; this does only the
few things below, with nmcli, and checks everything it's sent.

    request  {"id", "cmd": "scan" | "status" | "connect" | "forget", "ssid", "password"}
    status   wifi-status.json: {"id", "cmd", "busy", "ok", "msg", "t", "device",
              "connected", "internet", "networks": [{"ssid", "signal", "secure", "saved", "active"}]}

The request is deleted as soon as it's read (it can hold a password, and
/run is in memory, never on the SD card). Passwords go to NetworkManager's own
profile store and never into the status. Standard library only.

    python3 -I wifi_helper.py --dir /run/golf-map     # what the service runs
"""
import argparse
import json
import os
import re
import stat
import subprocess
import time

REQ, STATUS = "wifi-request.json", "wifi-status.json"
MAX_REQ = 4096
NMCLI = "/usr/bin/nmcli"
CMDS = ("scan", "status", "connect", "forget")


def run_nmcli(args, timeout=45):
    """(returncode, stdout, stderr) of nmcli, in English so errors can be matched."""
    try:
        p = subprocess.run([NMCLI, *args], capture_output=True, text=True, timeout=timeout,
                           env={"LC_ALL": "C", "PATH": "/usr/sbin:/usr/bin:/sbin:/bin"})
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return 1, "", "timed out"
    except OSError as e:
        return 1, "", str(e)


def fields(line):
    """One line of nmcli -t output: fields split on ':', with '\\:' and '\\\\' unescaped."""
    out, cur, esc = [], "", False
    for ch in line:
        if esc:
            cur, esc = cur + ch, False
        elif ch == "\\":
            esc = True
        elif ch == ":":
            out, cur = out + [cur], ""
        else:
            cur += ch
    return out + [cur]


def valid(req):
    """The request, cleaned, or None."""
    if not isinstance(req, dict) or req.get("cmd") not in CMDS:
        return None
    rid = req.get("id")
    if not (isinstance(rid, str) and re.fullmatch(r"[0-9a-z-]{1,40}", rid)):
        return None
    out = {"id": rid, "cmd": req["cmd"]}
    if req["cmd"] in ("connect", "forget"):
        ssid = req.get("ssid")
        # 1-32 bytes (802.11); no control characters; a leading '-' would read as an nmcli option
        if not (isinstance(ssid, str) and 0 < len(ssid.encode()) <= 32 and ssid.isprintable()
                and not ssid.startswith("-")):
            return None
        out["ssid"] = ssid
    if req["cmd"] == "connect":
        pw = req.get("password")
        # WPA: 8-63 printable ASCII, or 64 hex digits; None = an open or already saved network
        if pw is not None and not (isinstance(pw, str) and (re.fullmatch(r"[ -~]{8,63}", pw)
                                                         or re.fullmatch(r"[0-9a-fA-F]{64}", pw))):
            return None
        out["password"] = pw
    return out


def read_request(d):
    path = os.path.join(d, REQ)
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError:  # gone, or a symlink
        try:
            if os.path.islink(path):
                os.remove(path)
        except OSError:
            pass
        return None, False
    try:
        st = os.fstat(fd)
        data = os.read(fd, MAX_REQ + 1) if stat.S_ISREG(st.st_mode) else b""
    finally:
        os.close(fd)
        try:
            os.remove(path)
        except OSError:
            pass
    try:
        return valid(json.loads(data)) if len(data) <= MAX_REQ else None, True
    except ValueError:
        return None, True


def write_status(d, obj):
    """write-tmp then rename, so the server never reads half a file. O_EXCL and
    O_NOFOLLOW: the folder belongs to the map server's user."""
    tmp = os.path.join(d, f".{STATUS}.{os.getpid()}")
    try:
        os.remove(tmp)
    except OSError:
        pass
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({**obj, "t": time.time()}, f)
    os.replace(tmp, os.path.join(d, STATUS))


def saved(nm):
    """{ssid: connection name} for every saved Wi-Fi profile."""
    rc, out, _ = nm(["-t", "-f", "NAME,TYPE", "connection", "show"])
    found = {}
    for line in out.splitlines() if rc == 0 else []:
        f = fields(line)
        if len(f) >= 2 and f[1] == "802-11-wireless":
            rc2, ssid, _ = nm(["-g", "802-11-wireless.ssid", "connection", "show", "id", f[0]])
            if rc2 == 0 and ssid.strip():
                found[ssid.strip()] = f[0]
    return found


def state(nm, rescan=False):
    """The Wi-Fi device, the network it's on, internet or not, and the networks in range."""
    rc, out, _ = nm(["-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device"])
    dev = next((f for f in (fields(x) for x in out.splitlines()) if len(f) >= 4 and f[1] == "wifi"), None)
    st = {"device": dev[0] if dev else None, "connected": None, "internet": False, "networks": []}
    if not dev:
        return st
    rc, out, _ = nm(["-t", "networking", "connectivity", "check"])
    st["internet"] = rc == 0 and out.strip() == "full"
    have = saved(nm)
    rc, out, _ = nm(["-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list",
                     "--rescan", "yes" if rescan else "auto"], timeout=60)
    best = {}
    for line in out.splitlines() if rc == 0 else []:
        f = fields(line)
        if len(f) < 4 or not f[1]:
            continue  # hidden networks have no name to show
        n = {"ssid": f[1], "signal": int(f[2]) if f[2].isdigit() else 0,
             "secure": f[3] not in ("", "--"), "saved": f[1] in have, "active": f[0] == "*"}
        old = best.get(n["ssid"])
        if not old or n["active"] or (n["signal"] > old["signal"] and not old["active"]):
            best[n["ssid"]] = n
        if n["active"]:
            st["connected"] = n["ssid"]
    st["networks"] = sorted(best.values(), key=lambda n: (not n["active"], not n["saved"], -n["signal"]))[:30]
    return st


def connect(nm, ssid, pw):
    have = saved(nm)
    if pw is None and ssid in have:
        rc, out, err = nm(["connection", "up", "id", have[ssid]], timeout=60)
    else:
        if ssid in have:  # a new password replaces the saved one
            nm(["connection", "delete", "id", have[ssid]])
        # (the password is on nmcli's command line for a moment; this Pi has no other users)
        rc, out, err = nm(["device", "wifi", "connect", ssid] + (["password", pw] if pw else []), timeout=60)
    if rc == 0:
        return True, f"Connected to {ssid}."
    text = (err or out).lower()
    if "secrets were required" in text or "password" in text or "802-1x" in text or "key-mgmt" in text:
        if ssid not in have or pw:  # don't keep a profile with a wrong password
            for name in [n for s, n in saved(nm).items() if s == ssid]:
                nm(["connection", "delete", "id", name])
        return False, f"Couldn't join {ssid}: wrong password?"
    if "no network with ssid" in text:
        return False, f"{ssid} is out of range."
    return False, f"Couldn't join {ssid}."


def forget(nm, ssid):
    names = [n for s, n in saved(nm).items() if s == ssid]
    for name in names:
        nm(["connection", "delete", "id", name])
    return (True, f"Forgot {ssid}.") if names else (False, f"{ssid} isn't saved.")


def handle(d, nm=run_nmcli):
    """Answer one request, if there is one. Returns whether there was."""
    req, found = read_request(d)
    if not found:
        return False
    if not req:
        write_status(d, {"id": None, "cmd": None, "busy": False, "ok": False, "msg": "Bad Wi-Fi request.",
                         **state(nm)})
        return True
    base = {"id": req["id"], "cmd": req["cmd"]}
    try:  # keep showing the last list while this one runs
        with open(os.path.join(d, STATUS), encoding="utf-8") as f:
            last = json.load(f)
        last = {k: last.get(k) for k in ("device", "connected", "internet", "networks")}
    except (OSError, ValueError, AttributeError):
        last = {"device": None, "connected": None, "internet": False, "networks": []}
    write_status(d, {**base, "busy": True, "ok": None, "msg": "", **last})
    ok, msg = True, ""
    if req["cmd"] == "connect":
        ok, msg = connect(nm, req["ssid"], req.get("password"))
    elif req["cmd"] == "forget":
        ok, msg = forget(nm, req["ssid"])
    st = state(nm, rescan=req["cmd"] == "scan")
    if not st["device"]:
        ok, msg = False, "No Wi-Fi on this cart."
    write_status(d, {**base, "busy": False, "ok": ok, "msg": msg, **st})
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="/run/golf-map")
    args = ap.parse_args()
    while handle(args.dir):  # another request may have come in meanwhile
        pass


if __name__ == "__main__":
    main()
