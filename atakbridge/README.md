# AtakBridge

A lightweight tactical companion for the **CMF Watch Pro 3** that listens to **ATAK**
Cursor on Target (CoT) traffic and puts the essentials on your wrist.

```
ATAK (phone) ──CoT XML over UDP (multicast 239.2.3.1:6969 or unicast)──▶ AtakBridge
                                                                            │
                         parse CoT → tactical picture → 466×466 map (phone side)
                         → distance / bearing / relative bearing
                                                                            │
                         BLE GATT (community CMF protocol)                  ▼
                                                              CMF Watch Pro 3
                         music card     = overview / nav readout (silent, in place)
                         contacts list  = roster: name + distance + bearing
                         notification   = HOSTILE NEAR / ARRIVED / CONTACT LOST (+ buzz)
                         media buttons  = select next · switch screen · active mode · back
```

ATAK stays the tactical system of record. The phone does the geospatial work and map
rendering; the watch displays finished strings and vibrates when something matters.

> **New here?** Follow the **[step-by-step tutorial](docs/05-tutorial.md)**. It starts
> with a zero-hardware demo (5 minutes), then shows how to feed it real ATAK CoT, how to
> drive a real watch, and how to build and install the Android app — with tests and
> troubleshooting at every stage.

> **What this is (and isn't):** a hobby/learning project built from a training brief.
> It is **not** for operational, tactical, or safety use. The watch is **not
> standalone** — it has no public app runtime, so a phone/computer bridge is always
> required. AtakBridge needs **no cloud service**: it listens to ATAK's native mesh
> output (device-to-device, no server) or to a self-hosted TAK server / forwarder on
> your network.

> **Status:** the Python implementation passes 51 unit, protocol, and pipeline tests and
> a full simulated run, and its UDP listener was exercised with fixture CoT over unicast
> and multicast. The Android app in `android/` has **not** been compiled or run on a
> phone, and the CMF BLE protocol has **not** been exercised on a physical Watch Pro 3.
> Every verified and unverified claim — what it means and how to test it on your
> hardware — is written down in
> [`docs/06-verification.md`](docs/06-verification.md) and the repo-level
> [`VERIFICATION.md`](../VERIFICATION.md).

---

## What's in this folder

| Path | What it is |
| --- | --- |
| `atakbridge.py` | Single-file, stdlib-only Python implementation: CoT parser, tactical picture, geo math, watch text views, 466×466 map renderer (PNG), CMF protocol + simulated watch + BLE transport, tests, and CLI. |
| `android/` | Android companion app (Kotlin + Jetpack Compose): CoT UDP listener, tactical picture, Canvas map preview, CMF link, foreground service. Copied by `python atakbridge.py scaffold DIR`. |
| `fixtures/demo_cot.xml` | Six realistic CoT events (self, two friendlies, a hostile, a waypoint, a marker) for testing without ATAK. |
| `docs/01-feasibility.md` | What the watch can and cannot display, and the ATAK integration options. |
| `docs/02-architecture.md` | Components, rules, failure modes, and the Android app. |
| `docs/03-cot-and-atak-integration.md` | CoT fields, how to get ATAK traffic to the bridge, and how to replay test data. |
| `docs/04-map-and-refresh.md` | Map rendering, views, alerts, refresh strategy, and tuning. |
| [`docs/05-tutorial.md`](docs/05-tutorial.md) | **Start here:** full walkthrough from zero hardware to a real watch and the Android app. |
| [`docs/06-verification.md`](docs/06-verification.md) | **What is proven, what is not, what it means, and how to test each unverified item on your hardware.** |
| [`docs/GLOSSARY.md`](../docs/GLOSSARY.md) | Plain-English definitions of every term (CoT, Mesh SA, music card, FIND_WATCH, …). |

---

## How the brief maps to the build

| Brief item | What this project does |
| --- | --- |
| A. Simplified tactical map (self, friendlies, waypoints, markers, heading, context, periodic updates) | `Picture` + `render_map()` produce a north-up 466×466 PNG every refresh: self arrow rotated to heading, range rings, affiliation-coloured contacts, waypoint diamonds, marker squares, labels, selected-item line, top/bottom info bars. **The map is rendered on the phone side**, as the brief's strategy requires. Because stock Watch Pro 3 firmware has no surface for dynamic images (custom watchfaces are static), the watch itself gets a compact *text* tactical picture; see `docs/01-feasibility.md`. |
| B. Contact awareness (show friendlies, identify selection, distance, bearing, info, refresh) | Contacts are parsed from CoT `a-f*` (and hostile/neutral/unknown) events, sorted by distance, shown on the map and in the watch's **contacts list** (`name` + `distance bearing`). The selected contact is ringed on the map and shown in the NAV view with distance, bearing, compass point, relative bearing, battery, speed, and role. Updates arrive whenever ATAK sends new CoT. |
| C. Marker and waypoint awareness (waypoints, POIs, markers, simplified icons/labels) | `b-m-p-w*` → waypoint (orange diamond, `WP` prefix), other `b-*` → marker (purple square, `MK` prefix). Distinguishable on the map, in the NAV card, and in the roster. |
| D. Navigation assistance (select contact/waypoint, distance, bearing, directional guidance, heading-relative indicator) | NAV view: `VIPER 462m 053°NE` + `REL R008°  BAT 76%  1.0m/s  Team Member` (or `WP LZ-1 361m 023°NNE` + `REL L022°  ARR 25m`). `REL` is the signed angle from your heading to the target (L = left, R = right). |
| E. Interaction (open map, view contacts, select contact/waypoint, back, zoom/pan if supported, switch views) | Watch → phone input exists only as media buttons: **1** select next item + open NAV, **2** toggle overview/nav, **3** toggle active (fast refresh), **4** back/deselect. "Contacts view" is the watch's contacts screen. Zoom/pan is not supported by the watch hardware; the map auto-fits all visible items instead. |
| Refresh & performance (passive / normal 30 s / active 2 s / selection updates / important events immediate) | Idle refresh 30 s, active mode 2 s (button 3), immediate refresh on every incoming CoT batch (alerts fire on the batch that crosses the threshold), passive = the last music card persists on the watch. Identical frames are never resent. |
| ATAK plugin vs CoT | This build uses **CoT over UDP** — no ATAK modification, no plugin signing, works alongside ATAK's networking. The plugin route (access to ATAK's complete local map) is evaluated in `docs/01-feasibility.md` and left as future work. |
| Android companion bridge | `android/`: foreground service with a CoT UDP receiver (multicast + unicast, MulticastLock), the same picture/geo/watch-text logic in Kotlin, a Canvas `MapRenderer` previewed in the app, and the CMF BLE link. |
| Watch (display simplified map/contacts/markers/distance/bearing, basic interaction, periodic refresh, low battery) | Music card, contacts roster, notification card + buzz, media buttons. The watch never parses CoT, never computes geometry, and only receives deduplicated frames. |

