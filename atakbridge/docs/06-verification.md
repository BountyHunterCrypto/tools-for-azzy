# AtakBridge — verification: what is proven, what is not, and how to test it

This document is the honest ledger for AtakBridge. It says exactly what has been
verified, at what level, what each claim means, and — for everything not yet verified —
the step-by-step test you can run on your own hardware, what a pass looks like, and what
to do if it fails.

The shared model for the whole repo is in [`../../VERIFICATION.md`](../../VERIFICATION.md).
Terms are defined in [`../../docs/GLOSSARY.md`](../../docs/GLOSSARY.md).

> **Scope reminder:** AtakBridge is a hobby/learning project built from a training brief.
> It is **not** for operational, tactical, or safety use. ATAK stays the system of
> record; the watch is a supplementary display.

---

## How to read this document

AtakBridge was assembled **without a physical watch, a physical Android phone running
ATAK, or a JDK/Android SDK**. Three levels of verification are used:

| Level | Badge | What it means |
| --- | --- | --- |
| Automated, simulated watch | ✅ **L1** | A test in `python atakbridge.py test` (also run in CI on Python 3.10, 3.12, 3.13) passed. It proves logic, byte layouts, crypto, geo math, map rendering, and orchestration against an in-process simulated watch and CoT fixtures. It does **not** prove real hardware, the real ATAK network, or the Android app. |
| Exercised manually on a computer | ✅ **L2** | The command was actually run while assembling the repo (CLI, map PNG output, UDP listener receiving fixture CoT over unicast **and** multicast, scaffold). |
| Needs your hardware / network | ⚠️ **L3** | Not verified here. Each item below has a numbered test plan. |

**What "verified" means in one sentence:** the listed behaviour is proven *at the level
shown and no higher* — ✅ L1/L2 results are never a claim about a physical Watch Pro 3,
real ATAK output on your network, or the Android app on your phone.

**Why the simulator is not proof of the watch:** `SimWatch` (tests / `sim`) and
`BleTransport` (real watch) share the same framing, AES, and handshake code. A simulator
pass proves the code matches the community protocol specification as written. Whether
CMF's firmware agrees is what the L3 tests check.

---

## Part A — Verified claims (✅)

Reproduce everything in this section on any computer with Python 3.10+:

```bash
cd atakbridge
python atakbridge.py test                                              # 51 tests
python atakbridge.py render fixtures/demo_cot.xml --self ALPHA-1 --out map.png
python atakbridge.py sim --out map.png
```

| # | Claim | Level | Evidence | What it means in plain English |
| --- | --- | --- | --- | --- |
| A1 | CoT XML is parsed correctly | ✅ L1 | `TestCot` (all fields, multiple events, bad XML skipped, missing detail defaults, TTL from `stale − time`, classification) | ATAK's standard event format is understood; malformed datagrams are ignored, not fatal. |
| A2 | CoT types are classified into friendly / hostile / neutral / unknown / waypoint / marker | ✅ L1 | `TestCot.test_classify` | `a-f*` = friendly, `a-h*` = hostile, `b-m-p-w*` = waypoint, other `b*` = marker, etc. |
| A3 | Geo math is correct | ✅ L1 | `TestGeo` (haversine, cardinal bearings, compass, relative wrap, formatting, projection, UTF-8-safe clipping) | Distances in metres/km, bearings with compass points, and left/right relative angles are computed correctly. |
| A4 | Tactical picture: self resolution, distance-sorted contacts excluding self, waypoints, expiry | ✅ L1 | `TestPicture` | The nearest contact is first, you are not listed as your own contact, and expired events are removed. |
| A5 | Watch cards and contacts roster text are correct | ✅ L1 | `TestCards` (overview, nav contact/hostile/waypoint, fallback, roster, no-self, no-data) | The two-line music card and the 20-row roster contain the right strings and stay within byte limits. |
| A6 | Map renderer produces a valid 466×466 PNG with the right colours | ✅ L1 | `TestMap` (header/size, empty map, self-only map, determinism, hostile red + self cyan + waypoint orange pixels present) | The phone-side map image is well-formed, repeatable, and actually draws each affiliation. |
| A7 | CMF protocol: AES vector, framing, CRC rejection, chunking, payload round-trips | ✅ L1 | `TestProtocol` | The watch frames (including the chunked 20-row roster) are encoded to the community spec. |
| A8 | Simulated watch handshake and push | ✅ L1 | `TestSimWatch` | Auth and encrypted session key derivation are internally consistent. |
| A9 | Full pipeline: initial push + roster, dedupe, buttons (select/screen/active/back), alert suppression on first batch, HOSTILE NEAR + cooldown, ARRIVED once, CONTACT LOST, map file, demo script | ✅ L1 | `TestPipeline` (15 tests) and `python atakbridge.py sim` → `13 watch events, 24 frames` | The orchestration behaves end-to-end exactly as documented. |
| A10 | `render` prints the expected picture table and writes the map; `sim` writes the map | ✅ L2 | Ran on Windows: fixture → 5 rows + cards + 466×466 `map.png` | The CLI and PNG output work on a real OS. |
| A11 | UDP listener receives CoT over unicast **and** multicast | ✅ L2 | `listen --multicast off --port 16969` + fixture sender → cards, roster, `HOSTILE NEAR`/`ARRIVED`; default multicast on port 16970 → map written | The networking path ATAK would use works on a real machine. |
| A12 | `scaffold DIR` copies the Android tree and it matches `android/` | ✅ L2 + CI | `TestScaffold`, CI `diff -r` | The Android folder is complete and copyable. |

