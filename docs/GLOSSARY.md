# Glossary

Plain-English definitions for every term used in this repo.

## The watch (both projects)

| Term | Meaning |
| --- | --- |
| **CMF Watch Pro 3** | The smartwatch both tools target. It is **not Wear OS**: Zephyr RTOS on an Actions ATS3089C chip, 466×466 AMOLED, no app store, no public SDK, no third-party app loader. |
| **Music card** | A watch screen that normally shows what the phone's music player is playing: two lines of text (title + artist). It stays visible, updates in place, and does **not** vibrate. Both tools use it as the always-on text readout. |
| **Notification card** | A watch screen that mirrors a phone notification. It **vibrates** and overlays the current screen. Used for alarms and tactical alerts. |
| **Contacts list** | A scrollable, silent list on the watch of up to 20 rows, each with a name (32 bytes) and a detail line (25 bytes). AtakBridge puts the contact roster here. |
| **Weather tile** | A watch weather screen whose "city" slot is 32 bytes of text. Kept as a fallback display surface. |
| **FIND_WATCH** | A protocol command that makes the watch vibrate (the "find my watch" feature). Used as the buzz for alarms/alerts. |
| **Media buttons** | The watch's play/pause/next/previous controls. Presses are sent back to the phone as one-byte codes — the **only** input channel from watch to phone. Default mapping: 1 = active/select, 2 = ack/screen, 3 = active, 4 = back (varies by tool and firmware; learn with `dump`). |
| **Active mode** | A faster refresh mode toggled by a media button: RadiaBridge pushes every 2 s instead of 30 s; AtakBridge refreshes every 2 s instead of 30 s and shows `ACT` on the map. |
| **Nothing X** | The official CMF phone app. It must be **disconnected** while a bridge is connected, because the watch serves only one phone session at a time. |
| **Community protocol** | The reverse-engineered CMF BLE protocol (originally documented for the Watch Pro 2, used unchanged on the Pro 3 by Gadgetbridge). Frame: `F5 | len | cmd1 | count | index | cmd2 | AES-128-CBC(body + CRC32)`. |
| **Pairing / auth key / session key** | First-time pairing reads a secret from the watch's AT shell (`AT GETSECRET`), proves knowledge with a SHA-256 challenge/response, derives a stored auth key, and then derives a per-session AES key. |
| **Simulated watch (`SimWatch`)** | An in-process fake watch used by tests and `sim`. It speaks the same framing, crypto, and handshake, so logic can be tested without hardware. It is **not** proof that real firmware behaves the same. |
| **Bleak** | The Python Bluetooth LE library used by `--transport ble` / `run` / `dump` to talk to a real watch from a computer. |

## RadiaBridge (radiation tool)

| Term | Meaning |
| --- | --- |
| **RadiaCode** | A portable radiation detector (RC-10x family) and its official Android app (`com.almacode.radiacode`). The app keeps the Bluetooth link to the detector. |
| **Dose rate** | Radiation intensity at this moment, shown in µSv/h (microsieverts per hour). The bridge normalises nSv, mSv, Sv, nR, µR, mR, R per hour to µSv/h. |
| **CPM / CPS** | Counts per minute / counts per second from the detector. CPS is converted to CPM (×60). |
| **Cumulative dose (session dose, `D`)** | Total dose accumulated since the session started or was reset, in µSv. Shown on the music card as `D 0.043 uSv`. |
| **Event dose** | Dose accumulated during the current alarm event, shown as `+0.01 uSv` in the alarm view. |
| **Trapezoidal integration** | How dose is accumulated: for each pair of readings, `(rate_prev + rate_now) / 2 × dt`. Never `latest rate × elapsed time` (that over-reports across gaps and step changes). |
| **Dwell** | How long the reading must stay over the threshold before an alarm triggers (default 3 s), so a single spurious count does not alarm. |
| **Hysteresis** | The clear level sits a percentage (default 15 %) below the trigger, so a reading hovering at the threshold does not chatter. |
| **Latching** | When true (default), an alarm stays active until acknowledged. When false, it auto-clears after the reading stays below the clear level for `clear_s`. |
| **Acknowledge (ack)** | Clearing an active alarm: press the watch's ack media button (default code 2) or tap Acknowledge on the phone notification. |
| **NO DATA** | Shown on the watch when no fresh reading has arrived for 90 s. The dose integral pauses and the alarm dwell/clear timers reset; the gap adds no phantom dose. |
| **Notification listener** | The Android service permission that lets RadiaBridge read the RadiaCode app's ongoing notification text. |

