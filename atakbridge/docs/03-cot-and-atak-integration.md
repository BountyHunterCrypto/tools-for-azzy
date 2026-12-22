# CoT and ATAK integration

## What is Cursor on Target (CoT)?

CoT is ATAK's standard XML event format. A typical friendly position looks like this:

```xml
<event version="2.0" uid="VIPER-1" type="a-f-G-U-C"
       time="2026-12-21T22:00:00Z" start="2026-12-21T22:00:00Z"
       stale="2026-12-21T22:05:00Z" how="m-g">
  <point lat="34.0525" lon="-118.2360" hae="104.0" ce="12.0" le="6.0"/>
  <detail>
    <contact callsign="VIPER"/>
    <__group name="Cyan" role="Team Member"/>
    <track course="220.0" speed="1.0"/>
    <status battery="76"/>
  </detail>
</event>
```

AtakBridge reads:

| Field | Meaning |
| --- | --- |
| `uid` | unique id (updates with the same `uid` replace the old position) |
| `type` | classification — see the table below |
| `point@lat`, `point@lon` | position in decimal degrees |
| `time`, `stale` | freshness window; TTL = `stale − time` (clamped 1 s … 24 h, fallback 300 s) |
| `detail/contact@callsign` | label shown on the map and watch |
| `detail/track@course` | heading (drives the self arrow and `REL` bearing) |
| `detail/track@speed` | shown in the nav card (`1.0m/s`) |
| `detail/status@battery` | shown in the nav card (`BAT 76%`) |
| `detail/__group@role` | shown in the nav card (`Team Member`) |

### Type classification

| CoT type prefix | Kind | Map glyph | Colour |
| --- | --- | --- | --- |
| `a-f…` | friendly | circle with ring | green |
| `a-h…` | hostile | diamond with cross | red |
| `a-n…` | neutral | circle | grey |
| `a-u…`, `a-p…` | unknown / pending | circle | yellow |
| `b-m-p-w…` | waypoint | diamond with hole | orange |
| other `b…` (e.g. `b-m-p-s-p-i`, `b-i-v`) | marker / POI | square with hole | purple |
| anything else | other | not drawn | — |

**Self** is resolved in this order: `--self` / `SELF_CALLSIGN` matches a `uid`, then a
`callsign`; otherwise the first friendly ground unit (`a-f-G…`) heard is treated as you.

Malformed XML or events without `uid`/`type`/`point` are skipped silently — a bad
datagram never crashes the bridge.

## How ATAK traffic reaches AtakBridge

AtakBridge is a passive UDP listener on port **6969**, joined to multicast group
**239.2.3.1** by default (and it also accepts unicast sent to that port). Pick whichever
route matches how your ATAK is set up:

### Route A — ATAK's native mesh / multicast (default; no server, no backend)

ATAK's mesh situational-awareness mode broadcasts CoT device-to-device on the well-known
multicast group `239.2.3.1:6969` — no TAK server or internet connection is involved. The
bridge's defaults match it, so you only need ATAK to be sending that traffic on the same
network:

1. Put the phone running ATAK and the phone/computer running AtakBridge on the **same
   Wi-Fi network** (or a hotspot both join).
2. In ATAK, enable its multicast / Mesh SA output. Menu names vary between ATAK-CIV
   versions — look for **Mesh SA**, **SA Multicast**, or a multicast network entry in
   ATAK's network settings / network connections list, and make sure the multicast
   address is `239.2.3.1` port `6969`.
3. Make sure the Wi-Fi network does not block multicast between clients (many guest and
   public networks do; a phone hotspot or a home router usually works).
4. On Android, AtakBridge acquires a `WifiManager.MulticastLock` while the bridge is
   running. On a computer, `atakbridge.py` joins the group with `IP_ADD_MEMBERSHIP`.

### Route B — unicast from a self-hosted TAK server, forwarder, or another device

If you already run something that can forward CoT to an IP and port (a **self-hosted**
TAK server such as FreeTAKServer or TAK Server, a CoT relay, another AtakBridge on a
different machine, or a test script), point it at the bridge:

```bash
python atakbridge.py listen --multicast off --port 6969      # binds 0.0.0.0:6969, unicast only
python atakbridge.py run --multicast off --port 6969         # same, with the real watch
```

Then point the forwarder at `<this machine's IP>:6969/UDP`. If a firewall asks, allow
inbound UDP 6969 on private networks.

### Route C — no ATAK at all: replay or send test CoT

**Render a fixture** (no network, no watch):

```bash
python atakbridge.py render fixtures/demo_cot.xml --self ALPHA-1 --out map.png
```

**Feed the fixture to a live listener** so you can see exactly what the watch would get.
In one terminal:

```bash
python atakbridge.py listen --multicast off --port 16969 --self ALPHA-1 --out map.png
```

In another terminal, send each event as its own UDP datagram:

```bash
python - <<'PY'
import re, socket, time
text = open("fixtures/demo_cot.xml", encoding="utf-8").read()
events = re.findall(r"<event\b.*?</event>", text, re.S)
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
for e in events:
    s.sendto(e.encode(), ("127.0.0.1", 16969))
    time.sleep(0.1)
print("sent", len(events), "CoT events")
PY
```

(`--port 16969` avoids clashing with a real ATAK feed on 6969. To send to multicast
instead, use `s.sendto(e.encode(), ("239.2.3.1", 16969))` and run `listen` with
`--port 16969`.)

**Simulate a whole scenario** including movement, alerts and a contact going stale:

```bash
python atakbridge.py sim --out map.png
```

### Route D — ATAK plugin (future work, not included)

An ATAK plugin would run inside ATAK's runtime and could read ATAK's complete local map
(including locally created objects that are never transmitted). It requires the ATAK
plugin SDK/CIV build, plugin signing, and matching the installed ATAK version. If you
need objects that ATAK does not emit over CoT, this is the path — the rest of AtakBridge
(parser → picture → watch/map) is unchanged; only the input source would be replaced.

## What ATAK may and may not send

- Friendly positions, tracks, and SA from other devices are normally sent as CoT.
- Waypoints and markers are sent as `b-m-p-*` CoT events **if** your ATAK is configured
  to share them over the same network transport.
- Purely local objects (private markers, some overlays) may never leave ATAK — only the
  plugin route sees those.
- If the bridge shows `NO ATAK DATA`, nothing is arriving on UDP 6969. Check the feed
  first with `python atakbridge.py listen` (it prints every parsed batch) before
  suspecting the watch side.

## Quick reference: what arrives → what you see

Fixture (`fixtures/demo_cot.xml`, self = ALPHA-1 at 34.0500, -118.2400, heading 45°):

```
KIND      LABEL             DIST  BRG       REL
friendly  VIPER             462m  053°NE    R008°
friendly  BRAVO             497m  228°SW    L177°
hostile   RAVEN            1.1km  306°NW    L099°
waypoint  LZ-1              361m  023°NNE   L022°
marker    OBJ-7             512m  116°ESE   R071°
```

Watch cards for the same picture:

```
overview: HDG 045°NE  3 CTS 2 WP  |  NEAR VIPER 462m 053°NE
nav:      VIPER 462m 053°NE       |  REL R008°  BAT 76%  1.0m/s  Team Memb…
```

Contacts roster sent to the watch's contacts screen:

```
VIPER    462m 053°NE
BRAVO    497m 228°SW
! RAVEN  1.1km 306°NW
WP LZ-1  361m 023°NNE
MK OBJ-7 512m 116°ESE
```