**Not covered by Part A:** anything involving a physical watch, real ATAK on your
network, or compiling/running the Android app. Those are Part B.

---

## Part B — Unverified claims (⚠️) and how to test them

For every item: **why it is unverified**, **what it means**, **how to test**, **pass
looks like**, **if it fails**.

Before starting: complete the tutorial's
[Part 3 setup](../docs/05-tutorial.md#part-3--drive-a-real-watch-from-your-computer)
(disconnect Nothing X, `pip install bleak`) and have your ATAK phone on the same network
(for U7+).

---

### U1 — Real CMF Watch Pro 3 pairing and frames

- **Status:** ⚠️ unverified (needs a physical Watch Pro 3 + a computer with Bluetooth LE).
- **Why unverified:** pairing, the AT shell, write timing, and the card/roster frames
  were only exercised against the simulated watch.
- **What it means:** the computer must find the watch, pair, authenticate, and push the
  music card and contacts roster. Until this works, nothing reaches the watch.
- **How to test:**
  1. Disconnect Nothing X (turn off auto-connect). Keep the watch awake and close.
  2. Run `python atakbridge.py run --script demo`.
  3. Accept the pairing prompt on the watch when the terminal prints
     `[state] accept on watch`.
  4. Wait for `[state] connected`, `running, ctrl-c to stop`, and the first `music:` line.
- **Pass looks like:** the watch's music card shows `HDG 045°NE  3 CTS 2 WP` /
  `NEAR VIPER 462m 053°NE`.
- **If it fails:**
  - `watch not found` → Nothing X still owns the link (force-stop it), watch asleep/far,
    computer Bluetooth off, or another phone connected.
  - Timeout after `accept on watch` → prompt not accepted in time; retry.
  - `bad watch signature` / `GETSECRET failed` → firmware/AT shell differs from the
    community spec; capture output + firmware version and report (same bring-up path as
    RadiaBridge U1).
  - Frames sent but nothing visible → see U2.

---

### U2 — Contacts roster on the watch

- **Status:** ⚠️ unverified (needs the watch).
- **Why unverified:** the roster payload is unit-tested and chunked correctly, but the
  watch's contacts screen rendering is firmware behaviour.
- **What it means:** the contacts list is the "contact list view" on the watch: up to 20
  rows of `name` + `distance bearing` (e.g. `VIPER` / `462m 053°NE`), silent and
  scrollable.
- **How to test:**
  1. With `run --script demo` running (U1 passed), open the watch's contacts screen.
  2. Look for rows `VIPER`, `BRAVO`, `! RAVEN`, `WP LZ-1`, `MK OBJ-7` with distance and
     bearing details.
- **Pass looks like:** five readable rows, nearest first, with `! ` on the hostile and
  `WP `/`MK ` prefixes on waypoint/marker.
- **If it fails:**
  - Nothing appears → the contacts surface may be populated only by the official app
    (or overwritten when Nothing X reconnects). Confirm the terminal printed
    `roster: N rows` (the frames were sent).
  - Rows look garbled → note the exact layout; the payload is 32 B name + 25 B detail
    per row per the community spec.
  - Only the first rows appear → chunking/MTU difference; note it.

---

### U3 — Alert cards and vibration

- **Status:** ⚠️ unverified (needs the watch).
- **Why unverified:** notification + FIND_WATCH payloads are unit-tested; the overlay
  and vibration on hardware are not.
- **What it means:** the watch must show a notification card and buzz when a hostile
  comes within 300 m (`HOSTILE NEAR`), when you arrive within 25 m of a waypoint
  (`ARRIVED`), and show a card without buzz when a contact expires (`CONTACT LOST`).
- **How to test:**
  1. Keep `run --script demo` running: at ~30 s it prints `HOSTILE NEAR: RAVEN 194m
     248°WSW [buzz]` and `ARRIVED: LZ-1 17m 015°NNE [buzz]`.
  2. Watch the watch at those moments.
  3. Or do the live version: `listen` / Android app + the two fixture files (tutorial
     Part 2 Step 2.1 / Part 4 Step 4.4).
- **Pass looks like:** two notification cards appear (`HOSTILE NEAR`, `ARRIVED`) and the
  watch vibrates for each; at ~140 s a `CONTACT LOST` card appears without vibration.
- **If it fails:**
  - Cards appear but no vibration → `FIND_WATCH` payload/opcode may differ on your
    firmware; note it.
  - No card at all → check the terminal printed the `NOTIFY` line; if so the
    notification opcode/payload may differ.

---

### U4 — Media button mapping

- **Status:** ⚠️ unverified (needs the watch).
- **Why unverified:** button codes are hardware/firmware dependent and were never
  observed on a real watch.
- **What it means:** the bridge assumes media button `1` = select next (opens NAV),
  `2` = toggle overview/nav, `3` = toggle active mode, `4` = back. If your watch sends
  other codes, those actions will not respond until remapped.
- **How to test:**
  1. Run `python atakbridge.py dump` and pair as in U1.
  2. Press each media button on the watch, one at a time; note each printed `button N`.
  3. With `run --script demo` or live CoT, press the button you mapped to "select next"
     and check the watch switches to the NAV card (`VIPER 462m 053°NE` / `REL R008° …`).
- **Pass looks like:** pressing the select button changes the music card to the NAV
  view; pressing it again moves to the next contact/waypoint; the screen button toggles
  back to the overview; active shows `ACT` on the map preview; back returns to overview.
- **If it fails / after learning the codes:**
  - No `button N` lines → button notifications may not be delivered on your firmware;
    note it.
  - Remap in Python: change the `Cfg` defaults (`select_button`, `screen_button`,
    `active_button`, `back_button`) at the top of the `Cfg` class in `atakbridge.py`.
  - Remap in Android: change `BTN_SELECT`, `BTN_SCREEN`, `BTN_ACTIVE`, `BTN_BACK` in
    `BridgeService.kt` and rebuild.

---

### U5 — Android app compiles

- **Status:** ⚠️ unverified (no JDK/Android SDK was available where the repo was built).
- **Why unverified:** the Kotlin sources were written and reviewed but never compiled.
- **What it means:** the Android app is the everyday way to use AtakBridge (phone
  receives CoT, renders the map preview, and drives the watch).
- **How to test:**
  1. Install Android Studio (bundled JDK + SDK) or JDK 17 + Android SDK with platform 35
     and build-tools 35.
  2. `cd atakbridge/android && gradle wrapper && ./gradlew assembleDebug`
     (Windows: `.\gradlew.bat assembleDebug`), or open the folder in Android Studio and
     use *Build → Build APK(s)*.
- **Pass looks like:** `BUILD SUCCESSFUL` and
  `android/app/build/outputs/apk/debug/app-debug.apk` exists.
- **If it fails:** copy the first Gradle error. Likely causes: JDK version (needs 17),
  missing SDK platform 35 / `ANDROID_HOME`, or a Kotlin/Compose API mismatch. The app
  cannot be tested on a phone until this passes.

---

### U6 — Android app runtime on a phone

- **Status:** ⚠️ unverified (needs an Android phone + the watch).
- **Why unverified:** the app has never been run on a device.
- **What it means:** the app must request permissions, hold a multicast lock, receive
  CoT on UDP 6969, render the map preview, connect to the watch, and react to buttons.
- **How to test (tutorial Part 4, Steps 4.3–4.6):**
  1. `adb install -r android/app/build/outputs/apk/debug/app-debug.apk`.
  2. Disconnect Nothing X; open AtakBridge; grant Nearby devices/Bluetooth and
     Notifications.
  3. Tap **Start bridge**; accept the pairing prompt on the watch; status becomes
     `connected`.
  4. From a computer on the same Wi-Fi, send the two fixtures to `<phone-ip>:6969`
     (unicast) — or let ATAK send mesh CoT.
  5. Check: in-app map preview shows the tactical map; status shows `idle`; watch music
     card and roster update; on the second fixture batch the watch shows `HOSTILE NEAR`
     and `ARRIVED` and vibrates.
  6. Press watch buttons: selection cycles, screen toggles, active shows `ACT` on the
     preview, back works.
- **Pass looks like:** all of step 5–6 behave as written.
- **If it fails:**
  - App crashes on start → capture `adb logcat -s AndroidRuntime` and report.
  - Status `waiting for CoT` forever → nothing reaching UDP 6969: check same Wi-Fi,
    allow UDP 6969 through the phone firewall, try unicast to the phone's IP, or use a
    forwarder. Verify first with `python atakbridge.py listen` on a computer.
  - `watch not found` forever → Nothing X still connected; force-stop it, toggle
    Bluetooth, retry.
  - Map preview updates but watch silent → watch link not connected (check status).
  - Multicast not received on Wi-Fi → some networks block client-to-client multicast; use
    unicast to the phone's IP, or a forwarder.
  - App killed when the phone sleeps → disable battery optimisation for AtakBridge (U9).

---

### U7 — Real ATAK CoT reaches the bridge

- **Status:** ⚠️ unverified (needs ATAK + a detector-free CoT network/device).
- **Why unverified:** the bridge was tested with fixture CoT and a UDP sender, not with
  a real ATAK device on a real network.
- **What it means:** ATAK must actually emit CoT that reaches UDP 6969. Two supported
  routes: **ATAK's native mesh output** (multicast `239.2.3.1:6969`, no server needed) or
  **unicast** from a self-hosted TAK server / forwarder pointed at the bridge. Which
  objects arrive depends on what ATAK shares on that transport (positions and tracks
  normally; waypoints/markers only if shared; purely local objects never leave ATAK
  without a plugin).
- **How to test:**
  1. Put the ATAK phone and the bridge machine/phone on the same Wi-Fi (a hotspot works
     well).
  2. Enable ATAK's multicast / Mesh SA output (names vary by ATAK version — look for
     **Mesh SA**, **SA Multicast**, or a multicast network entry, `239.2.3.1:6969`).
  3. Run `python atakbridge.py listen` (defaults: UDP 6969, multicast 239.2.3.1) or use
     the Android app.
  4. Move your ATAK device (or have a teammate move) and watch for card lines.
  5. Optionally add a waypoint in ATAK and check whether it appears as a `WP …` roster
     row.
