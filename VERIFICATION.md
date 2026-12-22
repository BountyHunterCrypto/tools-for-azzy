# Verification: what is proven, what is not, and how to test it

This repo contains two tools for the **CMF Watch Pro 3**:

- **[RadiaBridge](radiabridge/)** — RadiaCode radiation readings on the watch, with dose
  tracking and alarms.
- **[AtakBridge](atakbridge/)** — ATAK Cursor on Target (CoT) tactical picture on the
  watch, with a phone-side map, contact roster, and alerts.

Both talk to the watch over a **community reverse-engineered Bluetooth protocol**, and
both ship an **Android companion app**. When this repo was assembled, there was **no
physical watch, no Android phone, and no JDK/Android SDK** available. So some things are
proven and some are not — and it matters a lot which is which.

This page explains what "verified" means here, gives the overall status matrix, and
points to the exact test for every unverified item.

- Detailed claim-by-claim verification and bring-up test plans:
  [RadiaBridge verification](radiabridge/docs/06-verification.md) ·
  [AtakBridge verification](atakbridge/docs/06-verification.md)
- Step-by-step setup and usage tutorials:
  [RadiaBridge tutorial](radiabridge/docs/05-tutorial.md) ·
  [AtakBridge tutorial](atakbridge/docs/05-tutorial.md)
- Word list: [Glossary](docs/GLOSSARY.md)

---

## Three levels of "verified"

| Level | What it means | How it is checked | What it proves | What it does **not** prove |
| --- | --- | --- | --- | --- |
| **1 — Automated (simulated watch)** | A test ran in `python <tool>.py test` (locally and in GitHub Actions CI on Python 3.10, 3.12, 3.13). | `unittest` suites: crypto vectors, framing, payload layouts, parsers, dose/alarm/alert logic, map rendering, full pipeline against an in-process simulated watch. | The logic, byte layouts, encryption, state machines, formatting, map output, and orchestration are internally consistent and behave as designed. | That a physical watch accepts the frames; that your phone's RadiaCode/ATAK apps behave as assumed; that the Android code compiles or runs. |
| **2 — Exercised manually (computer)** | A command was actually run on a real computer while assembling the repo. | `sim`, `render`, `scaffold`, `scan` without a phone, and the UDP listener receiving fixture CoT over **unicast and multicast**. | The CLI, file output, and networking paths work on a real OS. | Anything that needs the watch, the phone, or ATAK. |
| **3 — Hardware / device** | You run the bring-up test on your watch / phone / ATAK. | The numbered test plans in each project's `docs/06-verification.md`. | Real-world behaviour on your exact devices and firmware. | — |

> **"Verified" always means "at the level listed".** A green test suite is Level 1. It
> is never a claim about Level 3.

### Why the simulator is not independent proof of the watch

The simulated watch (`SimWatch`) and the real BLE transport (`BleTransport`) share the
same framing, encryption, and handshake code. A simulator pass proves the code agrees
with itself and with the community protocol specification it was written from. It does
**not** prove that CMF's firmware implements that specification the same way. That is
exactly what the hardware bring-up tests are for.

---

## Status matrix

Legend: ✅ verified · ⚠️ not verified yet (test plan provided) · ℹ️ by design (a platform
limit, not a bug)

### RadiaBridge