---

## Quick start (Python, no hardware)

Requires Python 3.10+.

```bash
cd atakbridge

python atakbridge.py test                               # 51 tests, no hardware
python atakbridge.py render fixtures/demo_cot.xml --out map.png
python atakbridge.py sim --out map.png                  # full pipeline against the simulated watch
```

- `render` prints the parsed picture as a table plus the watch cards, and writes the
  466×466 tactical map to `map.png` (open it in any image viewer).
- `sim` replays a scripted ATAK scenario — initial picture, self moving to a waypoint
  (arrival), a hostile closing inside 300 m (HOSTILE NEAR + buzz), a contact expiring
  (CONTACT LOST) — and prints every frame the simulated watch receives.

Other commands:

```bash
python atakbridge.py listen                             # print cards + render map for CoT arriving on UDP (no watch)
python atakbridge.py listen --multicast off --port 6969 # unicast-only listener
python atakbridge.py run                                # real watch over BLE (pip install bleak) + CoT from UDP
python atakbridge.py run --script demo                  # real watch over BLE, scripted demo (real-time)
python atakbridge.py run --transport sim --script demo  # simulated watch + map PNG, no hardware
python atakbridge.py dump                               # print raw watch media-button codes
python atakbridge.py scaffold some-dir                  # copy android/ to some-dir/android
```

For `run` / `dump`: **Nothing X must be disconnected** — the watch serves one phone
session. The first pairing needs a human on the watch to accept.

---

## Android app

`android/` is the phone-side companion: it listens for CoT, keeps the picture, renders
the map preview, and talks to the watch.

### Build

Needs JDK 17 and the Android SDK (compileSdk 35). Generate the wrapper once:

```bash
cd android
gradle wrapper
./gradlew assembleDebug        # Windows: .\gradlew.bat assembleDebug
```

The APK lands in `android/app/build/outputs/apk/debug/app-debug.apk`; install with
`adb install -r app/build/outputs/apk/debug/app-debug.apk`.

