# Handheld remote ↔ Pi protocol

The handheld remote (ESP32-S3 with a 1.69" touch screen and a Beitian BK-880
GPS) tells the cart's Pi where the golfer is, and lets them stop the trolley,
send it to the next tee or the green and enter their score. Version 1, as built by
`remote/src/main.cpp` and `server/remote.py`.

## Radio

- **ESP-NOW**, Espressif's direct radio link: no Wi-Fi network, no joining,
  no addresses to hand out. The remote talks to the **radio bridge**, a small
  ESP32 wired to the Pi's UART2 (`bridge/`), and the bridge passes each
  message to the Pi as a line on serial. Both stay on Wi-Fi channel **1**, at
  the 1 Mbit/s rate (it reaches farthest). A busy channel stops every frame,
  even with the boards side by side: channel 11 did (Dec 6).
- Why not Wi-Fi: the Pi's own Wi-Fi chip couldn't hold a link with the remote
  either way round. As a hotspot its replies to the remote never went out; as
  a client its joins timed out (the remote's log: "pi joined", "pi left" 4 s
  later, over and over) and the links that formed dropped every few seconds.
- `hello` goes to everyone (broadcast): the remote may not know the bridge
  yet. The first reply that passes the MAC check tells it the bridge's
  address, and everything after goes straight to the bridge, which
  acknowledges each frame. The remote shows *No cart* until those
  acknowledgements come.
- A lost frame is simply replaced by the next message a second later, and
  nothing ever blocks waiting for a retransmit (ESP-NOW retries a few times on
  its own).

### Frames

An ESP-NOW frame carries at most 250 bytes, and an `ack` with a 36-hole card
is about 430, so a message goes as up to 4 frames:

| Byte | |
|---|---|
| 0 | `G` (0x47): anything else is ignored |
| 1 | message id (the sender counts up) |
| 2 | part, from 0 |
| 3 | parts, 1 to 4 |
| 4- | up to 246 bytes of the message |

The receiver puts the parts back together (`remote/include/espnow_link.h`,
used by both ends); a part from another sender or message starts afresh.

### Bridge ↔ Pi (USB serial, 115200)

One line each way per whole message; the bridge knows nothing of the key or
the messages:

```
R <remote's MAC, 12 hex> <message>      bridge -> Pi
T <remote's MAC, 12 hex> <message>      Pi -> bridge
# ...                                    notes for people; the Pi ignores them
```

The Pi finds the bridge as `/dev/serial/by-id/*Espressif*` (`--remote-bridge`
to say otherwise).

## Message format

```
<mac> <json>
```

- `json`: one JSON object, ASCII, at most 600 bytes (an `ack` with a 36-hole card is about 400), no line breaks.
- `mac`: the first 16 bytes of HMAC-SHA256(key, json bytes), as 32 lowercase
  hex characters, then one space.
- The **pairing key** is 16 random bytes (32 hex characters), made by
  `pi/pair-remote.sh` and stored on the Pi in `/var/lib/golf-map/remote.key`.
  The remote keeps it in flash (see README "Pairing"). A message with a
  wrong or missing MAC is dropped without a reply, so a device without the
  key can't drive the cart, fake the golfer's position, or keep a link alive.
- Both directions are signed with the same key.

## Messages

Every message has `"k"` (kind). Remote → Pi:

| k | When | Fields |
|---|---|---|
| `hello` | every second until welcomed | `n`: 8 hex chars, random each time |
| `hb` | every second once welcomed | `sid`, `seq`, `fix`, `bat` |
| `stop` | STOP pressed: 5 copies, 100 ms apart | `sid` (if any), `seq` |
| `drive` | every 200 ms while the joystick is pushed; `0, 0` twice on letting go | `sid`, `seq`, `v`, `w` |
| `cmd` | GO on "Send the cart to hole N tee?" or "... hole N green?", or "Hole N tee instead" | `sid`, `seq`, `cmd`: `goto`, `target`: `next_tee` or `green_side` |
| `cmd` | GO, Cancel or BACK on "Send cart to the marker" | `sid`, `seq`, `cmd`: `answer`, `id`: the `ask`'s, `go`: `true` or `false` |
| `cmd` | a score entered on the Score screen, 0.6 s after the last swipe; again every 2 s until the `card` shows it | `sid`, `seq`, `cmd`: `score`, `hole`: 1 to 99, `strokes`: 1 to 30 or `null` (clear) |

- `cmd` `answer`: GO or Cancel to the cart's `ask` (below).
- `hb` is the heartbeat **and** the position report, so a position can never
  arrive without proof the link is alive.
- `seq`: counts up from 1 within a session, one per `hb` or `stop`.
- `fix`: `null` with no fix, else
  `{"lat": 41.2, "lon": -73.2, "acc": 4.5, "q": 1, "sats": 9}`:
  - `acc`: estimated horizontal error in metres. The BK-880's default NMEA has
    no error estimate (no GST sentence), so this is HDOP × 2.5 m, which is
    rough.
  - `q`: the GGA fix quality: 1 = GPS, 2 = DGPS/SBAS. (0 is sent as `null`.)
  - `sats`: satellites used.
- `bat`: remote battery, 0 to 100 percent, or `null` on USB power without a
  battery.
- `v`: 1 forward, -1 back (at half speed), 0 none. `w`: -1 turn left, 1 turn
  right, 0 none. Any number from -1 to 1: how far the stick is pushed.
- `cmd` `goto` / `next_tee`: the tee after the hole the cart's screen is
  showing (the screen posts it to `/api/screen` every second); `green_side`: a
  parking spot beside that hole's green. Both go through the same trolley gate
  and audit log as the screen's own Next tee and Green side. The remote asks
  about the green when the ack's `cg` is over 30 m (the cart is short of the
  green), else about the next tee.