| Area | Status | Level | How it is / will be tested | If it fails |
| --- | --- | --- | --- | --- |
| AES-128-CBC, CMF framing, CRC, chunking, payload layouts | ✅ | 1 | `TestAes`, `TestFrame`, `TestPayloads` in `python radiabridge.py test` | Fix code; tests pinpoint the byte layout. |
| RadiaCode notification parsing (units, comma decimals, CPS→CPM) | ✅ | 1 | `TestParser` (fixture strings) | Adjust regex/units — see below. |
| Trapezoidal dose integral, gap clamp, NO DATA pause | ✅ | 1 | `TestIntegrator`, pipeline tests | Fix logic; tests encode the expected numbers. |
| Alarm dwell / hysteresis / latching / ack / dose trip | ✅ | 1 | `TestAlarm`, pipeline tests | Fix state machine. |
| Full loop against simulated watch (cards, alarm card, buzz, dedupe, buttons, remap) | ✅ | 1 | `TestPipeline`, `TestSimWatch`, `python radiabridge.py sim` | Fix orchestration. |
| `scan` without adb fails gracefully; watchface PNG renders; scaffold matches `android/` | ✅ | 2 | Run the commands; CI checks scaffold drift | Fix CLI/scaffold. |
| **Real CMF Watch Pro 3 accepts pairing, auth, and frames** | ⚠️ | 3 | [RadiaBridge U1](radiabridge/docs/06-verification.md#u1--real-cmf-watch-pro-3-pairing-and-authentication) | Most likely protocol/firmware difference; see plan. |
| **Music card shows the two text lines, silently, updating in place** | ⚠️ | 3 | [U2](radiabridge/docs/06-verification.md#u2--music-card-rendering-on-the-watch) | Fallback: weather city slot. |
| **Notification card + FIND_WATCH vibration fire on alarm** | ⚠️ | 3 | [U3](radiabridge/docs/06-verification.md#u3--alarm-notification-card-and-vibration) | Check FIND_WATCH opcode/payload on your firmware. |
| **Media button codes on your watch** | ⚠️ | 3 | [U4](radiabridge/docs/06-verification.md#u4--media-button-codes) — `python radiabridge.py dump` | Remap codes (`--active-button` / `--ack-button`, or `onButton` in Kotlin). |
| **The exact notification text your RadiaCode app posts** | ⚠️ | 3 | [U5](radiabridge/docs/06-verification.md#u5--the-radiacode-notification-format-on-your-phone) — `python radiabridge.py scan` | Edit `DOSE_RE` / `DOSE_UNITS` / `RATE_RE` and `ReadingParser.kt`. |
| **Android app compiles** (`./gradlew assembleDebug`) | ⚠️ | 3 | [U6](radiabridge/docs/06-verification.md#u6--android-app-compiles) | Needs JDK 17 + Android SDK 35; send us the Gradle error. |
| **Android app runs on a phone** (permissions, notification access, foreground service, watch link, active mode, alarm, ack, reset, persistence) | ⚠️ | 3 | [U7](radiabridge/docs/06-verification.md#u7--android-app-runtime-on-a-phone) | See plan; most are permission/setup issues. |
| **Alarm fires and acknowledges on real hardware** | ⚠️ | 3 | [U8](radiabridge/docs/06-verification.md#u8--alarm-and-acknowledge-on-real-hardware) — safe threshold test | See plan. |
| **Dose total agrees with the detector over an hour** | ⚠️ | 3 | [U9](radiabridge/docs/06-verification.md#u9--dose-calibration-against-the-detector) | Check units / duplicate readings. |
| **Battery impact and background survival** | ⚠️ | 3 | [U10](radiabridge/docs/06-verification.md#u10--battery-and-background-survival) | Disable battery optimisation for the app. |

### AtakBridge

| Area | Status | Level | How it is / will be tested | If it fails |
| --- | --- | --- | --- | --- |
| CoT XML parsing, classification, TTL from `stale − time` | ✅ | 1 | `TestCot` in `python atakbridge.py test` | Fix parser/classifier. |
| Geo math (distance, bearing, compass, relative, formatting, projection) | ✅ | 1 | `TestGeo` | Fix math. |
| Tactical picture (self, sorting, expiry, lost contacts) | ✅ | 1 | `TestPicture` | Fix picture logic. |
| Watch cards (overview/nav) and contacts roster text | ✅ | 1 | `TestCards` | Fix formatting. |
| 466×466 map PNG (size, determinism, colours, empty map) | ✅ | 1 | `TestMap`, `python atakbridge.py render fixtures/demo_cot.xml` | Fix renderer. |
| AES/framing/payloads/simulated handshake | ✅ | 1 | `TestProtocol`, `TestSimWatch` | Fix protocol code. |
| Full pipeline: cards, roster, dedupe, buttons, alerts, cooldown, map file, demo script | ✅ | 1 | `TestPipeline`, `python atakbridge.py sim` | Fix orchestration. |
| UDP listener receives CoT over **unicast and multicast**; scaffold copies tree | ✅ | 2 | Fixture sender against `listen` (both modes); `TestScaffold`; CI drift check | Check firewall/port/multicast. |
| **Real CMF Watch Pro 3 pairing/auth/frames** | ⚠️ | 3 | [AtakBridge U1](atakbridge/docs/06-verification.md#u1--real-cmf-watch-pro-3-pairing-and-frames) | Same bring-up path as RadiaBridge. |
| **Contacts roster renders on the watch's contacts screen** | ⚠️ | 3 | [U2](atakbridge/docs/06-verification.md#u2--contacts-roster-on-the-watch) | Check row layout/firmware behaviour. |
| **Notification cards + vibration (HOSTILE NEAR / ARRIVED / CONTACT LOST)** | ⚠️ | 3 | [U3](atakbridge/docs/06-verification.md#u3--alert-cards-and-vibration) | Check FIND_WATCH. |
| **Media buttons drive select / screen / active / back** | ⚠️ | 3 | [U4](atakbridge/docs/06-verification.md#u4--media-button-mapping) — `dump` | Remap `Cfg` / `BTN_*`. |
| **Android app compiles** | ⚠️ | 3 | [U5](atakbridge/docs/06-verification.md#u5--android-app-compiles) | Needs JDK 17 + Android SDK 35. |
| **Android app runtime** (permissions, MulticastLock, UDP 6969, map preview, watch link, buttons) | ⚠️ | 3 | [U6](atakbridge/docs/06-verification.md#u6--android-app-runtime-on-a-phone) | See plan. |
| **Real ATAK CoT reaches the bridge** (which objects ATAK sends; mesh vs self-hosted server) | ⚠️ | 3 | [U7](atakbridge/docs/06-verification.md#u7--real-atak-cot-reaches-the-bridge) | Configure ATAK mesh/multicast or a unicast forwarder; plugin route for local-only objects. |
| **Self identification with real callsigns** | ⚠️ | 3 | [U8](atakbridge/docs/06-verification.md#u8--self-identification-with-real-callsigns) | Set `--self` / `SELF_CALLSIGN`. |
| **Battery / multicast lock behaviour on a phone** | ⚠️ | 3 | [U9](atakbridge/docs/06-verification.md#u9--battery-and-background-behaviour) | Disable battery optimisation. |
| Live bitmap map **on the watch itself** | ℹ️ | — | Not possible on stock firmware (static watchfaces, text-only surfaces). Map is phone-side; watch gets text. See [feasibility](atakbridge/docs/01-feasibility.md). | — |

---

## Fastest path through the unverified items

If you only have a few minutes, do these in order — each one closes the biggest unknown
first:

1. **RadiaBridge, real watch** — `cd radiabridge && python radiabridge.py run --script demo`
   (needs `pip install bleak`, Nothing X disconnected). This tests pairing, auth, the
   music card, the alarm card, and vibration in one run.
2. **AtakBridge, real watch** — `cd atakbridge && python atakbridge.py run --script demo`.
   This tests pairing, auth, the music card, the contacts roster, alert cards, and buzz.
3. **RadiaBridge, real notification** — `python radiabridge.py scan` with the RadiaCode
   app open on a USB-connected phone.
4. **AtakBridge, real CoT** — `python atakbridge.py listen` with ATAK on the same Wi-Fi
   (mesh/multicast) or with a unicast forwarder.
5. **Both Android apps** — build with Android Studio or JDK 17 + Android SDK 35, install
   the APK, follow the tutorial's phone setup, and run the checklist.

Full steps, expected outputs, and failure handling for each are in
[`radiabridge/docs/06-verification.md`](radiabridge/docs/06-verification.md) and
[`atakbridge/docs/06-verification.md`](atakbridge/docs/06-verification.md).

---

## About the projects (context)

- Both tools are **hobby / learning projects** built from two community briefs. The ATAK
  companion in particular is a **training / for-fun project**: it is not intended for
  operational, tactical, or safety use, and must not be relied on as such.
- The CMF Watch Pro 3 is **not standalone**: it has no public app runtime or SDK, so any
  functionality needs a phone-side bridge (which is why both tools are phone/computer
  first, watch second).
- AtakBridge needs no cloud service. It listens to whatever CoT reaches it: ATAK's
  native mesh output (device-to-device, no server) or a self-hosted TAK server /
  forwarder on your network.
- Both projects are unofficial and not affiliated with RadiaCode, CMF/Nothing, or TAK.
