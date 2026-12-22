# Tools for Azzy

A collection of small tools built for Azzy.

Every project lives in its own folder with its own README, tests, and a **step-by-step
tutorial** that walks from "zero hardware" to a real CMF Watch Pro 3.

## Projects

| Project | What it does | Tutorial | Try it now (no hardware) |
| --- | --- | --- | --- |
| [RadiaBridge](radiabridge/) | Live radiation readings from a RadiaCode detector on a CMF Watch Pro 3, with cumulative dose tracking and wrist alarms. Keeps the official RadiaCode app as the detector interface. | [RadiaBridge tutorial](radiabridge/docs/05-tutorial.md) | `cd radiabridge` → `python radiabridge.py test` → `python radiabridge.py sim` |
| [AtakBridge](atakbridge/) | Tactical companion for ATAK: listens to Cursor on Target (CoT) over UDP, renders a 466×466 tactical map phone-side, and puts contacts, waypoints, distance/bearing and alerts on the watch. ATAK stays the tactical system of record. | [AtakBridge tutorial](atakbridge/docs/05-tutorial.md) | `cd atakbridge` → `python atakbridge.py test` → `python atakbridge.py sim --out map.png` |

Both Python tools are single-file and stdlib-only (Python 3.10+); both Android apps are
in their project's `android/` folder (Kotlin + Jetpack Compose).

## Repository layout

```
tools-for-azzy/
├── radiabridge/            # Project 1 — RadiaCode → CMF Watch Pro 3
│   ├── radiabridge.py      #   single-file bridge, simulator, tests, scaffolder
│   ├── android/            #   Android companion app
│   ├── watchface/          #   cosmetic dial.png + renderer
│   └── docs/               #   feasibility, architecture, data source, tuning, tutorial
├── atakbridge/             # Project 2 — ATAK CoT → CMF Watch Pro 3
│   ├── atakbridge.py       #   single-file bridge, map renderer, simulator, tests
│   ├── android/            #   Android companion app
│   ├── fixtures/           #   demo CoT XML for testing without ATAK
│   └── docs/               #   feasibility, architecture, CoT/ATAK integration, map, tutorial
└── .github/workflows/      # CI: tests, simulated runs, scaffold drift check
```

## Testing everything (no hardware)

```bash
cd radiabridge && python radiabridge.py test && python radiabridge.py sim
cd ../atakbridge && python atakbridge.py test && python atakbridge.py sim --out map.png
```

Expected: `48 tests, 0 failures, 0 errors` (RadiaBridge) and
`51 tests, 0 failures, 0 errors` (AtakBridge).

## Status

- ✅ Python logic, protocol, map rendering, and simulated pipelines are covered by tests
  and run in CI (Python 3.10 / 3.12 / 3.13).
- ⚠️ Neither app has been run on a physical CMF Watch Pro 3, and the Android apps have
  not yet been compiled on a machine with a JDK/Android SDK. Each project's tutorial has
  a "what is unverified" note and a hardware bring-up checklist.

Unofficial community projects — not affiliated with RadiaCode, CMF/Nothing, or TAK.
