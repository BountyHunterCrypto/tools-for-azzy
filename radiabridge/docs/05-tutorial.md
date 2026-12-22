# RadiaBridge — step-by-step tutorial

This walkthrough takes you from "I just cloned the repo" to "radiation readings on my
wrist, with a working alarm" — and shows you how to **test every step** along the way.
No step assumes prior Android or Bluetooth experience.

You can stop after Part 1 and still have seen the whole system work: Parts 1–2 need no
watch, and Part 1 needs no phone either.

| Part | What you do | Needs | Time |
| --- | --- | --- | --- |
| [Part 1](#part-1--try-it-with-zero-hardware) | Run the tests and the simulator | Python 3.10+ | 5 min |
| [Part 2](#part-2--see-real-readings-from-your-phone-no-watch) | Read live RadiaCode data from your phone | + Android phone + USB cable | 10 min |
| [Part 3](#part-3--drive-a-real-watch-from-your-computer) | Push readings to the watch from a computer | + CMF Watch Pro 3 + Bluetooth | 20 min |
| [Part 4](#part-4--build-and-install-the-android-app) | Build and install the everyday Android app | + JDK 17 + Android SDK | 30–60 min |
| [Part 5](#part-5--understand-what-you-are-running) | How it works, code map, what to tweak | — | read |
| [Part 6](#part-6--testing-checklist) | Checklist to prove everything works | — | — |
| [Part 7](#part-7--troubleshooting) | Fixes for common problems | — | — |

---

## Before you start: what RadiaBridge actually does

```
RadiaCode detector ──Bluetooth──▶ Official RadiaCode app  (keeps owning the detector)
                                        │
                                        │  ongoing notification text, e.g. "0.12 µSv/h, 14 CPM"
                                        ▼
                                 RadiaBridge (phone or computer)
                                 1. reads the notification
                                 2. adds up dose over time (trapezoid, not rate × time)
                                 3. checks alarm thresholds
                                        │
                                        │  finished text + a buzz
                                        ▼
                                 CMF Watch Pro 3
                                 music card  = the readout (silent, updates in place)
                                 notification = the alarm (vibrates)
```

Three facts about the watch explain every design choice:

1. **It is not Wear OS.** There is no app store, no SDK, and no way to install a normal
   app on it. Custom watchfaces are static pictures and cannot show live data.
2. **What it can show from a phone:** a *music card* (two lines of text, silent, updates
   in place), a *notification card* (vibrates), a weather tile, and a contacts list.
3. **What it can send back:** presses of its media buttons.

So the "watchface" is the always-on music card, the "widget" is active mode (started by
a media button), and the alarm is a notification card plus vibration. Everything hard
is computed on the phone/computer; the watch only displays.

---

## Part 1 — Try it with zero hardware

### Step 1.1 — Install Python

You need Python **3.10 or newer**. Check what you have:

```bash
python --version        # Windows
python3 --version       # macOS / Linux
```

If that prints `Python 3.10.x` or higher, skip to Step 1.2. Otherwise install it from
<https://www.python.org/downloads/> — on Windows tick **"Add python.exe to PATH"** in
the installer.

> On Windows, if `python` opens the Microsoft Store instead of running, use the `py`
> launcher instead: `py --version`, `py radiabridge.py test`, and so on.

### Step 1.2 — Get the code

```bash
git clone https://github.com/BountyHunterCrypto/tools-for-azzy.git
cd tools-for-azzy/radiabridge
```

No git? On the GitHub page click **Code → Download ZIP**, unzip it, and open a terminal
in the `tools-for-azzy/radiabridge` folder.

Everything in this part runs from the `radiabridge` folder. Nothing here needs a
phone, a watch, or any extra Python packages.

### Step 1.3 — Run the test suite

```bash
python radiabridge.py test
```

**Expected result (last lines):**

```
Ran 48 tests in 0.5s

OK

48 tests, 0 failures, 0 errors
```

What those 48 tests prove, without any hardware:

| Test group | What it checks |
| --- | --- |
| `TestAes` | AES-128-CBC matches the official FIPS-197 and NIST test vectors — the encryption is correct. |
| `TestFrame` | CMF frame encode/decode round-trips, chunking works at tiny MTU, tampered frames are rejected by CRC, padding is right. |
| `TestPayloads` | Byte layouts of the music card, notification card, weather tile and contacts list match what the watch expects. |
| `TestParser` | Parses real RadiaCode notification text: `µSv/h`, `uSv/h`, `mSv/h`, `µR/h`, decimal commas, `CPS → CPM`, and rejects garbage. |
| `TestIntegrator` | Dose is integrated by trapezoid, gaps are clamped at 90 s, a `NO DATA` gap adds no phantom dose. |
| `TestAlarm` | Dwell (a single spike does not alarm), hysteresis, latching, auto-clear, acknowledge, dose trip, dwell reset across `NO DATA`. |
| `TestPipeline` | The full loop against a simulated watch: readings reach the watch, duplicates are not resent, alarm sends card + buzz, acknowledge works, event dose is reported, button codes can be remapped. |
| `TestSimWatch` | The simulated watch performs the real handshake and rejects a bad signature. |

If you see failures, you are probably not in the `radiabridge` folder, or your Python is
older than 3.10.

### Step 1.4 — Run the simulator

```bash
python radiabridge.py sim
```

This replays a scripted radiation event through the **exact same code** the real bridge
uses, with a simulated watch and a virtual clock (so it finishes instantly). It prints
every frame the watch would receive.

**Expected result (beginning and end):**

```
running, ctrl-c to stop
[   1000.0] music: 0.12 uSv/h | 14 CPM  D 0.000 uSv
[   1060.0] music: 0.12 uSv/h | 14 CPM  D 0.002 uSv
[   1120.0] music: 0.12 uSv/h | 14 CPM  D 0.004 uSv
[   1180.0] music: 0.31 uSv/h | 35 CPM  D 0.008 uSv
[   1211.0] music: 0.85 uSv/h | 96 CPM  D 0.013 uSv
[   1242.0] ALARM 1.24 uSv/h over 0.50
[   1242.0] music: 1.24 uSv/h | 00:00 +0.00 uSv
[   1244.0] music: 1.24 uSv/h | 00:02 +0.00 uSv
...
[   1276.0] music: 0.14 uSv/h | 00:34 +0.01 uSv
[   1307.0] music: 0.13 uSv/h | 01:05 +0.01 uSv

26 watch events, 33 frames
   ('music', '0.12 uSv/h', '14 CPM  D 0.000 uSv')
   ...
   ('notify', 'RADIATION ALARM', '1.24 uSv/h over 0.50')
   ('buzz',)
   ...
```

**How to read it:**

- `[ 1000.0]` is the virtual clock in seconds. `[ 1060.0]` is 60 s later — wait, the
  demo script asks for 30 s gaps, and the bridge sleeps one interval (30 s) *after* each
  reading, so consecutive background readings are 60 s apart.
- `music: 0.12 uSv/h | 14 CPM  D 0.002 uSv` is what the watch's two lines show:
  dose rate on line 1, CPM and accumulated dose on line 2.
- At `[ 1211.0]` the reading is 0.85 µSv/h — above the 0.50 threshold, but only for one
  sample, so **no alarm yet** (dwell is 3 s).
- At `[ 1242.0]` the reading is still 1.24 µSv/h, so the alarm fires: the watch gets a
  notification card (`RADIATION ALARM`) and a vibration (`buzz`). The music card
  switches to `1.24 uSv/h | 00:00 +0.00 uSv`: elapsed time above threshold and dose
  accumulated during the event, refreshed every 1 s.
- At `[ 1268.0]` the reading falls to 0.28 µSv/h (below threshold), but the default
  alarm is **latching**, so it stays until acknowledged. In the simulator nobody presses
  the button, so it stays in alarm state until the script ends.
- The final lines list every event the simulated watch received: `music`, `notify`,
  `buzz`.

**What you just proved:** parsing, dose integration, alarm state machine, payload
encoding, encryption, chunking, and dedupe all work end-to-end.

### Step 1.5 (optional) — Look at the watchface image

```bash
python watchface/make_dial.py
```

It rewrites `watchface/dial.png` (466×466): a dark dial with a green tick ring, a faint
trefoil watermark and a hazard-stripe accent. It is decorative only — the live numbers
appear on the music card, not on a watchface.

**Part 1 is done.** You can already run and test the whole logic.

---

## Part 2 — See real readings from your phone (no watch)

Goal: confirm that the RadiaCode app on your phone publishes the dose rate in a
notification, and that RadiaBridge can read it.

### Step 2.1 — Prepare your phone and `adb`

1. On the phone: **Settings → About phone → tap "Build number" 7 times** to enable
   Developer options.
2. **Settings → System → Developer options → enable "USB debugging"**.
3. Plug the phone into the computer with a data USB cable. On the phone, accept the
   **"Allow USB debugging?"** prompt (tick "Always allow").
4. Install `adb` (Android Platform Tools):
   - Windows: `winget install Google.PlatformTools`, or download the ZIP from
     <https://developer.android.com/tools/releases/platform-tools> and add its folder to PATH.
   - macOS: `brew install android-platform-tools`
   - Linux: `sudo apt install adb` (or your distro's equivalent)

Verify the computer sees the phone:

```bash
adb devices
```

Expected:

```
List of devices attached
XXXXXXXXXXXX    device
```

If the list is empty or says `unauthorized`, re-plug the cable and accept the prompt on
the phone. If it says `offline`, run `adb kill-server` then `adb devices` again.

### Step 2.2 — Start the RadiaCode app

1. Open the official **RadiaCode** app on the phone and connect your detector over
   Bluetooth.
2. Leave the app running and the detector connected. Pull down the notification shade
   once: you should see the RadiaCode ongoing notification showing a dose rate and a
   count rate.

### Step 2.3 — Read the notification from the computer

From the `radiabridge` folder:

```bash
python radiabridge.py scan
```

**Expected result:** one or more lines containing the notification text, for example:

```
RadiaCode: 0.12 µSv/h, 14 CPM
```

If you instead see `no RadiaCode reading found (is adb connected and the app running?)`:

1. Run `adb devices` again and fix the connection first.
2. Check the raw notification dump yourself:
   - Windows: `adb shell dumpsys notification --noredact | findstr /i radiacode`
   - macOS/Linux: `adb shell dumpsys notification --noredact | grep -i radiacode`
3. If the dump shows the values in a different format than the parser expects (for
   example a different unit spelling), copy one real line and adjust `DOSE_RE` and
   `DOSE_UNITS` near the top of `radiabridge.py` (and `ReadingParser.kt` for the Android
   app). The parser is deliberately tolerant: it looks for a number followed by
   `nSv|uSv|µSv|mSv|Sv|nR|uR|µR|mR|R` and `/h`, and an optional `CPM|CPS` number
   anywhere in the text.

**What you just proved:** live data is accessible without touching the detector's
Bluetooth link.

---

## Part 3 — Drive a real watch from your computer

This is the fastest way to see the watch side working, and it doubles as the bring-up
path if you later want to debug the Android app. It needs a computer with Bluetooth LE
and the `bleak` Python package.

### Step 3.1 — Free the watch's Bluetooth link

The watch serves **one phone session at a time**.

1. On your phone: open **Nothing X**, disconnect the watch, and turn off auto-connect
   (or force-stop Nothing X for now).
2. If another phone/tablet is connected to the watch, disconnect it too.
3. Keep the watch awake and near the computer (within a metre or two).

### Step 3.2 — Install `bleak`

```bash
python -m pip install bleak
```

(Windows: `py -m pip install bleak` if `python` is not on PATH.)

### Step 3.3 — Run the scripted demo on the real watch

```bash
python radiabridge.py run --script demo
```

What happens, in order:

1. The computer scans for a device whose name starts with `CMF Watch`.
2. It connects and asks the watch for its pairing secret over the watch's AT shell, then
   performs the challenge/response handshake.
3. **On the watch, accept the pairing prompt** (the terminal prints
   `[state] accept on watch`). This is only needed the first time — the Python
   `run`/`dump` path pairs fresh each run, so accept it each time.
4. The terminal prints `running, ctrl-c to stop`, and the watch's **music card** starts
   showing `0.12 uSv/h` / `14 CPM  D 0.000 uSv` and updates about every 30 s.
5. About two minutes in, the scripted reading crosses the threshold for 3 s: the watch
   shows a **notification card** `RADIATION ALARM`, **vibrates**, and the music card
   switches to `1.24 uSv/h` / `00:00 +0.00 uSv`, updating every second.
6. The alarm is latching. Press the watch's **acknowledge button** (default: media
   button code `2`) and the card returns to normal. (If the watch has no physical media
   buttons exposed on your model, just let the demo finish; the simulator in Part 1
   already covered acknowledge.)
7. Press `Ctrl+C` in the terminal to stop. The watch keeps showing the last music card
   until something else replaces it.

**If the watch never appears:** see [Part 7](#part-7--troubleshooting). Nothing X still
running is the most common cause.

### Step 3.4 — Learn your watch's button codes

Button codes are guesses until you confirm them on your hardware.

```bash
python radiabridge.py dump
```

Pair as above, then press each media button on the watch (play/pause, next, previous).
Each press prints a line like:

```
button 1
button 2
```

Note which physical button produces which code. If your **active-mode** button is not
code `1` or your **acknowledge** button is not code `2`, pass your codes explicitly:

```bash
python radiabridge.py run --active-button 3 --ack-button 1
```

### Step 3.5 — Run with live RadiaCode data

With the phone still connected over USB, the RadiaCode app open, and Nothing X still
disconnected:

```bash
python radiabridge.py run
```

The watch now mirrors your detector's live readings (idle: every 30 s; press the
active-mode button for every 2 s). Watch the terminal — it stays quiet unless something
changes. `Ctrl+C` stops it.

**What you just proved:** the watch accepts and displays the frames, the alarm card and
vibration fire, and buttons come back to the bridge. This is the full loop, just with
the computer standing in for the phone.

---

## Part 4 — Build and install the Android app

This is the everyday setup: the phone does everything, no computer needed.

### Step 4.1 — Install the build tools

The easiest route is **Android Studio** (it bundles a JDK and the Android SDK):

1. Download and install Android Studio from <https://developer.android.com/studio>.
2. First launch: let the setup wizard install the default SDK (Android 15 / API 35
   platform and build tools).
3. That is enough — you do **not** need to create a project.

Prefer the command line? Install **JDK 17** and the **Android command-line tools**, then
set `ANDROID_HOME` to your SDK folder and install `platforms;android-35` and
`build-tools;35.0.0` with `sdkmanager`. Verify with:

```bash
java -version        # must be 17 or newer
```

### Step 4.2 — Build the debug APK

**Option A — terminal** (from `tools-for-azzy/radiabridge`):

```bash
cd android
gradle wrapper                 # one-time: creates the Gradle wrapper (gradlew / gradlew.bat)
./gradlew assembleDebug        # Windows: .\gradlew.bat assembleDebug
```

**Option B — Android Studio:** *File → Open…* and pick the `radiabridge/android`
folder. Wait for Gradle sync to finish (it downloads dependencies the first time), then
*Build → Build App Bundle(s) / APK(s) → Build APK(s)*.

Either way the APK is written to:

```
android/app/build/outputs/apk/debug/app-debug.apk
```

> `android/` is generated from `radiabridge.py` (`python radiabridge.py scaffold DIR`
> rewrites the same tree). If you edit Kotlin files under `android/` directly and later
> run `scaffold`, your edits would be overwritten — so either edit the scaffold strings
> inside `radiabridge.py` and re-scaffold, or stop using `scaffold` after you start
> customising `android/` directly. CI checks that the two match.

### Step 4.3 — Install the APK on the phone

With the phone connected over USB (`adb devices` shows `device`):

```bash
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

No USB? Copy the APK to the phone (email/Drive/USB storage), tap it in the Files app,
and allow "Install unknown apps" for the file manager when prompted.

### Step 4.4 — Set up the phone app, step by step

1. **Disconnect Nothing X** from the watch (and turn off its auto-connect). The watch
   serves one phone session.
2. Open **RadiaBridge** from the app drawer.
3. **Grant the permission prompts** (Nearby devices / Bluetooth, Notifications).
4. Tap **Grant notification access**. In the system list, find **RadiaBridge** and turn
   it on. (This is how the app reads the RadiaCode notification. It does not read any
   other app's notifications — the listener filters to `com.almacode.radiacode`.)
5. Open the **RadiaCode** app and connect your detector. Leave it running.
6. Switch back to **RadiaBridge**. The card should already show a live `µSv/h` and
   `CPM` reading — that confirms notification access works.
7. Tap **Start bridge**. The ongoing RadiaBridge notification appears (`idle` →
   `watch not found` → `pairing` → `accept on watch` → `connected`).
8. **Accept the pairing prompt on the watch** the first time. Later starts reuse the
   stored key.
9. Within a few seconds the watch's **music card** shows your reading, e.g.
   `0.12 uSv/h` / `14 CPM  D 0.000 uSv`.

### Step 4.5 — Test the watch controls

| Action | Expected |
| --- | --- |
| Press the media button mapped to **active** (default code `1`) | Phone notification switches `idle` → `monitoring`; watch updates every 2 s. Press again to go back to 30 s. |
| Press the media button mapped to **ack** (default code `2`) while no alarm is active | Nothing happens (harmless). |

If your button codes differ, run `python radiabridge.py dump` (Part 3, Step 3.4) to learn
them, then change the `1 ->` and `2 ->` branches in
`android/app/src/main/java/dev/venice/radiabridge/service/BridgeService.kt`
(`onButton`) and rebuild. In `radiabridge.py`, use `--active-button` / `--ack-button`.

### Step 4.6 — Test the alarm **safely**

You do not need a radiation source. Lower the threshold below your normal background so
the current reading trips it.

1. Open `android/app/src/main/java/dev/venice/radiabridge/alarm/AlarmSettings.kt`.
2. Change `rateUsvH = 0.50` to something below your background (background is usually
   0.08–0.20 µSv/h, so `0.05` works).
3. Rebuild and reinstall (Step 4.2 + 4.3). Stop and restart the bridge on the phone.
4. **Expected within a few seconds:**
   - the watch shows a notification card **`RADIATION ALARM`** and **vibrates**;
   - the music card switches to `<rate> uSv/h` / `00:0N +0.00 uSv`, ticking every second;
   - the phone's ongoing notification says `ALARM`.
5. Acknowledge it by pressing the watch's ack button (default code `2`) **or** tapping
   **Acknowledge** on the phone notification. The music card returns to the normal
   `CPM  D ...` line.
6. **Set `rateUsvH` back to `0.50`** and rebuild/reinstall.

You can also test **auto-clear**: set `latching = false` in the same file. After you
acknowledge... rather, after the reading stays below 85 % of the threshold for
`clearMs` (20 s), the watch gets a `Radiation normal` card with the event dose. Then set
`latching = true` again.

You can test **dose trip**: set `doseUsv = 0.001` to trip on accumulated dose instead of
rate, then restore `20.0`.

### Step 4.7 — Verify cumulative dose

Let the bridge run for an hour of steady background and compare the watch's `D` value
with the detector's own accumulated dose. They should agree within a few percent. A
constant offset means a unit-scaling problem or a stale/duplicated source reading — see
`docs/04-dose-and-alarm-tuning.md`.

**Part 4 is done.** The phone now handles everything; the computer is no longer needed.

---

## Part 5 — Understand what you are running

### What happens on each tick (both Python and Android)

1. Read the latest RadiaCode notification → parse `(dose rate µSv/h, CPM)`.
2. If no fresh reading for 90 s → treat as `NO DATA`: show `NO DATA` on the watch,
   **pause** the dose integral, and reset the alarm dwell/clear timers (so a reading
   before an outage cannot combine with one after it).
3. Otherwise add the reading to the **trapezoidal dose integral**
   `(rate_prev + rate_now) / 2 × dt`, `dt` clamped to 90 s, `dt = 0` if unchanged.
4. Run the alarm state machine (rate or dose threshold → dwell → trigger → latch or
   clear after hysteresis + clear time).
5. On trigger: send the notification card + FIND_WATCH buzz; reset event dose.
6. Build the two music-card lines:
   - normal: `<rate> uSv/h` / `<cpm> CPM  D <session dose> uSv`
   - alarm: `<rate> uSv/h` / `<mm:ss> +<event dose> uSv`
7. Send only if the strings changed since last time (dedupe).
8. Sleep: 1 s in alarm, 2 s in active mode, 30 s otherwise.

### Code map — `radiabridge.py`

| Section | What lives there |
| --- | --- |
| AES-128-CBC | Pure-Python AES (S-box, key schedule, CBC, PKCS#7 padding). |
| Framing | `Op` opcodes, `encode`/`decode` (F5 header, CRC32, chunking, capacity). |
| Payloads | `p_music`, `p_notification`, `p_weather`, `p_contacts`, `p_time` and their parsers. |
| Reading | `parse()` (units, comma decimals, CPS→CPM), `Integrator`, `Cfg`, `Alarm`. |
| Transport | `SimWatch` (in-process simulated watch), `BleTransport` (real watch via `bleak`). |
| Sources | `ScriptSource` (demo), `AdbSource` (`adb dumpsys notification`). |
| Bridge | `Bridge` — tick loop, dedupe, button handling, alarm orchestration. |
| Tests | Everything from `TestAes` to `TestSimWatch` (`python radiabridge.py test`). |
| Scaffold | `ANDROID` dict — the Kotlin app written by `python radiabridge.py scaffold DIR`. |
| CLI | `main()`, `cmd_run()`, `cmd_test()`, `cmd_scaffold()`. |

### Code map — `android/`

| File | Role |
| --- | --- |
| `data/RadiaNotificationListener.kt` | Listens for notifications from `com.almacode.radiacode` only. |
| `data/ReadingParser.kt`, `RadiaReading.kt`, `ReadingBus.kt` | Parse text → `RadiaReading`, share the latest sample. |
| `dose/DoseIntegrator.kt` | Trapezoidal integral, `pause()`, `restore()`, `resetSession()`. |
| `alarm/AlarmEngine.kt`, `AlarmSettings.kt` | Alarm state machine and all tunables. |
| `cmf/CmfOps.kt`, `CmfFrame.kt`, `CmfCrypto.kt`, `CmfPayloads.kt` | Protocol constants, framing/encryption, payload builders. |
| `cmf/CmfLink.kt` | BLE scan, connect, pair, authenticate, serialised GATT writes, buttons. |
| `service/BridgeService.kt` | Foreground service: loop, dedupe, alarm, persistence, notification. |
| `service/BootReceiver.kt` | Restarts the service after reboot. |
| `ui/MainActivity.kt` | Reading display, notification-access button, start/stop/reset. |

### Things you might want to change

| What | Where (Python) | Where (Android) |
| --- | --- | --- |
| Rate threshold (µSv/h) | `Cfg.rate` | `AlarmSettings.rateUsvH` |
| Dose threshold (µSv) | `Cfg.dose` | `AlarmSettings.doseUsv` |
| Dwell / clear / hysteresis / latching | `Cfg.dwell_s`, `clear_s`, `hysteresis`, `latching` | `AlarmSettings` same names (`dwellMs`, `clearMs`) |
| Update cadence | `Cfg.idle_s`, `active_s`, `alarm_s` | `AlarmSettings.idleMs`, `activeMs`, `alarmMs` |
| Staleness limit | `STALE_S` | `90_000` in `BridgeService.sampleLoop` |
| Button codes | `Cfg.active_button`, `ack_button` (or CLI flags) | `onButton` in `BridgeService.kt` |
| Notification format | `DOSE_RE`, `DOSE_UNITS`, `RATE_RE` | `ReadingParser.DOSE`, `DOSE_FACTOR`, `RATE` |

---

## Part 6 — Testing checklist

Use this as your acceptance test:

| # | Test | How | Pass looks like |
| --- | --- | --- | --- |
| 1 | Crypto + protocol + logic | `python radiabridge.py test` | `48 tests, 0 failures, 0 errors` |
| 2 | Full simulated pipeline | `python radiabridge.py sim` | ends with `26 watch events, 33 frames`, alarm + buzz present |
| 3 | Notification access | `python radiabridge.py scan` with phone attached | prints a line containing `µSv/h` and `CPM` |
| 4 | Real watch BLE | `python radiabridge.py run --script demo` | music card appears; after ~2 min alarm card + vibration |
| 5 | Button codes | `python radiabridge.py dump` then press watch buttons | each press prints `button N` |
| 6 | Android build | `./gradlew assembleDebug` in `android/` | `BUILD SUCCESSFUL`, APK exists |
| 7 | Android live reading | app open with RadiaCode running | in-app card shows `µSv/h` and `CPM` |
| 8 | Android watch link | Start bridge, accept on watch | watch music card mirrors the phone reading |
| 9 | Active mode | press active button on watch | phone notification says `monitoring`; updates every 2 s |
| 10 | Alarm + acknowledge | lower `rateUsvH`, rebuild, start bridge, press ack | alarm card + vibration; ack returns to normal |
| 11 | Dose sanity | 1 h background vs detector's dose | agree within a few percent |

If any row fails, jump to the matching item in
[`06-verification.md`](06-verification.md) (U1–U10): each has the likely causes, the next
step to try, and what to record for a report.

---

## Part 7 — Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| `python` not recognised | Python not on PATH | Reinstall with "Add to PATH", or use `py` on Windows. |
| `python radiabridge.py test` fails on import | Wrong folder | `cd tools-for-azzy/radiabridge` first. |
| `scan` prints "no RadiaCode reading found" | Phone not connected / app not running / format changed | Check `adb devices`, unlock phone, open RadiaCode app, run the raw `dumpsys` command in Part 2 Step 2.3. |
| `run` prints `watch not found` | Watch not advertising / Nothing X still connected / Bluetooth off | Disconnect Nothing X (disable auto-connect), move closer, check computer Bluetooth, try again. |
| Pairing times out or says `bad watch signature` | Prompt not accepted on watch / stale session | Keep watch awake, retry, accept prompt within the timeout; toggle Bluetooth on the watch. |
| Music card does not appear on watch | Payload rejected or watch not showing media card | Make sure the watch is not on another screen; check the watch's music/media widget. Fallback surface: weather city slot (`CmfPayloads.weather`). |
| Watch shows stale text after stopping | Last music card persists by design | Start the bridge again, or play something from Nothing X. |
| `gradle` not recognised | Gradle not installed and no wrapper yet | Use Android Studio, or install Gradle once (`gradle wrapper` generates `gradlew`). |
| Gradle build fails: `SDK location not found` | `ANDROID_HOME` not set / SDK missing | Open the folder in Android Studio once (it writes `local.properties`), or set `ANDROID_HOME`. |
| Gradle build fails: JDK version | Wrong Java | Install JDK 17 and set `JAVA_HOME`, or use Android Studio's bundled JDK. |
| App shows "no reading" | Notification access not granted / RadiaCode not running | Re-grant notification access, open RadiaCode app, wait for a new notification. |
| Phone says `watch not found` forever | Nothing X still owns the link | Force-stop Nothing X, toggle phone Bluetooth, restart bridge. |
| Alarm fires constantly at background | Threshold too low | Raise `rateUsvH` to ~3× your background. |
| Watch shows `NO DATA` | RadiaCode app killed or detector disconnected | Reopen RadiaCode app; the bridge resumes automatically. |
| Dose total looks too high | Was compared over a different window, or source notification repeats stale values | Compare over the same steady interval; run the calibration check in Part 4 Step 4.7. |

### FAQ

**Is this a medical or safety device?** No. It is a hobby/community project. Never rely
on it as your only means of radiation monitoring.

**Does it interfere with the RadiaCode app or the detector?** No. The bridge never opens
a Bluetooth connection to the detector; it only reads the notification text the official
app already posts.

**Why can't the watch show a live watchface?** The Watch Pro 3 is not Wear OS; custom
watchfaces are static images. The music card is the only always-visible, silently
updatable text surface.

**Why does the alarm stay on after the reading drops?** Latching is on by default
(`latching = true`). Press the ack button or the phone's Acknowledge action, or set
`latching = false` for auto-clear.

**Why is my watch showing the weather city slot instead?** It is not by default; that
is only a fallback if the music card rejects payloads on your firmware.

**Can I run two things on the watch at once (RadiaBridge + Nothing X)?** No — the watch
serves one phone session. Nothing X must be disconnected while the bridge is connected.

**What is still unverified?** Real Watch Pro 3 BLE behaviour, the exact RadiaCode
notification text on your phone, the button codes, and the Android app's first compile
(no Android SDK was available in the environment where the repo was assembled). The
checklist in Part 6 is designed to surface each of those quickly. For the full
claim-by-claim ledger — what is verified, at what level, what each gap means, and a
numbered test plan for every unverified item — see
[`06-verification.md`](06-verification.md). If a hardware test fails, the
[bring-up report template](06-verification.md#bring-up-report-template) lists what to
include in a GitHub issue.