- **Pass looks like:** lines appear as ATAK sends CoT; your callsign shows as self
  (or pin it, U8); contacts appear with distance/bearing; a waypoint appears if ATAK
  shares it.
- **If it fails:**
  - Nothing arrives → confirm ATAK is actually sending multicast (Mesh SA enabled) and
    the Wi-Fi allows multicast; test with the fixture sender on port 16969 first to
    prove the bridge side; or switch to unicast: run `listen --multicast off` and point
    a forwarder / TAK server data package at `<ip>:6969/UDP`.
  - Some objects missing (local markers, private waypoints) → expected with CoT-only;
    they need the ATAK plugin route (not implemented — see
    [`01-feasibility.md`](01-feasibility.md)).
  - Your own position is missing → no `a-f-G…` event reached the bridge; check ATAK is
    sharing its own SA on that transport.
- **Record:** ATAK version, which objects arrived, network type (hotspot/router),
  multicast or unicast.

---

### U8 — Self identification with real callsigns

- **Status:** ⚠️ unverified (needs real ATAK traffic).
- **Why unverified:** tested with fixtures only.
- **What it means:** AtakBridge must know which CoT event is *you* so distance, bearing
  and the self arrow are right. Default: the first friendly ground unit (`a-f-G…`) heard.
  If a teammate's event arrives first, the map would centre on them.