## AtakBridge (ATAK tactical tool)

| Term | Meaning |
| --- | --- |
| **ATAK** | Android Team Awareness Kit — a tactical situational-awareness app for Android. ATAK stays the primary tactical software; AtakBridge only reads its CoT traffic. |
| **CoT (Cursor on Target)** | ATAK's standard XML event format: an `<event>` with `uid`, `type`, `time`, `stale`, a `<point lat lon>` and a `<detail>` block (callsign, group, track, battery…). |
| **`uid`** | Unique id of a CoT object. Newer events with the same `uid` replace the old position. |
| **CoT type** | A code describing what the event is: `a-f…` friendly, `a-h…` hostile, `a-n…` neutral, `a-u…` unknown, `a-p…` pending, `b-m-p-w…` waypoint, other `b…` marker/POI. |
| **`stale` / TTL** | When a CoT event stops being fresh. AtakBridge uses `stale − time` (clamped 1 s … 24 h, fallback 300 s) as the event's lifetime; expired contacts are removed and reported as `CONTACT LOST`. |
| **Self** | Which event is *you*. Chosen by `--self` / `SELF_CALLSIGN` (uid or callsign), otherwise the first friendly ground unit (`a-f-G…`) heard. |
| **Tactical picture (`Picture`)** | AtakBridge's simplified model of the battlefield: current events, self position, contacts and waypoints sorted by distance, staleness. |
| **TAC / TAK server** | A self-hosted server (e.g. FreeTAKServer, TAK Server) that relays CoT between devices. Optional: ATAK's own mesh/multicast mode works without any server. |
| **Mesh SA / multicast** | ATAK's server-less situational awareness: CoT broadcast to the multicast group `239.2.3.1` on UDP port `6969`. AtakBridge listens there by default (and also accepts unicast to port 6969). |
| **Multicast lock** | An Android Wi-Fi permission/lock (`WifiManager.MulticastLock`) that lets an app receive multicast packets. The Android app holds one while the bridge runs. |
| **Forwarder** | Anything that relays CoT to an IP and UDP port (a TAK server data package, a relay script, or the fixture sender in the tutorial). Use with `--multicast off`. |
| **ATAK plugin** | An Android app loaded inside ATAK's runtime that can read ATAK's full local map. Not implemented here; the documented route to objects ATAK does not transmit. |
| **Hostile near** | Alert fired when a hostile contact is within `alert_m` (default 300 m): notification card + vibration, repeated at most every `alert_cooldown_s` (default 300 s) per contact. |
| **Arrived** | Alert fired once per waypoint when self is within `arrive_m` (default 25 m) of it: notification card + vibration. |
| **Contact lost** | Notification (no vibration) when a contact expires without a refresh. |
| **`REL` (relative bearing)** | Signed angle from your heading to the target: `L` = left, `R` = right, e.g. `REL R008°`. |
| **Roster** | The contacts-screen payload: nearest first, up to 20 rows of `name` + `distance bearing`. |
| **Phone-side map** | The 466×466 tactical map rendered by the phone/computer (Python writes `map.png`; the Android app previews it live). Stock watch firmware cannot display a dynamic bitmap, so the watch shows text instead. |

## Verification terms

| Term | Meaning |
| --- | --- |
| **Verified (Level 1)** | Proven by an automated test against the simulated watch / test fixtures. Proves logic and byte layouts, not hardware. |
| **Verified (Level 2)** | A command was actually run on a real computer while building the repo (e.g. UDP listener receiving fixtures). Proves the CLI/networking path, not hardware. |
| **Unverified (Level 3)** | Needs your physical watch, phone, RadiaCode app, or ATAK network. Each item has a numbered test plan in `docs/06-verification.md`. |
| **Bring-up** | The first time a tool is run against real hardware, working through the checklist step by step. |
| **Scaffold** | The command that writes/copies the Android app tree (`python radiabridge.py scaffold DIR`, `python atakbridge.py scaffold DIR`). |
| **Drift check** | A CI step that regenerates/copies the scaffold and diffs it against the committed `android/` folder, so the two cannot silently diverge. |
