# Phase 1 — Feasibility

## Context and scope

- This project comes from a **training / for-fun brief** ("helps people learn stuff").
  It is an educational demonstration of how far a stock CMF Watch Pro 3 can be pushed as
  a companion display for ATAK — **not** an operational or safety tool. ATAK remains the
  primary tactical software; the watch only shows supplementary information.
- **The watch cannot stand alone.** It has no public app runtime/SDK and no app loader,
  so a phone-side bridge (or computer, for testing) is always required. The brief's
  "ATAK → Android Companion Bridge → CMF Watch Pro 3" architecture is therefore the
  only practical shape, not a limitation of this implementation.
- **No backend is required, and no cloud is used.** ATAK has native mesh integration
  (device-to-device CoT, no server), and a self-hosted TAK server / forwarder also works.
  AtakBridge simply listens to whatever CoT reaches its UDP port. The "backend" in the
  architecture is the companion itself (the phone app or the Python process).
- **Feasibility summary:** with a backend/bridge it is clearly doable (CoT in → text
  cards, roster, alerts, and a phone-rendered map out); as a standalone watch app it is
  not possible on stock firmware.

## The watch: what it is and what it can show

The CMF Watch Pro 3 is **not Wear OS**: Zephyr RTOS on an Actions ATS3089C, 466×466
AMOLED, a proprietary BLE GATT protocol, no app store, no third-party app loader. A
native ATAK app on the watch is not practical.

What community tooling ([cmfkit / CMF-Open](https://github.com/TechJeeper/CMF-Open),
[CMF-Watch-Pro-2-BLE-Protocol](https://github.com/joshuapassos/CMF-Watch-Pro-2-BLE-Protocol),
Gadgetbridge) has established you can use from a phone:

| Surface | Opcode | Capacity | Behaviour |
| --- | --- | --- | --- |
| Music card | `FFFF:905C` | 64 B × 2 lines | persists, silent, updates in place |
| Notification card | `0065:0001` | 20 B title + 128 B body | vibrates, overlays |
| Contacts list | `00D5:0001` | 20 rows × (32 B name + 25 B detail) | scrollable, silent |
| Weather tile | `FFFF:906B` | 32 B city slot | static until rewritten |
| Find watch | `005D:0001` | — | vibrates |
| Media buttons (watch → phone) | `FFFF:A05D` | 1 byte code | the only input channel |

Watch → phone input exists on **one channel only**: media buttons.

### The hard question: can the watch show a dynamic 466×466 map?

- **Custom watchfaces are static images.** They cannot display live data. That rules
  out a watchface as a moving map.
- **No surface accepts an arbitrary bitmap at runtime.** The music, notification,
  weather and contacts surfaces are text/records, not images. Nothing in the community
  protocol pushes a rendered frame to the screen.
- **Custom firmware** (Zephyr + LVGL on the ATS3089C, as researched by cmfkit) could in
  principle run a real map app, but it is experimental, needs boot/signing/installation
  to be validated, and risks bricking the watch. It is **not** assumed feasible here.

**Conclusion:** the brief's own strategy — phone renders the simplified map, watch
displays — is implementable only in this form on stock firmware:

1. **Phone side renders the real 466×466 tactical map** (Python writes `map.png`;
   Android draws it with Canvas and previews it in the app).
2. **Watch side shows a compact text tactical picture** built from the same data:
   - music card = overview (`HDG 045°NE  3 CTS 2 WP` / `NEAR VIPER 462m 053°NE`) or
     navigation (`VIPER 462m 053°NE` / `REL R008°  BAT 76%  1.0m/s  Team Member`);
   - contacts list = scrollable roster with distance and bearing per contact/waypoint;
   - notification card + buzz = HOSTILE NEAR, ARRIVED, CONTACT LOST.
3. **Interaction** = media buttons (select next, switch screen, active mode, back).

This is the maximum tactical awareness the stock watch can deliver, with zero watch-side
processing. The map-rendering pipeline is already at 466×466 so a future firmware or
protocol path that accepts an image can reuse it unchanged.

## ATAK: how to get tactical data out

ATAK (CIV) is an Android app with a plugin architecture and a standard event format,
**Cursor on Target (CoT)** — XML events describing position, type, callsign, course,
battery, etc.

| Option | How it works | Pros | Cons |
| --- | --- | --- | --- |
| **1. ATAK plugin** | A small ATAK plugin (Android app loaded into ATAK's runtime) reads ATAK's own map objects/overlays and forwards them. | Access to everything ATAK displays, including locally created markers not sent over the network. | Needs ATAK plugin SDK/CIV build, signing/validation, exact version match, more moving parts. |
| **2. CoT over UDP (chosen)** | ATAK emits CoT (Mesh SA multicast `239.2.3.1:6969`, or a unicast forwarder/TAK server pointed at the bridge). The bridge only listens. | No ATAK modification, no signing, version-independent, standard format, works with any CoT source (TAK server, other devices, scripts). | Only objects ATAK actually transmits on that transport; network must allow multicast/unicast. |
| **3. Screen scraping / accessibility** | Read ATAK's UI. | Nothing to configure. | Fragile, intrusive, poor data quality. Rejected. |

This build implements **option 2**. ATAK's CoT transport details and exact configuration
steps (which vary by ATAK version) are in `docs/03-cot-and-atak-integration.md`. The
plugin route is the recommended next step if complete local-map access is needed; the
`Picture` model and watch/map layers do not care where the CoT came from.

## What data the bridge actually needs

Only a subset of CoT:

| CoT field | Use |
| --- | --- |
| `uid`, `type` | identity and classification (`a-f*` friendly, `a-h*` hostile, `a-n*` neutral, `a-u*` unknown, `b-m-p-w*` waypoint, other `b-*` marker) |
| `point lat/lon` | position |
| `time`, `stale` | how long the event stays fresh (TTL); fallback 300 s |
| `detail/contact@callsign` | label |
| `detail/track@course`, `speed` | self heading arrow, relative bearing, contact speed |
| `detail/status@battery` | contact info line |
| `detail/__group@name/role` | contact info line |
| `detail/remarks` | kept in the model (not shown on the watch) |

Everything else is ignored without error.

## Risks and how this build treats them

| Risk (from the brief) | Status |
| --- | --- |
| Watch display limitations (large dynamically changing map imagery) | Resolved by design: map is phone-side; watch gets text. Documented above. |
| Watch Bluetooth compatibility | Same community protocol as RadiaBridge; unit-tested against the simulator, **not yet validated on a physical Pro 3**. Bring-up path: `dump`, `run --script demo`. |
| ATAK data extraction | CoT UDP implemented and tested with fixtures and a live UDP listener. What your ATAK emits over UDP depends on its network config; plugin route documented as future work. |
| Map rendering | Stdlib Python renderer + Android Canvas renderer, both 466×466, north-up, auto-fit, readable at a glance. |
| Contact management (updates, removals, stale positions) | TTL from CoT `stale − time` (fallback 300 s), prune + CONTACT LOST notification, nearest-first sorting. |
| User interaction | Media buttons only; mapped to select/screen/active/back. Zoom/pan not available. |
| Native interactive map on watch | Potentially blocking on stock firmware; out of scope (custom firmware). |
