# Tools for Azzy

A collection of small tools built for the **CMF Watch Pro 3**. Each project lives in its
own folder with its own README, tests, docs, and a **step-by-step tutorial** that walks
from "zero hardware" to a real watch.

> **Read this first:** [VERIFICATION.md](VERIFICATION.md) explains exactly what is
> proven, what is not, what each gap means, and how to test it on your hardware. Word
> list: [docs/GLOSSARY.md](docs/GLOSSARY.md).

## Projects

| Project | What it does | Tutorial | Try it now (no hardware) |
| --- | --- | --- | --- |
| [RadiaBridge](radiabridge/) | Live radiation readings from a RadiaCode detector on the watch, with cumulative dose tracking and wrist alarms. The official RadiaCode app stays the detector interface. | [RadiaBridge tutorial](radiabridge/docs/05-tutorial.md) | `cd radiabridge` → `python radiabridge.py test` → `python radiabridge.py sim` |
| [AtakBridge](atakbridge/) | Tactical companion for ATAK: listens to Cursor on Target (CoT) over UDP, renders a 466×466 tactical map phone-side, and puts contacts, waypoints, distance/bearing, and alerts on the watch. ATAK stays the tactical system of record. | [AtakBridge tutorial](atakbridge/docs/05-tutorial.md) | `cd atakbridge` → `python atakbridge.py test` → `python atakbridge.py sim --out map.png` |

Both Python tools are single-file and stdlib-only (Python 3.10+). Both Android apps are
in their project's `android/` folder (Kotlin + Jetpack Compose).

## How the tools run

Both projects follow the same shape: **something produces data on the phone/computer →
the bridge turns it into finished strings and alerts → the watch displays them.** The
watch never parses input, never does maths, and never stores anything.

```
RADIABRIDGE
  RadiaCode detector ──BLE──▶ official RadiaCode app (sole detector owner, ongoing notification)
                                   │  notification text
                                   ▼
  Python:   python radiabridge.py scan / run     Android: RadiaBridge app
            (adb reads the notification)                    (NotificationListenerService reads it)
                                   │
                    parse → trapezoidal dose integral → alarm state machine
                                   │  music card · alarm notification · FIND_WATCH buzz
                                   ▼
                              CMF Watch Pro 3   ◀── media buttons (active mode, acknowledge)

ATAKBRIDGE
  ATAK / any CoT source ──UDP 6969 (ATAK native mesh multicast 239.2.3.1, or unicast)──▶
  Python:   python atakbridge.py listen / run    Android: AtakBridge app
                                                  (CoT UDP receiver + MulticastLock)
                                   │
                    CoT parser → tactical picture → geo maths → alerts
                    ├─▶ 466×466 map PNG / in-app map preview (phone-side)
                    └─▶ watch text: overview/nav card · contacts roster · alert card + buzz
                                   │
                              CMF Watch Pro 3   ◀── media buttons (select · screen · active · back)
```

### Ways to run each tool

| Mode | RadiaBridge | AtakBridge | Needs |
| --- | --- | --- | --- |
| **Simulator** (no hardware, instant) | `python radiabridge.py sim` | `python atakbridge.py sim --out map.png` | Python 3.10+ |
| **Render only** (no hardware, no network) | `python watchface/make_dial.py` | `python atakbridge.py render fixtures/demo_cot.xml --out map.png` | Python 3.10+ |
| **Computer, live data, no watch** | `python radiabridge.py scan` (phone over USB/adb) | `python atakbridge.py listen` (CoT over UDP) | Phone with RadiaCode / ATAK or fixture sender |
| **Computer + real watch** | `python radiabridge.py run` (`pip install bleak`) | `python atakbridge.py run` (`pip install bleak`) | + CMF Watch Pro 3, Nothing X disconnected |
| **Android app** (everyday use) | `radiabridge/android/` → build APK → phone | `atakbridge/android/` → build APK → phone | + JDK 17 + Android SDK 35 |

Setup in one line each (full walkthroughs in the tutorials):

```bash
# RadiaBridge
cd radiabridge && python radiabridge.py test && python radiabridge.py sim

# AtakBridge
cd atakbridge && python atakbridge.py test && python atakbridge.py render fixtures/demo_cot.xml --self ALPHA-1 --out map.png
```

## Verified vs unverified at a glance

"Verified" always means **at the level stated** — see [VERIFICATION.md](VERIFICATION.md)
for the full model and the claim-by-claim matrix.