### First run

1. Disconnect **Nothing X** from the watch (turn off auto-connect).
2. Install and open **AtakBridge**; grant Nearby devices/Bluetooth and Notifications.
3. Make sure the phone is on the same Wi-Fi/network as ATAK's CoT output (or use
   unicast — see `docs/03-cot-and-atak-integration.md`).
4. Tap **Start bridge**. The notification shows `starting` → `watch not found` /
   `pairing` → `accept on watch` → `connected`; accept the pairing prompt on the watch.
5. Send CoT (or replay the fixture, see below). The app shows the rendered tactical map
   and the watch's music card updates.

By default the app treats the **first friendly ground unit (`a-f-G…`)** it hears as
*you*. To pin your own callsign, set `SELF_CALLSIGN` in
`android/app/src/main/java/dev/venice/atakbridge/service/BridgeService.kt` and rebuild.

### Watch controls (defaults)

| Input | Effect |
| --- | --- |
| Media button `1` | Select next item (contacts then waypoints) and open the NAV view |
| Media button `2` | Toggle overview ↔ nav screen |
| Media button `3` | Toggle active mode (2 s refresh) on/off |
| Media button `4` | Back: overview, deselect |

Button codes are guesses until confirmed on your watch; run
`python atakbridge.py dump` to learn them, then adjust `BTN_*` constants in
`BridgeService.kt`.

### What the watch shows

| State | Music card line 1 | Music card line 2 |
| --- | --- | --- |
| Overview | `HDG 045°NE  3 CTS 2 WP` | `NEAR VIPER 462m 053°NE` |
| Nav — contact | `VIPER 462m 053°NE` | `REL R008°  BAT 76%  1.0m/s  Team Member` |
| Nav — hostile | `! RAVEN 194m 248°WSW` | `REL L152°` |
| Nav — waypoint | `WP LZ-1 361m 023°NNE` | `REL L022°  ARR 25m` |
| No CoT yet | `NO ATAK DATA` | `listening for CoT` |