- **How to test:**
  1. Run with real ATAK traffic (`listen` or the app) and see which callsign is marked
     as self (the map centres on it; the overview heading/count is relative to it).
  2. If it is wrong, pin yours:
     - Python: `python atakbridge.py run --self YOURCALLSIGN` (or your CoT uid).
     - Android: set `SELF_CALLSIGN` in `BridgeService.kt` and rebuild.
  3. Re-check that distances now match what ATAK shows for the nearest contact.
- **Pass looks like:** the self arrow sits on your real position and distances match
  ATAK's own distance readouts within rounding.
- **If it fails:** check that your ATAK shares your own position over the same transport
  (U7); confirm the callsign spelling/case (matching is case-insensitive) or use the
  uid.

---

### U9 — Battery and background behaviour

- **Status:** ⚠️ unverified (needs a phone + watch).
- **Why unverified:** never measured.
- **What it means:** the Android app is a foreground service holding a BLE link and a
  Wi-Fi multicast lock. It should keep running with the screen off; if Android kills it,
  the watch keeps its last card and the app preview stops updating.
- **How to test:**
  1. Start the bridge; note battery % and time.
  2. Lock the phone for 1 hour with CoT arriving periodically.
  3. Check that the map preview and watch card still update afterwards.
- **Pass looks like:** updates continue; battery drain is acceptable to you.
- **If it fails:** disable battery optimisation / allow background activity for
  AtakBridge, then retest.

