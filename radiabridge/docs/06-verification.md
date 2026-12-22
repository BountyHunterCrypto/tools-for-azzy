# RadiaBridge — verification: what is proven, what is not, and how to test it

This document is the honest ledger for RadiaBridge. It says exactly what has been
verified, at what level, what each claim means, and — for everything not yet verified —
the step-by-step test you can run on your own hardware, what a pass looks like, and what
to do if it fails.

The shared model for the whole repo is in [`../../VERIFICATION.md`](../../VERIFICATION.md).
Terms are defined in [`../../docs/GLOSSARY.md`](../../docs/GLOSSARY.md).

---

## How to read this document

RadiaBridge was assembled **without a physical watch, a physical Android phone, or a
JDK/Android SDK**. Three levels of verification are used:

| Level | Badge | What it means |
| --- | --- | --- |
| Automated, simulated watch | ✅ **L1** | A test in `python radiabridge.py test` (also run in CI on Python 3.10, 3.12, 3.13) passed. It proves logic, byte layouts, crypto, state machines, and orchestration against an in-process simulated watch. It does **not** prove real hardware behaves the same. |
| Exercised manually on a computer | ✅ **L2** | The command was run for real while assembling the repo (CLI, file output, scaffold). |
| Needs your hardware | ⚠️ **L3** | Not verified here. Each item below has a numbered test plan. |

**What "verified" means in one sentence:** the listed behaviour is proven *at the level
shown and no higher* — ✅ L1/L2 results are never a claim about a physical Watch Pro 3,
the RadiaCode app on your phone, or the Android app on your device.

**Why the simulator is not proof of the watch:** `SimWatch` (used by the tests and
`sim`) and `BleTransport` (real watch) share the same framing, AES, and handshake code.
A simulator pass proves the code matches the community protocol specification as
written. Whether CMF's firmware agrees is exactly what the L3 tests check.

---

## Part A — Verified claims (✅)

Reproduce everything in this section on any computer with Python 3.10+:

```bash
cd radiabridge
python radiabridge.py test      # 48 tests
python radiabridge.py sim       # simulated end-to-end run
```

| # | Claim | Level | Evidence | What it means in plain English |
| --- | --- | --- | --- | --- |
| A1 | AES-128-CBC encryption/decryption is correct | ✅ L1 | `TestAes.test_fips197_block`, `test_cbc_vector` | The encryption used for every watch frame matches the official FIPS-197 and NIST test vectors, so the cipher itself is not the weak link. |
| A2 | CMF frame encode/decode is correct, including chunking and CRC | ✅ L1 | `TestFrame` (round-trip, small-MTU chunking, header layout, CRC tamper rejection, padding boundary) | Frames are built to the community spec, large payloads split and reassemble, and a corrupted frame is rejected instead of shown. |
| A3 | Music, notification, weather, contacts, and time payloads have the right byte layout | ✅ L1 | `TestPayloads` | The two-line music card, alarm notification, fallback weather slot and contacts log are encoded exactly as the watch expects (as specified). |
| A4 | RadiaCode notification text is parsed correctly | ✅ L1 | `TestParser` (nSv/µSv/mSv/µR/R, decimal commas, CPS→CPM, garbage rejection, missing CPM) | Whatever unit the RadiaCode app uses, the reading is normalised to µSv/h and CPM; non-reading text is ignored rather than read as zero. |
| A5 | Dose is integrated by trapezoid, never `rate × elapsed` | ✅ L1 | `TestIntegrator.test_trapezoid_value`, `test_beats_rate_times_elapsed` | A sudden spike does not retroactively inflate the dose for the whole preceding interval. |
| A6 | Gaps are clamped at 90 s and `NO DATA` pauses the integral | ✅ L1 | `test_gap_clamped`, `test_pause_adds_no_dose_across_gap`, `TestPipeline.test_no_data_gap_does_not_add_phantom_dose` | If the phone sleeps or the RadiaCode app dies, the missing time adds no phantom dose. |
| A7 | Alarm logic: dwell, hysteresis, latching, non-latching clear, acknowledge, dose trip, elapsed format | ✅ L1 | `TestAlarm` | A single spike does not alarm; an alarm needs the threshold held for the dwell time; latching alarms stay until acknowledged; non-latching ones clear only after the reading stays below the hysteresis band for the clear time. |
| A8 | Alarm dwell/clear timers do not span a `NO DATA` gap | ✅ L1 | `test_dwell_does_not_span_no_data_gap` | A reading before an outage cannot combine with one after it to trigger or clear an alarm. |
| A9 | Full loop against the simulated watch: readings reach the card, duplicates are not resent, alarm sends card + buzz, ack works, event dose reported, custom button codes work | ✅ L1 | `TestPipeline` (14 tests) | The orchestration behaves end-to-end: idle 30 s, active 2 s, alarm 1 s; dedupe; acknowledge; remappable buttons. |
| A10 | Simulated watch handshake accepts the right signature and rejects a bad one | ✅ L1 | `TestSimWatch` | The challenge/response auth and encrypted session key derivation are internally consistent. |
| A11 | The demo script produces the documented sequence | ✅ L1 | `python radiabridge.py sim` → `26 watch events, 33 frames`; `test_demo_script_end_to_end` | Background → elevated → dwell → alarm + card + buzz → latching stays → event dose accumulates. |
| A12 | `scan` fails gracefully without adb; `--help` works; `run --active-button/--ack-button` exist | ✅ L2 | Ran on Windows: prints "no RadiaCode reading found (is adb connected and the app running?)" and exits 0 | Missing tools produce a clear message instead of a traceback. |
| A13 | Watchface `dial.png` renders at 466×466 | ✅ L2 | `python watchface/make_dial.py` → 466×466 PNG | The cosmetic dial generator works (it is decoration, not the live readout). |
| A14 | `scaffold DIR` writes the Android tree and it matches `android/` | ✅ L2 + CI | `python radiabridge.py scaffold /tmp/x && diff -r /tmp/x/android android` (CI step) | The committed Android app is exactly what the single-file tool generates. |