- **Contacts list** (watch's contacts screen): nearest first, up to 20 rows, e.g.
  `VIPER` / `462m 053°NE`, `! RAVEN` / `1.1km 306°NW`, `WP LZ-1` / `361m 023°NNE`.
- **Notification card + vibration** (`FIND_WATCH`):
  - `HOSTILE NEAR` — a hostile contact inside 300 m (re-alerts at most every 5 min).
  - `ARRIVED` — within 25 m of a waypoint (once per waypoint).
  - `CONTACT LOST` — a contact expired without a refresh (notification only, no buzz).
- Alerts are suppressed for the very first batch so joining a busy network does not
  buzz for every existing contact.

---

## Tuning defaults

| Setting | Default | Where |
| --- | --- | --- |
| Idle refresh | 30 s | `Cfg.idle_s` / `BridgeService.IDLE_MS` |
| Active refresh | 2 s | `Cfg.active_s` / `BridgeService.ACTIVE_MS` |
| Contact expiry fallback | 300 s (or the CoT `stale − time` duration) | `Cfg.stale_s` / `STALE_MS` |
| Hostile-near radius | 300 m | `Cfg.alert_m` / `ALERT_M` |
| Arrival radius | 25 m | `Cfg.arrive_m` / `ARRIVE_M` / `WatchText.ARRIVE_M` |
| Hostile alert cooldown | 300 s | `Cfg.alert_cooldown_s` / `ALERT_COOLDOWN_MS` |
| CoT UDP port / multicast | 6969 / 239.2.3.1 | CLI flags / `BridgeService` constants |
| Button codes | 1 select, 2 screen, 3 active, 4 back | `Cfg.*_button` / `BTN_*` |

---

## Protocol notes

Same community CMF protocol as the RadiaBridge project (Watch Pro 2 spec, used unchanged
on the Pro 3 by Gadgetbridge):

- **Frame:** `F5 | len u16 | cmd1 u16 | count u16 | index u16 | cmd2 u16 | body`
- **Body:** `AES-128-CBC(PKCS7(piece ‖ CRC32_LE(piece)))`, fixed IV, per-session key,
  chunked for large payloads (e.g. the 20-row contacts roster).
- **Auth:** `AT GETSECRET` over the shell characteristic → SHA-256 challenge/response →
  session key → confirm → time sync.
- **Surfaces used:** music card (`FFFF:905C`), contacts (`00D5:0001`), notification card
  (`0065:0001`), find-watch (`005D:0001`), media buttons (`FFFF:A05D`).

---

## Verified vs unverified (summary)

"Verified" here means **verified at the stated level**, never more. Full detail, meaning,
and numbered test plans: [`docs/06-verification.md`](docs/06-verification.md).

| Area | Status | How to test / where |
| --- | --- | --- |
| CoT parsing, classification, TTL | ✅ verified (automated, simulated) | `TestCot` in `python atakbridge.py test` |
| Geo math, tactical picture, cards, roster | ✅ verified (automated) | `TestGeo`, `TestPicture`, `TestCards` |
| 466×466 map PNG (size, determinism, colours) | ✅ verified (automated) | `TestMap`; `python atakbridge.py render fixtures/demo_cot.xml --self ALPHA-1 --out map.png` |
| AES, framing, chunking, payloads, sim handshake | ✅ verified (automated) | `TestProtocol`, `TestSimWatch` |
| Full pipeline: dedupe, buttons, alerts, cooldown, demo | ✅ verified (automated) | `TestPipeline`; `python atakbridge.py sim --out map.png` |
| UDP listener over unicast **and** multicast | ✅ exercised on a computer | Fixture sender + `listen` (tutorial Part 2) |
| **Real watch: pairing, music card, contacts roster, alert cards + buzz** | ⚠️ **unverified** | `python atakbridge.py run --script demo` — [U1–U3](docs/06-verification.md#part-b--unverified-claims--and-how-to-test-them) |
| **Watch media button codes** | ⚠️ **unverified** | `python atakbridge.py dump` — [U4](docs/06-verification.md#u4--media-button-mapping) |
| **Android app compiles** | ⚠️ **unverified** (no JDK/Android SDK here) | `./gradlew assembleDebug` — [U5](docs/06-verification.md#u5--android-app-compiles) |
| **Android app runs on a phone** (permissions, multicast lock, UDP, map preview, watch link, buttons) | ⚠️ **unverified** | [U6](docs/06-verification.md#u6--android-app-runtime-on-a-phone) |
| **Real ATAK CoT arrives** (Mesh SA multicast or unicast forwarder; which objects are shared) | ⚠️ **unverified** | `python atakbridge.py listen` with ATAK — [U7](docs/06-verification.md#u7--real-atak-cot-reaches-the-bridge) |
| **Self callsign with real traffic** | ⚠️ **unverified** | [U8](docs/06-verification.md#u8--self-identification-with-real-callsigns) |
| **Battery / background survival** | ⚠️ **unverified** | [U9](docs/06-verification.md#u9--battery-and-background-behaviour) |

**What "unverified" means for you:** the logic is tested against a simulated watch and
fixture data; what has not happened yet is a run on a physical Watch Pro 3, a real ATAK
network, and a compiled Android app. The tutorial's [checklist](docs/05-tutorial.md#part-6--testing-checklist)
and the verification doc's test plans close each gap in order, with expected results and
failure handling. **Why the simulator isn't proof of the watch:** it shares the same
framing/crypto/handshake code as the real transport, so it proves internal consistency,
not firmware compatibility.

**Known limits (by platform):**

- **No live bitmap on the stock watch.** Custom watchfaces are static images and there
  is no image-push surface in the known protocol. The 466×466 map is rendered on the
  phone side and previewed in the Android app / saved as `map.png`; the watch shows the
  compact text picture, roster, and alerts. A true interactive map on the watch would
  need experimental custom firmware (see `docs/01-feasibility.md`).
- ATAK plugin access to ATAK's complete local map is not implemented; CoT over UDP is
  the supported data path.
- Zoom/pan is not available from the watch's media buttons; the map auto-fits.
- Not a replacement for ATAK or for official tactical systems; unofficial community
  project, not affiliated with TAK or CMF/Nothing.

---

## Credits & references

- [TAK-Product-Center/atak-civ](https://github.com/TAK-Product-Center/atak-civ) — ATAK
  (Cursor on Target format, plugin API).
- [TechJeeper/CMF-Open](https://github.com/TechJeeper/CMF-Open) — cmfkit, host-side app
  research, and protocol docs for the CMF Watch 3 Pro.
- [joshuapassos/CMF-Watch-Pro-2-BLE-Protocol](https://github.com/joshuapassos/CMF-Watch-Pro-2-BLE-Protocol) —
  BLE protocol reference.
- [Gadgetbridge](https://gadgetbridge.org/) — CMF Watch Pro 3 support confirming the
  protocol carries over.