---

## Part C — By design (not bugs, not unverified)

- **No live map bitmap on the watch.** Stock firmware has no surface for dynamic images
  (custom watchfaces are static; protocol surfaces are text records). The 466×466 map is
  rendered phone-side (`map.png` / in-app preview); the watch shows text cards, the
  roster, and alerts. A watch-side interactive map would need experimental custom
  firmware — see [`01-feasibility.md`](01-feasibility.md).
- **No zoom/pan.** Watch → phone input is media buttons only; the map auto-fits all
  visible items.
- **"Open tactical map display" is the always-on music card**, and the "contact list
  view" is the watch's contacts screen (roster).
- **Alerts are suppressed on the very first batch** so joining a busy network does not
  buzz for every existing contact. Alerts after that are immediate (the UDP loop wakes
  on each datagram).
- **No ATAK plugin / no local-only objects.** CoT over UDP is the supported path; the
  plugin route is future work.
- **No cloud service.** ATAK's native mesh or your own self-hosted TAK server/forwarder
  is all that is needed.
- **Nothing X must be disconnected** (one phone session per watch), and the watch
  cannot run standalone — it always needs the phone/computer bridge.

---

## Recommended bring-up order

1. `python atakbridge.py test`, `render fixtures/demo_cot.xml`, `sim` (L1/L2 — no
   hardware).
2. `listen` + fixture sender over unicast and multicast (L2 — proves the networking).
3. U7 (`listen` with real ATAK CoT) — confirms real data arrives; U8 (self callsign).
4. U1 → U2 → U3 → U4 (`run --script demo`, `dump`) — confirms the watch side from a
   computer.
5. U5 (build) → U6 (install and run) → U9 (battery) — confirms the everyday phone setup.

---

## Bring-up report template

If something fails, copy this into a GitHub issue and fill it in:

```
Tool: AtakBridge
Item: U__ (which test above)
Result: pass / fail
Computer OS + Python version:
Phone model + Android version:
Watch model + firmware version:
ATAK version + how CoT was sent (Mesh SA multicast / TAK server / forwarder / fixtures):
Network (hotspot / home router / other):
Command run:
Exact output / error:
What the watch showed (if anything):
```