**Not covered by Part A:** anything involving a physical watch, the real RadiaCode app
on a phone, or compiling/running the Android app. Those are Part B.

---

## Part B — Unverified claims (⚠️) and how to test them

Do these in order. Each one is independent enough that a failure tells you which layer
is wrong. For every item: **why it is unverified**, **what it means**, **how to test**,
**pass looks like**, **if it fails**.

Before starting: complete the tutorial's
[Part 3 setup](../docs/05-tutorial.md#part-3--drive-a-real-watch-from-your-computer)
(disconnect Nothing X, `pip install bleak`) and have the RadiaCode app connected to your
detector on a phone (for U5+).

---

### U1 — Real CMF Watch Pro 3 pairing and authentication

- **Status:** ⚠️ unverified (needs a physical Watch Pro 3 + a computer with Bluetooth LE).
- **Why unverified:** the handshake was only executed against the simulated watch and
  unit vectors. The real watch's AT shell, challenge/response, and write timing have
  never been exercised here.
- **What it means:** the computer must find the watch, read its pairing secret, complete
  the SHA-256 challenge/response, and accept the prompt on the watch. If this works,
  every later watch test is possible. If it fails, nothing can reach the watch yet.
- **How to test:**
  1. Disconnect Nothing X on the phone and turn off auto-connect. Keep the watch awake
     and near the computer.
  2. Run `python radiabridge.py run --script demo` (from the `radiabridge` folder).
  3. Watch the terminal for `[state] pairing`, `[state] accept on watch`, then
     **accept the prompt on the watch**, then `[state] connected` and
     `running, ctrl-c to stop`.
- **Pass looks like:** `[state] connected` appears within the pairing timeout and the
  demo starts printing `music:` lines.
- **If it fails:**
  - `watch not found` → Nothing X still owns the link (force-stop it), watch asleep or
    too far, computer Bluetooth off, or another device connected to the watch.
  - `accept on watch` then timeout → the prompt was not accepted in time; retry.
  - `bad watch signature` / `GETSECRET failed` → the watch firmware's AT shell or
    pairing differs from the community spec. Capture the terminal output and the watch
    firmware version; this is the most important thing to report.
  - `TimeoutError` on a request → write timing/MTU difference; retry once, then report.
- **Record:** watch model/firmware version, OS of computer, exact error.

---

### U2 — Music card rendering on the watch

- **Status:** ⚠️ unverified (needs the watch).
- **Why unverified:** the card payload layout is unit-tested, but whether the watch
  renders two lines, truncates, stays silent, and updates in place is firmware behaviour.
- **What it means:** the music card is the **readout**. Line 1 is the dose rate
  (`0.12 uSv/h`), line 2 is CPM + cumulative dose (`14 CPM  D 0.043 uSv`). If the watch
  does not render it, the tool has no visible readout (fallback: weather city slot).
- **How to test:**
  1. After U1 passes, let `run --script demo` continue.
  2. Look at the watch's music/media card (or open the music widget on the watch).
  3. Wait ~60 s and watch it change from `0.12 uSv/h` to `0.31 uSv/h`.
- **Pass looks like:** two text lines appear, change in place, and the watch does **not**
  vibrate on each change.
- **If it fails:**
  - Nothing appears → check the watch's music widget/screen is reachable; confirm the
    demo printed `music:` lines (the frames were sent).
  - Text is garbled/truncated → note the exact rendering; try shorter strings.
  - Music card rejected entirely → the fallback surface is the weather city slot
    (`CmfPayloads.weather` / `setWeather` in `CmfLink.kt`); note this so the fallback
    can be wired in.

---

### U3 — Alarm notification card and vibration

- **Status:** ⚠️ unverified (needs the watch).
- **Why unverified:** the notification and FIND_WATCH payloads are unit-tested, but the
  watch's notification overlay and vibration are firmware behaviour.
- **What it means:** when the alarm triggers, the watch must show `RADIATION ALARM` and
  buzz. That is the whole point of the alarm.
- **How to test:**
  1. Keep `run --script demo` running past the alarm (about 2 minutes in), or run the
     Android app and do the safe threshold test (tutorial Part 4 Step 4.6).
  2. Watch the watch at the moment the terminal prints
     `ALARM 1.24 uSv/h over 0.50`.
- **Pass looks like:** a notification card titled `RADIATION ALARM` appears (body like
  `1.24 uSv/h over 0.50`) and the watch vibrates once.
- **If it fails:**
  - Card appears but no vibration → `FIND_WATCH` payload/opcode may differ on your
    firmware; note it.
  - No card and no vibration → check the terminal printed the `ALARM` line (the bridge
    thought it sent it); if so, the notification opcode/payload may differ.

---

### U4 — Media button codes

- **Status:** ⚠️ unverified (needs the watch).
- **Why unverified:** codes are hardware/firmware dependent and were never observed on a
  real watch.
- **What it means:** the bridge needs to know which physical button means "toggle active
  mode" and which means "acknowledge alarm". Defaults assume code `1` = active, `2` =
  ack. If your watch sends different codes, those two actions will not respond until
  remapped.
- **How to test:**
  1. Run `python radiabridge.py dump` and pair as in U1.
  2. Press each media button on the watch (play/pause, next, previous, …) one at a time.
  3. Write down the printed `button N` line for each physical button.
- **Pass looks like:** every press prints a `button N` line and you can map physical
  buttons to codes.
- **If it fails / after learning the codes:**
  - No lines when pressing → button notifications may not be delivered on your
    firmware (or buttons only work while media is "playing"). Note it.
  - Remap for the Python tool: `python radiabridge.py run --active-button <N> --ack-button <M>`.
  - Remap for the Android app: change the `1 ->` and `2 ->` branches in
    `onButton` in `android/app/src/main/java/dev/venice/radiabridge/service/BridgeService.kt`
    and rebuild.

---

### U5 — The RadiaCode notification format on your phone

- **Status:** ⚠️ unverified (needs a phone with the RadiaCode app + a detector).
- **Why unverified:** the parser was tested against sample strings, not against the
  actual text your RadiaCode app version posts.
- **What it means:** RadiaBridge gets its data by reading the RadiaCode app's ongoing
  notification. If your app's notification text doesn't contain a dose rate in a format
  the parser recognises, the bridge shows `NO DATA`.
- **How to test:**
  1. Connect the phone over USB, enable USB debugging, accept the prompt; `adb devices`
     shows `device`.
  2. Open the RadiaCode app, connect the detector, pull down the notification shade to
     confirm the ongoing notification shows values.
  3. Run `python radiabridge.py scan`.
- **Pass looks like:** one or more printed lines containing the reading, e.g.
  `RadiaCode: 0.12 µSv/h, 14 CPM`.
- **If it fails:**
  - `no RadiaCode reading found` → run the raw dump:
    `adb shell dumpsys notification --noredact | findstr /i radiacode` (Windows) or
    `... | grep -i radiacode` (macOS/Linux). If nothing mentions `radiacode`, the
    notification is not being posted (or the package name differs — check
    `adb shell pm list packages | findstr -i radia`).
  - A line exists but `scan` does not print it → the format differs. Copy the real line
    and adjust `DOSE_RE`, `DOSE_UNITS`, `RATE_RE` at the top of `radiabridge.py` (and
    `DOSE`, `DOSE_FACTOR`, `RATE` in
    `android/.../data/ReadingParser.kt`). Re-run `python radiabridge.py test` and add
    the real line to `FIXTURES` as a regression test.

---

### U6 — Android app compiles

- **Status:** ⚠️ unverified (no JDK/Android SDK was available where the repo was built).
- **Why unverified:** the Kotlin sources were written and reviewed but never compiled.
- **What it means:** the Android app is the everyday way to use RadiaBridge (phone does
  everything). Until it compiles, only the Python path is usable.
- **How to test:**
  1. Install Android Studio (bundled JDK + SDK) or JDK 17 + Android SDK with platform 35
     and build-tools 35.
  2. `cd radiabridge/android && gradle wrapper && ./gradlew assembleDebug`
     (Windows: `.\gradlew.bat assembleDebug`), or open the folder in Android Studio and
     use *Build → Build APK(s)*.
- **Pass looks like:** `BUILD SUCCESSFUL` and
  `android/app/build/outputs/apk/debug/app-debug.apk` exists.
- **If it fails:** copy the first Gradle error. Likely causes: JDK version (needs 17),
  missing SDK platform 35 / `ANDROID_HOME`, or a Kotlin/Compose API mismatch. None of
  the app logic can be tested on a phone until this passes.

---

### U7 — Android app runtime on a phone

- **Status:** ⚠️ unverified (needs an Android phone + the watch).
- **Why unverified:** the app has never been run on a device.
- **What it means:** the app must receive the RadiaCode notification, show the live
  reading, run a foreground service, connect to the watch, and respond to buttons.
- **How to test (tutorial Part 4, Steps 4.3–4.5):**
  1. `adb install -r android/app/build/outputs/apk/debug/app-debug.apk`.
  2. Disconnect Nothing X; open RadiaBridge; grant Bluetooth + notification permissions.
  3. Tap **Grant notification access** → enable RadiaBridge in the system list.
  4. Open RadiaCode, connect the detector, return to RadiaBridge.
  5. Check the in-app card shows `µSv/h` and `CPM` (proves notification access works).
  6. Tap **Start bridge**; accept the pairing prompt on the watch.
  7. Check the phone notification goes `pairing` → `accept on watch` → `connected` and
     the watch music card mirrors the reading.
  8. Press active button → phone notification says `monitoring`; updates every 2 s.
  9. Tap **Reset dose** → watch `D` returns to `0.000 uSv`.
  10. Stop and restart the bridge → `D` keeps its previous value (persistence).
- **Pass looks like:** every step above behaves as written.
- **If it fails:**
  - Card says "no reading" → notification access not actually granted, or RadiaCode
    not running (recheck U5's raw dump).
  - Service crashes on start → capture `adb logcat -s AndroidRuntime` and report.
  - `watch not found` forever → Nothing X still connected; force-stop it, toggle
    Bluetooth, retry.
  - Reading shown in app but watch silent → watch link not connected; check the
    notification text for state.
  - App killed when phone sleeps → disable battery optimisation for RadiaBridge (U10).

---

### U8 — Alarm and acknowledge on real hardware

- **Status:** ⚠️ unverified (needs the phone + watch; the Python path also covers it via
  `run --script demo`).
- **Why unverified:** the alarm state machine is unit-tested, but the real notification
  card, vibration, and button acknowledgement on hardware are not.
- **What it means:** the alarm must fire on the wrist and be clearable from the wrist or
  the phone notification.
- **How to test (safe — no radiation source needed):**
  1. In `android/app/src/main/java/dev/venice/radiabridge/alarm/AlarmSettings.kt`, set
     `rateUsvH = 0.05` (below normal background).
  2. Rebuild, reinstall, restart the bridge.
  3. Wait a few seconds.
  4. Press the watch ack button (or tap **Acknowledge** on the phone notification).
  5. Restore `rateUsvH = 0.50`, rebuild, reinstall.
- **Pass looks like:** within a few seconds the watch shows `RADIATION ALARM` and
  vibrates; the music card shows `<rate> uSv/h` / `00:0N +0.00 uSv`; after ack it
  returns to the normal `CPM  D …` line.
- **If it fails:** no card/buzz → see U3; ack does nothing → button code mapping (U4) or
  the notification action PendingIntent (check `adb logcat`); stays in alarm after ack →
  report state.

---

### U9 — Dose calibration against the detector

- **Status:** ⚠️ unverified (needs detector + watch/phone).
- **Why unverified:** the integral is unit-tested for correctness, but real-world
  agreement depends on how often the RadiaCode notification updates and its rounding.
- **What it means:** `D` on the watch should be a believable cumulative dose, not just a
  number that moves.
- **How to test:**
  1. Note the detector's own accumulated dose and the watch's `D` at the same moment.
  2. Leave everything running for 1 hour of steady background.
  3. Compare the increase in both.
- **Pass looks like:** the two increases agree within a few percent.
- **If it fails:** a constant scale factor (e.g. ×1000 or ×0.001) means a unit bug —
  recheck `DOSE_UNITS` / `DOSE_FACTOR`; a large over-count suggests the notification is
  being read as fresh when it is stale (check U5's raw dump cadence).

---

### U10 — Battery and background survival

- **Status:** ⚠️ unverified (needs a phone + watch).
- **Why unverified:** never measured.
- **What it means:** the bridge is a foreground service holding a BLE link; phones may
  still throttle it when locked. If it is killed, the watch shows `NO DATA` and the
  integral pauses (no wrong data, just a gap).
- **How to test:**
  1. Start the bridge; note battery % and time.
  2. Lock the phone and leave it untouched for 1 hour with RadiaCode running.
  3. Check the watch still updates (or check the terminal/log).
- **Pass looks like:** readings continue; battery drain is acceptable to you.
- **If it fails:** disable battery optimisation / allow background activity for
  RadiaBridge (and RadiaCode), then retest.

---

## Part C — By design (not bugs, not unverified)

- **Watchface is static.** Custom dials on the Watch Pro 3 cannot show live data; the
  live readout is the music card. `watchface/dial.png` is cosmetic.
- **"Widget" is a media button.** The watch cannot launch anything on the phone, so
  active mode is toggled with a watch media button.
- **Nothing X must be disconnected.** The watch serves one phone session.
- **The official RadiaCode app must keep running.** The bridge never connects to the
  detector; if the app is killed, the watch shows `NO DATA`.
- **Alarm stays on after readings drop** with the default `latching = true` until
  acknowledged. Set `latching = false` for auto-clear.
- **Last music card persists after stopping** the bridge — that is how the music card
  surface works.
- **No direct detector BLE backend** in this version (it was an optional idea in early
  notes). The notification path is the supported one.

---

## Recommended bring-up order

1. `python radiabridge.py test` and `sim` (L1 — no hardware) — confirms the tool itself.
2. U5 (`scan`) — confirms data is available from your phone.
3. U1 → U2 → U3 → U4 (`run --script demo`, `dump`) — confirms the watch side from a
   computer.
4. U6 (build) → U7 (install and run) → U8 (alarm) → U9 (dose) → U10 (battery) — confirms
   the everyday phone setup.

---

## Bring-up report template

If something fails, copy this into a GitHub issue and fill it in:

```
Tool: RadiaBridge
Item: U__ (which test above)
Result: pass / fail
Computer OS + Python version:
Phone model + Android version:
Watch model + firmware version (Settings -> About on the watch):
Nothing X version (and whether it was force-stopped):
RadiaCode app version + detector model:
Command run:
Exact output / error:
What the watch showed (if anything):
```
