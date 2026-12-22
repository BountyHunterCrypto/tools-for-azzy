# AtakBridge — step-by-step tutorial

This walkthrough takes you from a fresh clone to a tactical readout on a CMF Watch Pro 3,
and shows you how to **test every stage**. No prior Android or Bluetooth experience is
assumed. Parts 1–2 need no watch and no ATAK; Part 1 needs no phone at all.

| Part | What you do | Needs | Time |
| --- | --- | --- | --- |
| [Part 1](#part-1--try-it-with-zero-hardware) | Run tests, render the demo map, run the simulator | Python 3.10+ | 5 min |
| [Part 2](#part-2--feed-it-cot-without-atak-or-with-atak) | Send/receive CoT over UDP, connect real ATAK | + optional ATAK phone | 10–20 min |
| [Part 3](#part-3--drive-a-real-watch-from-your-computer) | Push the tactical picture to a real watch | + CMF Watch Pro 3 + Bluetooth | 20 min |
| [Part 4](#part-4--build-and-install-the-android-app) | Build and install the everyday Android app | + JDK 17 + Android SDK | 30–60 min |
| [Part 5](#part-5--understand-what-you-are-running) | How it works, code map, what to tweak | — | read |
| [Part 6](#part-6--testing-checklist) | Checklist to prove everything works | — | — |
| [Part 7](#part-7--troubleshooting) | Fixes for common problems | — | — |

---

## Before you start: what AtakBridge does

```
ATAK / any CoT source ──CoT XML over UDP (6969, multicast 239.2.3.1 or unicast)──▶ AtakBridge
                                                                                        │
                                             parse CoT → tactical picture → 466×466 map (phone side)
                                             → distance / bearing / relative bearing
                                                                                        │
                                             BLE (community CMF protocol)               ▼
                                                                              CMF Watch Pro 3
                                             music card    = overview / nav readout (silent)
                                             contacts list = roster with distance + bearing
                                             notification  = HOSTILE NEAR / ARRIVED / CONTACT LOST (+ buzz)
                                             media buttons = select next · screen · active · back
```

Three watch facts shape the whole design:

1. **It is not Wear OS.** No app store, no SDK, no normal apps. Custom watchfaces are
   static images.
2. **What a phone can put on it:** a *music card* (two lines of text, silent, updates in
   place), a *notification card* (vibrates), a *contacts list* (20 rows: name + detail),
   a weather tile, and a vibration trigger.
3. **What it can send back:** presses of its media buttons.

Therefore the **real 466×466 tactical map is rendered on the phone side** (saved as
`map.png` by the Python tool; previewed live in the Android app), and the watch gets the
compact text version of the same picture: overview/nav cards, a contact roster, and
alert notifications. The watch never parses CoT and never does geometry.

---

## Part 1 — Try it with zero hardware

### Step 1.1 — Install Python

You need Python **3.10 or newer**:

```bash
python --version        # Windows
python3 --version       # macOS / Linux
```

If needed, install from <https://www.python.org/downloads/> (on Windows tick **"Add
python.exe to PATH"**; or use the `py` launcher instead of `python` in every command
below). No extra packages are needed for this part.

### Step 1.2 — Get the code

```bash
git clone https://github.com/BountyHunterCrypto/tools-for-azzy.git
cd tools-for-azzy/atakbridge
```

No git? Use **Code → Download ZIP** on GitHub, unzip, and open a terminal in
`tools-for-azzy/atakbridge`.

### Step 1.3 — Run the test suite

```bash
python atakbridge.py test
```

**Expected result (last lines):**

```
Ran 51 tests in 0.8s

OK

51 tests, 0 failures, 0 errors
```

What those 51 tests prove, with no hardware:

| Test group | What it checks |
| --- | --- |
| `TestCot` | CoT parsing: every field, multiple events, malformed XML skipped, missing detail defaults, TTL from `stale − time`, type classification. |
| `TestGeo` | Haversine distance, bearing to N/E/S/W, compass points, relative bearing wrap, distance/bearing/relative formatting, local projection, UTF-8-safe clipping. |
| `TestPicture` | Self resolution by uid / callsign / first friendly, distance-sorted contacts excluding self, waypoints, expiry returns lost events. |
| `TestCards` | Overview and nav card text for contacts, hostiles, waypoints, no-self and no-data cases; contacts roster rows. |
| `TestMap` | PNG header and 466×466 size, empty and self-only maps, determinism, affiliation colours actually present in the pixels. |
| `TestProtocol` | AES FIPS vector, frame round-trip, CRC rejection, contacts chunking at tiny MTU, payload round-trips. |
| `TestSimWatch` | Simulated watch handshake and encrypted push. |
| `TestPipeline` | Full loop: initial push + roster, dedupe, button cycling/screen/active/back, alert suppression on first batch, HOSTILE NEAR + cooldown, ARRIVED once, CONTACT LOST, map file written, and the whole demo script end-to-end. |
| `TestScaffold` | `scaffold DIR` copies the Android tree and refuses to overwrite. |

### Step 1.4 — Render the demo tactical picture

```bash
python atakbridge.py render fixtures/demo_cot.xml --self ALPHA-1 --out map.png
```

**Expected result:**

```
self: ALPHA-1   events: 6
KIND      LABEL             DIST  BRG       REL
friendly  VIPER             462m  053°NE    R008°
friendly  BRAVO             497m  228°SW    L177°
hostile   RAVEN            1.1km  306°NW    L099°
waypoint  LZ-1              361m  023°NNE   L022°
marker    OBJ-7             512m  116°ESE   R071°

watch cards:
  overview: HDG 045°NE  3 CTS 2 WP  |  NEAR VIPER 462m 053°NE
  nav:      VIPER 462m 053°NE  |  REL R008°  BAT 76%  1.0m/s  Team Memb…

map: map.png
```

Open **`map.png`** in any image viewer. You should see:

- a dark 466×466 map with faint range rings and `N ↑` at the top;
- a cyan triangle labelled `YOU` in the centre, pointing north-east (heading 45°);
- green circles `VIPER` (ringed, selected, with a line from you) and `BRAVO`;
- a red diamond with a cross `RAVEN` to the north-west;
- an orange diamond `LZ-1` and a purple square `OBJ-7`;
- top bar `HDG 045°NE` / `3 CTS 2 WP`; bottom bar `VIPER 462M 053°NE REL R008°` and
  `R 1.0KM`.

`--self ALPHA-1` tells the bridge which event is you (by callsign or uid). If you omit
it, the first friendly ground unit is treated as you — here that is also ALPHA-1.

### Step 1.5 — Run the simulator

```bash
python atakbridge.py sim --out map.png
```

This replays a scripted scenario through the real bridge code with a simulated watch
and a virtual clock (instant). **Expected result (first part):**

```
[   1000.0] music: HDG 045°NE  3 CTS 2 WP | NEAR VIPER 462m 053°NE
[   1000.0] roster: 5 rows
[   1000.0] map: map.png
[   1030.0] HOSTILE NEAR: RAVEN 194m 248°WSW [buzz]
[   1030.0] ARRIVED: LZ-1 17m 015°NNE [buzz]
[   1030.0] music: HDG 040°NE  3 CTS 2 WP | NEAR RAVEN 194m 248°WSW
[   1030.0] roster: 5 rows
[   1060.0] music: HDG 040°NE  3 CTS 2 WP | NEAR VIPER 121m 053°NE
[   1060.0] roster: 5 rows
[   1170.0] CONTACT LOST: VIPER last 121m 053°NE
[   1170.0] music: HDG 040°NE  2 CTS 2 WP | NEAR RAVEN 194m 248°WSW
[   1170.0] roster: 4 rows

13 watch events, 24 frames
   ('music', 'HDG 045°NE  3 CTS 2 WP', 'NEAR VIPER 462m 053°NE')
   ('roster', [('VIPER', '462m 053°NE'), ...])
   ('notify', 'HOSTILE NEAR', 'RAVEN 194m 248°WSW')
   ('buzz',)
   ('notify', 'ARRIVED', 'LZ-1 17m 015°NNE')
   ('buzz',)
   ...
```

**How to read it:**

- `[ 1000.0]` is the virtual clock. The first batch (six events) sets the picture and
  pushes the overview card and the 5-row contacts roster. **No alerts fire on the first
  batch** — otherwise joining a busy network would buzz for every existing contact.
- At `[ 1030.0]` you moved next to `LZ-1` (17 m → `ARRIVED` + buzz) and the hostile
  `RAVEN` closed to 194 m (→ `HOSTILE NEAR` + buzz). Since a hostile is now the nearest
  contact, the overview card switches to `NEAR RAVEN 194m 248°WSW`.
- At `[ 1060.0]` `VIPER` moved closer (121 m) and became the nearest contact; the card
  updates. `VIPER`'s update had a 100 s TTL.
- At `[ 1170.0]` `VIPER` expired without a refresh → pruned → `CONTACT LOST` notification
  (no buzz) and the roster drops to 4 rows.
- The trailing list is every frame the simulated watch received: `music` (card),
  `roster` (contacts screen), `notify` (notification card), `buzz` (vibration).

**What you just proved:** CoT parsing, geo math, picture maintenance, alert logic, watch
text formatting, map rendering, payload encoding, AES encryption, chunking, and dedupe
all work together.

**Part 1 is done.**

---

## Part 2 — Feed it CoT (without ATAK, or with ATAK)

### Step 2.1 — Test the live UDP path with the fixtures

This is the same code path ATAK uses, but with data you control. Open two terminals in
the `atakbridge` folder.

**Terminal 1 — the listener** (no watch, prints what the watch would show):

```bash
python atakbridge.py listen --multicast off --port 16969 --self ALPHA-1 --out map.png
```

Expected first lines:

```
listening for CoT on udp 0.0.0.0:16969 (unicast)
ctrl-c to stop
```

**Terminal 2 — send the fixtures** (each CoT event is one UDP datagram):

```bash
python - <<'PY'
import re, socket, time
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
for name in ("fixtures/demo_cot.xml", "fixtures/demo_cot_step2.xml"):
    text = open(name, encoding="utf-8").read()
    for e in re.findall(r"<event\b.*?</event>", text, re.S):
        s.sendto(e.encode(), ("127.0.0.1", 16969))
        time.sleep(0.05)
    time.sleep(0.5)
print("sent both batches")
PY
```

(On Windows PowerShell, `python - <<'PY'` heredocs are not supported by older
PowerShell versions — save the snippet as `send_demo.py` and run
`python send_demo.py`, or use Git Bash/WSL.)

**Expected in Terminal 1:** cards as the first batch arrives, then on the second batch:

```
  [NOTIFY]  ARRIVED: LZ-1 17m 015°NNE
  [buzz]
  [NOTIFY]  HOSTILE NEAR: RAVEN 194m 248°WSW
  [buzz]
[  ...] music: HDG 040°NE  3 CTS 2 WP | NEAR RAVEN 194m 248°WSW
```

`map.png` is rewritten on every change. Press `Ctrl+C` in Terminal 1 to stop.

> `--multicast off` makes the listener bind `0.0.0.0:16969` without joining a multicast
> group. We use port 16969 here so it cannot clash with a real ATAK feed on 6969.

### Step 2.2 — Point real ATAK at the bridge

AtakBridge listens on **UDP 6969**, joined to multicast **239.2.3.1** by default (it
also accepts unicast to that port). Choose the route that matches your ATAK setup:

**Route A — ATAK Mesh SA / multicast (defaults already match).**

1. Put the ATAK phone and the machine running AtakBridge on the **same Wi-Fi network**
   (a phone hotspot works well).
2. In ATAK, enable multicast / Mesh SA output (names vary by ATAK version — look for
   **Mesh SA**, **SA Multicast**, or a multicast network entry, address `239.2.3.1`
   port `6969`).
3. Start the listener: `python atakbridge.py listen` (on a computer) or the Android app
   (Part 4, which holds a `MulticastLock`).
4. Make sure the Wi-Fi does not block client-to-client multicast (guest/public networks
   often do).

**Route B — unicast from a forwarder, TAK server, or another machine.**

```bash
python atakbridge.py listen --multicast off --port 6969
```

Then point your forwarder / TAK server data package at `<this machine's IP>:6969/UDP`
(allow inbound UDP 6969 in the firewall on private networks if asked).

**What to check:** `listen` prints a line every time a CoT batch arrives. If it stays
silent after `listening for CoT on udp …`, nothing is reaching the port — fix the ATAK
network side before looking at the watch side. See `docs/03-cot-and-atak-integration.md`
for details, the CoT field table, and type classification.

**Note on what ATAK sends:** friendly positions and tracks are normally sent as CoT;
waypoints/markers are sent if your ATAK shares them on the same transport; purely local
objects may never leave ATAK (that needs an ATAK plugin — see `docs/01-feasibility.md`).

**Part 2 is done.**

---

## Part 3 — Drive a real watch from your computer

Fastest way to see the watch side, and the bring-up path if you later debug the Android
app. Needs a computer with Bluetooth LE and the `bleak` Python package.

### Step 3.1 — Free the watch's Bluetooth link

The watch serves **one phone session at a time**.

1. On your phone: open **Nothing X**, disconnect the watch, turn off auto-connect (or
   force-stop Nothing X).
2. Disconnect any other phone/tablet from the watch.
3. Keep the watch awake and within a metre or two of the computer.

### Step 3.2 — Install `bleak`

```bash
python -m pip install bleak        # Windows without python on PATH: py -m pip install bleak
```

### Step 3.3 — Run the scripted demo on the watch

```bash
python atakbridge.py run --script demo
```

What happens, in order:

1. The computer scans for a device whose name starts with `CMF Watch`.
2. It connects, asks the watch for its pairing secret over the AT shell, and runs the
   challenge/response handshake.
3. **Accept the pairing prompt on the watch** (terminal prints
   `[state] accept on watch`). The Python `run`/`dump` path pairs fresh each run.
4. Terminal prints `running, ctrl-c to stop`. The watch's **music card** shows
   `HDG 045°NE  3 CTS 2 WP` / `NEAR VIPER 462m 053°NE`; the **contacts screen** gets the
   5-row roster.
5. ~30 s in, the scripted second batch arrives: the watch shows a **notification card**
   `HOSTILE NEAR` (`RAVEN 194m 248°WSW`) and **vibrates**, then `ARRIVED`
   (`LZ-1 17m 015°NNE`) and vibrates; the music card switches to
   `HDG 040°NE  3 CTS 2 WP` / `NEAR RAVEN 194m 248°WSW`.
6. ~60 s in, `VIPER` moves closer → card updates to `NEAR VIPER 121m 053°NE`.
7. ~140 s in, `VIPER` expires → `CONTACT LOST` notification (no buzz) and a 4-row roster.
8. `Ctrl+C` to stop.

> The demo runs in **real time** (about 2.5 minutes) because the scripted delays are
> real seconds when a real watch is attached.

### Step 3.4 — Learn your watch's button codes

```bash
python atakbridge.py dump
```

Pair as above, then press each media button on the watch. Each press prints:

```
button 1
button 2
```

Note which physical button gives which code. Defaults: **1** = select next item (opens
NAV), **2** = toggle overview/nav, **3** = toggle active mode, **4** = back. If your
buttons differ, edit the `Cfg` defaults in `atakbridge.py` (`select_button`,
`screen_button`, `active_button`, `back_button`), or in the Android app the `BTN_*`
constants in `BridgeService.kt`.

### Step 3.5 — Run with live CoT

With the watch connected (Nothing X disconnected) and CoT arriving (Part 2, Step 2.2):

```bash
python atakbridge.py run                                   # listens on multicast 239.2.3.1:6969
python atakbridge.py run --multicast off --port 6969       # unicast only
python atakbridge.py run --self ALPHA-1 --out map.png      # pin your callsign, keep map.png updated
```

Press the watch buttons: **1** cycles the selected contact/waypoint and switches to the
NAV card (`VIPER 462m 053°NE` / `REL R008°  BAT 76%  1.0m/s  Team Member`); **2** toggles
back to the overview; **3** toggles active mode (2 s refresh); **4** goes back. Open
`map.png` on the computer to see the rendered 466×466 map. `Ctrl+C` stops.

**What you just proved:** the watch accepts the cards, contacts roster, notification
cards and vibration, and its button presses drive selection and views.

---

## Part 4 — Build and install the Android app

Everyday setup: the phone does everything, no computer needed.

### Step 4.1 — Install the build tools

Easiest: **Android Studio** (<https://developer.android.com/studio>) — it bundles a JDK
and the Android SDK. On first launch let the setup wizard install the default SDK
(Android 15 / API 35 platform + build tools). You do not need to create a project.

Command-line alternative: install **JDK 17** and the Android **command-line tools**, set
`ANDROID_HOME`, and install `platforms;android-35` + `build-tools;35.0.0` with
`sdkmanager`. Verify with `java -version` (17+).

### Step 4.2 — Build the debug APK

From `tools-for-azzy/atakbridge`:

```bash
cd android
gradle wrapper                 # one-time: creates gradlew / gradlew.bat
./gradlew assembleDebug        # Windows: .\gradlew.bat assembleDebug
```

Or in Android Studio: *File → Open…* → pick `atakbridge/android` → wait for Gradle sync
→ *Build → Build App Bundle(s) / APK(s) → Build APK(s)*.

The APK is written to `android/app/build/outputs/apk/debug/app-debug.apk`.

> `android/` is the source of truth for the app. `python atakbridge.py scaffold DIR`
> copies it elsewhere; edit files under `android/` directly.

### Step 4.3 — Install on the phone

With the phone connected over USB (`adb devices` shows `device`):

```bash
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

Or copy the APK to the phone and tap it in the Files app (allow "Install unknown apps"
when prompted).

### Step 4.4 — Set up the phone app, step by step

1. **Disconnect Nothing X** from the watch (turn off auto-connect).
2. Open **AtakBridge** from the app drawer.
3. **Grant the permission prompts** (Nearby devices/Bluetooth, Notifications).
4. Make sure the phone is on the same Wi-Fi as ATAK's CoT output (or prepare a unicast
   sender — next step).
5. Tap **Start bridge**. The ongoing notification goes `starting` → `watch not found` →
   `pairing` → `accept on watch` → `connected`; the in-app status shows the same.
6. **Accept the pairing prompt on the watch** the first time.
7. Send CoT to the phone. Easiest test without ATAK — from a computer on the same Wi-Fi
   (or USB-tethered), send the fixtures to the phone's Wi-Fi IP on UDP 6969:

   ```bash
   python - <<'PY'
   import re, socket, time
   PHONE_IP = "192.168.1.50"          # <- your phone's Wi-Fi IP (Settings -> About phone -> Status)
   s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
   for name in ("fixtures/demo_cot.xml", "fixtures/demo_cot_step2.xml"):
       text = open(name, encoding="utf-8").read()
       for e in re.findall(r"<event\b.*?</event>", text, re.S):
           s.sendto(e.encode(), (PHONE_IP, 6969))
           time.sleep(0.05)
       time.sleep(0.5)
   print("sent both batches")
   PY
   ```

   (The app's receiver joins multicast **and** is bound to `0.0.0.0:6969`, so plain
   unicast to the phone's IP works. Allow inbound UDP 6969 in any phone firewall.)
8. **Expected:** the app shows the rendered tactical map (300 dp preview), status
   `idle`, and the watch's music card shows `HDG 045°NE  3 CTS 2 WP` /
   `NEAR VIPER 462m 053°NE`; the watch's contacts screen has the 5-row roster. When the
   second batch arrives the watch shows `HOSTILE NEAR` and `ARRIVED` notifications and
   vibrates.

### Step 4.5 — Set your own callsign

By default the app treats the **first friendly ground unit (`a-f-G…`)** it hears as
*you*. To pin your callsign, edit `SELF_CALLSIGN` in
`android/app/src/main/java/dev/venice/atakbridge/service/BridgeService.kt`
(`private const val SELF_CALLSIGN = "ALPHA-1"`), then rebuild and reinstall.

### Step 4.6 — Test the watch controls and alerts

| Action | Expected |
| --- | --- |
| Press button `1` | Selection moves to the next contact (contacts nearest-first, then waypoints/markers); watch switches to the NAV card; the map preview rings the selected item and draws a line to it. |
| Press button `1` repeatedly | Cycles through every contact and waypoint, then wraps around. |
| Press button `2` | Toggles overview ↔ nav card. |
| Press button `3` | Active mode on: map top bar shows `ACT`, phone status says `monitoring`, refreshes every 2 s; press again to return to 30 s. |
| Press button `4` | Back to overview, selection resets to nearest. |

Alerts are tested by the second fixture batch above (hostile inside 300 m → `HOSTILE
NEAR` + buzz; self within 25 m of a waypoint → `ARRIVED` + buzz). A contact that is not
refreshed within its CoT `stale − time` window (fallback 300 s) produces `CONTACT LOST`
(no buzz). To test expiry quickly, send a copy of a friendly event with
`stale` two minutes after `time` and wait.

**Part 4 is done.** The phone now handles everything.

---

## Part 5 — Understand what you are running

### What happens on each batch

1. CoT datagram(s) arrive on UDP 6969 (or the scripted demo yields a batch).
2. Parse each `<event>` → `CotEvent` (uid, type, lat/lon, callsign, course, speed,
   battery, role, TTL from `stale − time`).
3. Ingest into the `Picture`; prune expired events (`lost`).
4. Keep `selected_uid` valid (default = nearest selectable item).
5. If the picture was already primed, evaluate alerts: hostile within 300 m (cooldown
   300 s), waypoint within 25 m (once), lost contacts.
6. Push the card for the current screen if it changed (dedupe).
7. Push the contacts roster if it changed (dedupe).
8. Render the 466×466 map; write `map.png` (Python) / publish to the app preview.
9. Sleep until the next datagram or the refresh timeout (30 s idle, 2 s active).

### Code map — `atakbridge.py`

| Section | What lives there |
| --- | --- |
| CoT events | `classify`, `CotEvent`, `parse_cot`, `ev` |
| Geo math | `haversine_m`, `bearing_deg`, `compass`, `relative_deg`, `fmt_dist`, `fmt_bearing`, `fmt_rel`, `project`, `clip`, `short` |
| Picture | `Picture` — ingest, self resolution, prune, contacts, waypoints, dist/bearing, summary |
| Watch text | `card_overview`, `card_nav`, `roster_rows` |
| Map renderer | `FONT`, `Canvas`, `draw_text`, `_triangle`, `_nice_step`, `render_map` |
| CMF protocol | AES-128-CBC, `Op`, `encode`/`decode`, payload builders/parsers, `SimWatch`, `BleTransport`, `PrintWatch` |
| Bridge | `Cfg`, `ScriptSource`, `CotUdpSource`, `Bridge` |
| Demo + tests | `base_events`, `DEMO_STEPS`, `TestCot` … `TestScaffold` |
| CLI | `cmd_test`, `cmd_scaffold`, `cmd_render`, `_cmd_sim`, `_cmd_listen`, `_cmd_run`, `main` |

### Code map — `android/`

| File | Role |
| --- | --- |
| `cot/CotEvent.kt` | `Kind`, `classifyCot`, `CotEvent` data class |
| `cot/CotParser.kt` | `XmlPullParser`-based CoT parser (mirrors `parse_cot`) |
| `cot/CotReceiver.kt` | UDP listener thread: multicast join + unicast, parses, calls back |
| `geo/Geo.kt` | Haversine, bearing, compass, relative, formatting, projection, clip |
| `tactical/Picture.kt` | Synchronised tactical picture (ingest, prune, sort, dist/bearing) |
| `tactical/WatchText.kt` | Overview/nav cards and roster rows (mirrors the Python views) |
| `tactical/MapBus.kt` | `StateFlow` for the latest map bitmap and status |
| `map/MapRenderer.kt` | Android Canvas renderer for the 466×466 map |
| `cmf/Cmf*.kt` | CMF protocol (ops, frame/AES, crypto, payloads, BLE link) |
| `service/BridgeService.kt` | Foreground service: receiver, tick loop, alerts, dedupe, watch link, map render |
| `service/BootReceiver.kt` | Restarts the service after reboot |
| `ui/MainActivity.kt` | Map preview, status, start/stop, permissions |

### Things you might want to change

| What | Python | Android |
| --- | --- | --- |
| Idle / active cadence | `Cfg.idle_s`, `active_s` (or `run --idle/--active`) | `BridgeService.IDLE_MS`, `ACTIVE_MS` |
| Contact expiry fallback | `Cfg.stale_s` (`--stale`) | `BridgeService.STALE_MS` |
| Hostile-near radius / cooldown | `Cfg.alert_m`, `alert_cooldown_s` | `ALERT_M`, `ALERT_COOLDOWN_MS` |
| Arrival radius | `Cfg.arrive_m` (`--arrive`) | `ARRIVE_M` in `BridgeService.kt` and `WatchText.kt` |
| Button codes | `Cfg.select_button`, `screen_button`, `active_button`, `back_button` | `BTN_*` in `BridgeService.kt` |
| CoT port / multicast | CLI `--port`, `--multicast` | `COT_PORT`, `COT_MULTICAST` in `BridgeService.kt` |
| Self identity | `--self NAME_OR_UID` | `SELF_CALLSIGN` in `BridgeService.kt` |
| Roster size | `Cfg.max_roster` | `WatchText.roster(pic, now, limit)` |

---

## Part 6 — Testing checklist

| # | Test | How | Pass looks like |
| --- | --- | --- | --- |
| 1 | CoT + geo + picture + views + protocol + pipeline | `python atakbridge.py test` | `51 tests, 0 failures, 0 errors` |
| 2 | Map render from fixture | `python atakbridge.py render fixtures/demo_cot.xml --self ALPHA-1 --out map.png` | table printed, `map.png` shows 6 markers + labels |
| 3 | Simulated full scenario | `python atakbridge.py sim --out map.png` | `13 watch events, 24 frames`; HOSTILE NEAR, ARRIVED, CONTACT LOST present |
| 4 | Live UDP path | `listen` + fixture sender (Part 2 Step 2.1) | cards printed; second batch prints ARRIVED + HOSTILE NEAR |
| 5 | Real ATAK feed | `listen` with ATAK Mesh SA or unicast | lines appear as ATAK sends CoT |
| 6 | Real watch BLE | `python atakbridge.py run --script demo` | music card + roster on watch; notifications + buzz on batch 2 |
| 7 | Button codes | `python atakbridge.py dump` then press watch buttons | `button N` lines |
| 8 | Android build | `./gradlew assembleDebug` in `android/` | `BUILD SUCCESSFUL`, APK exists |
| 9 | Android live CoT + map preview | send fixture to phone IP:6969 | app shows map preview, status `idle` |
| 10 | Android watch link | Start bridge, accept on watch | watch music card + contacts roster mirror the picture |
| 11 | Interaction | buttons 1/2/3/4 | selection cycles, screen toggles, `ACT` shows in preview, back works |

If any row fails, jump to the matching item in
[`06-verification.md`](06-verification.md) (U1–U9): each has the likely causes, the next
step to try, and what to record for a report.

---

## Part 7 — Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| `python` not recognised | Python not on PATH | Reinstall with "Add to PATH", or use `py` on Windows. |
| `python atakbridge.py test` fails on import | Wrong folder | `cd tools-for-azzy/atakbridge`. |
| `render` prints "no CoT events found" | Wrong file / not CoT | Check the file contains `<event …>…</event>` blocks. |
| `listen` prints only "listening…" forever | Nothing arriving on UDP 6969 | Check ATAK Mesh SA is enabled, same Wi-Fi, multicast allowed; or test with the fixture sender on port 16969 first; or use unicast (`--multicast off`) with a forwarder. |
| `listen` gets CoT but watch shows nothing | Watch side problem (next rows) | Test `listen` first; it prints the cards. |
| `run` prints `watch not found` | Nothing X still connected / watch asleep / Bluetooth off | Disconnect Nothing X (disable auto-connect), keep watch awake and close, retry. |
| Pairing times out / `bad watch signature` | Prompt not accepted in time | Retry and accept on the watch promptly. |
| Music card does not appear | Watch not on media card / payload rejected | Check the watch's music widget; make sure watch firmware shows media cards. |
| Watch text stale after stopping | Last music card persists by design | Start again, or play media from Nothing X. |
| Contacts screen not updating | Roster unchanged (dedupe) or contacts screen not opened | Open the watch's contacts; change positions/contacts to force a new roster. |
| `gradle` not recognised | No Gradle/wrapper yet | Use Android Studio, or install Gradle once to run `gradle wrapper`. |
| Gradle: `SDK location not found` | `ANDROID_HOME` missing | Open in Android Studio once, or set `ANDROID_HOME`. |
| Gradle: JDK error | Wrong Java | Install JDK 17 / set `JAVA_HOME`, or use Android Studio's JDK. |
| Android app status stuck `waiting for CoT` | No CoT reaching the phone | Same Wi-Fi as ATAK, multicast allowed, or unicast to phone IP:6969; allow UDP 6969 through firewall. |
| Android app shows map but watch not updating | Watch link down | Check status: `watch not found` → Nothing X; `pairing` → accept on watch. |
| `HOSTILE NEAR` never fires | Hostile farther than 300 m, or first batch (suppressed) | Move hostile within 300 m in a later batch, or raise `alert_m`. |
| `ARRIVED` never fires | Waypoint farther than 25 m | Move self within 25 m in a later batch, or raise `arrive_m`. |
| Alert fires again after 5 min | Cooldown expired while hostile still near | Expected; adjust `alert_cooldown_s` / `ALERT_COOLDOWN_MS`. |
| Contacts vanish quickly | Short CoT `stale − time` TTL | ATAK's stale duration is short, or event has short TTL; `--stale` only applies when CoT times are unusable. |

### FAQ

**Why doesn't the watch show the map image?** Stock Watch Pro 3 firmware has no surface
for dynamic images — custom watchfaces are static, and the protocol's surfaces are text
records. The map is rendered on the phone side (app preview + `map.png`); the watch gets
the text picture. See `docs/01-feasibility.md`.

**Does AtakBridge interfere with ATAK?** No. It only listens to CoT UDP datagrams; it
never sends to ATAK or changes its configuration.

**Where does the "contacts list" on the watch come from?** AtakBridge writes the roster
into the watch's contacts screen via the same protocol Nothing X uses; it is silent and
scrollable, and only re-sent when rows change.

**Can I use both RadiaBridge and AtakBridge with the same watch?** Not at the same time
from one phone — the watch serves one BLE session. Stop one bridge before starting the
other (both apps can stay installed).

**Why is my own position not marked?** No `a-f-G…` event (or matching `--self` /
`SELF_CALLSIGN`) has been received yet. The map centres on the first item and cards show
`NO SELF POSITION` / `--`.

**What is still unverified?** Real Watch Pro 3 BLE behaviour, real ATAK CoT output on
your network, and the Android app's first compile (no Android SDK was available where
the repo was assembled). The checklist in Part 6 surfaces each of those quickly. For the
full claim-by-claim ledger — what is verified, at what level, what each gap means, and a
numbered test plan for every unverified item — see
[`06-verification.md`](06-verification.md). If a hardware test fails, the
[bring-up report template](06-verification.md#bring-up-report-template) lists what to
include in a GitHub issue.