- `cmd` `score`: the cart's screen owns the round (tee, handicap, pars), so the
  Pi only queues the score; the screen collects it with its next
  `/api/screen` post and saves it as if tapped in there. Answered with an
  `ack` whose `card` already shows it. Ignored while the screen is stale.

Pi → remote:

| k | Reply to | Fields |
|---|---|---|
| `welcome` | `hello` | `n` (echoed), `sid`: 16 hex chars |
| `ack` | `hb`, `drive`, `stop`, `cmd` `score` | `seq` (echoed), `trolley`: `none`, `idle`, `driving`, `manual` or `stopped`; and on all but `stop` also `hole`, `next`, `yd`, `cart`, `cg`, `card`, `ask` |
| `res` | `cmd` `goto` or `answer` | `seq` (echoed), `ok`, `msg`: the gate's answer, at most 60 characters |
| `rehello` | `hb`, `drive` or `cmd` with an unknown `sid` | (nothing) |

The `ack` extras, all but `ask` `null` when the cart's screen hasn't said which hole it
shows in the last 30 s:

- `hole`: that hole's number; `next`: the hole after it (what Next tee goes to).
- `yd`: `[front, center, back]` yards from the remote's last fix to that green
  (front and back are `null` without a green outline), or `null` without a fix.
- `cart`: yards from the remote to the cart's own GPS fix.
- `cg`: metres from the cart's own GPS fix to the middle of that green (`null`
  without a cart fix in the last 10 s). Decides whether the remote's Next tee
  button offers the green first.
- `card`: the scorecard on the cart's screen, `{"par": [...], "sc": [...]}`,
  one number per hole in order (holes are numbered from 1, so hole n is at
  n - 1); `0` = no par / no score yet.
- `ask`: `{"id": 123, "yd": 140}` while the cart's screen is asking to send the
  cart to a spot held on its map, `yd` yards from the cart; else `null`. The
  remote shows the question over any screen (ignoring taps for the first 0.7 s) and
  sends `answer`. The Pi starts the cart only on `go` for the waiting `id`, within
  20 s, if the cart hasn't moved; STOP, hand driving or another go-to ends the
  request. If the `res` is lost and `ask` is still there, the remote asks again.

## Sessions and replay

A recorded `hb` replayed later must not keep a link (and, later, follow mode)
alive after the real remote has died. So:

1. The remote sends `hello` with a fresh random nonce `n`.
2. The Pi answers `welcome` with that `n` and a new random `sid`. It keeps the
   four newest unused `sid`s pending.
3. The remote checks the MAC and that `n` is its own, then sends `hb`s
   with that `sid` and `seq` 1, 2, 3, ...
4. The Pi accepts an `hb`, `drive` or `cmd` only if its `sid` is the active session's and its
   `seq` is higher than the last one, or its `sid` is pending (that session
   then becomes the active one and the others are dropped).
5. A `sid` the Pi doesn't know (it restarted, or the session was replaced) gets
   `rehello`, and the remote starts again at step 1.

A replayed `hello` only gets a `welcome` that nobody can use without the key.

`stop` with a valid MAC is always obeyed, with or without a session or a
fresh `seq`: stopping is always safe, so a replayed `stop` can do no harm.

## Link state

- Pi: **linked** while a valid `hb` arrived in the last **3 s**; then **lost**.
  Losing the link must stop any follow mode (not built yet) at once. It is
  the same rule as the screen's trolley heartbeat (`trolley.py`).
- Remote: shows **Linked** while an `ack` arrived in the last 3 s.
- After 3 s without a reply the remote keeps sending `hb`; after 10 s it goes
  back to `hello`.

## STOP

- The remote's STOP button acts on touch-down and sends 5 `stop`s 100 ms apart
  (the radio may drop one; one is enough).
- The Pi stops the trolley (`TrolleyGate.command`, logged in
  `trolley-commands.jsonl` as from the remote) and answers each with `ack`.
- The remote shows "STOP sent" until an `ack` says `stopped`, then "Stopped".

## Driving by hand

- The trolley moves only while `drive` messages keep coming: the backend stops
  it **0.6 s** after the last one (`MockTrolley.DRIVE_TIMEOUT_S`), so a frozen
  remote, a lost link or a dropped "let go" all end in a stop.
- After a STOP (from the remote or the cart's screen), or the trolley stopping
  itself, a stick still pushed does nothing until it is let go: the Pi ignores
  `drive` until a `0, 0` or 0.6 s without one. The remote does the same on its
  side, also when the link drops or no answer comes for 1 s, and when the
  link comes up with the stick already pushed (`src/stick.h`).
- The real cart (`server/motorlink.py`): full stick is the top speed set in
  Settings → Cart speed (up to 4 mph), half that in reverse. **The keep-out map doesn't stop it**: its GPS is
  metres off. It refuses every `goto`.
- The PC's mock trolley: the same setting, and it won't drive
  into keep-out ground (greens, tees, bunkers, water, off the course), only out.
- A planned move (Next tee from the screen or the remote), driving or still being
  planned, is cancelled by a `drive`; manual driving is cancelled by STOP or a new planned move.
- The audit log gets one line when manual driving starts, not one per message.

## For follow-me (not built yet)

Two consumer GPS receivers (the cart's and the remote's) can each be several
metres off, in different directions, and drift as satellites change. Their
difference is noisier than either: 5 to 10 m is normal under trees. So
following needs at least:

- a **minimum gap** (say 8 to 10 m) inside which the trolley does not move,
- a **speed cap** at walking pace, and no chasing a sudden jump in the
  remote's position,
- **STOP on link loss** (3 s without an `hb`), on a stale or missing `fix`, or
  on the remote's `acc` getting too large,
- the keep-out map and gate checks every other trolley move goes through.