| Level | Meaning | What it proves | What it does not prove |
| --- | --- | --- | --- |
| ✅ **Automated** | Tests pass locally and in CI (Python 3.10 / 3.12 / 3.13) against a simulated watch. | Logic, byte layouts, crypto, state machines, map rendering, pipeline. | Real hardware, the real phone apps, or the Android code compiling. |
| ✅ **Exercised on a computer** | Commands run for real while assembling the repo (sim, render, UDP unicast + multicast fixtures, scaffold). | CLI, file output, networking. | Hardware. |
| ⚠️ **Unverified** | Needs your watch / phone / ATAK network. Each has a numbered test plan. | — | — |

| Project | Verified (automated / computer) | Not yet verified (needs your hardware) |
| --- | --- | --- |
| **RadiaBridge** | 48 tests: AES vectors, framing, payloads, parser, trapezoid dose, NO DATA pause, alarm states, full pipeline, sim handshake; `sim`; `scan` without adb; watchface; scaffold drift. | Real Watch Pro 3 pairing/music card/alarm card + buzz; button codes; your RadiaCode notification text (`scan`); Android compile + runtime; safe alarm test; dose calibration; battery. → [details](radiabridge/docs/06-verification.md) |
| **AtakBridge** | 51 tests: CoT parsing, classification, geo maths, picture, cards/roster, 466×466 map PNG, protocol, sim handshake, full pipeline; `render`; `sim`; UDP listener over unicast + multicast; scaffold. | Real Watch Pro 3 pairing/music card/contacts roster/alert cards + buzz; button mapping; Android compile + runtime; real ATAK CoT arriving (mesh or self-hosted server); self callsign; battery. → [details](atakbridge/docs/06-verification.md) |

**Fastest way to close the biggest unknowns** (full steps in each verification doc):
`python radiabridge.py run --script demo`, `python atakbridge.py run --script demo`
(real watch from a computer), then `python radiabridge.py scan` / `python atakbridge.py listen`
(real data), then build and install the Android apps.

## Repository layout

```
tools-for-azzy/
├── VERIFICATION.md         # what is proven, what is not, and how to test it (start here)
├── docs/GLOSSARY.md        # every term in plain English
├── radiabridge/            # Project 1 — RadiaCode → CMF Watch Pro 3
│   ├── radiabridge.py      #   single-file bridge, simulator, tests, scaffolder
│   ├── android/            #   Android companion app (Kotlin + Compose)
│   ├── watchface/          #   cosmetic dial.png + renderer
│   └── docs/               #   feasibility, architecture, data source, tuning, tutorial, verification
├── atakbridge/             # Project 2 — ATAK CoT → CMF Watch Pro 3
│   ├── atakbridge.py       #   single-file bridge, map renderer, simulator, tests
│   ├── android/            #   Android companion app (Kotlin + Compose)
│   ├── fixtures/           #   demo CoT XML for testing without ATAK
│   └── docs/               #   feasibility, architecture, CoT/ATAK integration, map, tutorial, verification
└── .github/workflows/ci.yml  # CI: both test suites, simulated runs, fixture render, scaffold checks
```

## Testing everything (no hardware)

```bash
cd radiabridge && python radiabridge.py test && python radiabridge.py sim
cd ../atakbridge && python atakbridge.py test && python atakbridge.py sim --out map.png
```

Expected: `48 tests, 0 failures, 0 errors` (RadiaBridge) and
`51 tests, 0 failures, 0 errors` (AtakBridge).

## Context and caveats

- Both tools are **hobby / learning projects** built from two community briefs. The ATAK
  companion in particular is a **training / for-fun project** — it is **not** intended
  for operational, tactical, or safety use, and must not be relied on as such.
- The CMF Watch Pro 3 is **not standalone** (no public app runtime or SDK), so every
  feature needs a phone-side (or computer-side) bridge. That is why both tools are
  phone/computer first and watch second.
- Neither tool needs a cloud service. AtakBridge listens to ATAK's native mesh output or
  a self-hosted TAK server / forwarder; RadiaBridge reads the official RadiaCode app's
  local notification.
- Neither app has been run on a physical watch, and the Android apps have not yet been
  compiled on a machine with a JDK/Android SDK. Each project's tutorial and verification
  doc has the exact bring-up checklist.
- Unofficial community projects — not affiliated with RadiaCode, CMF/Nothing, or TAK.
