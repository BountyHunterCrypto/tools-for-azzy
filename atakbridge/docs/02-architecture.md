# Architecture

```
┌──────────────────────┐   CoT XML    ┌─────────────────────────────────────────────────────┐
│ ATAK (phone/network) │ ───UDP────▶  │ AtakBridge (phone: Android app / Python bridge)     │
│ or any CoT source    │  6969 /      │                                                     │
└──────────────────────┘  239.2.3.1   │  CotReceiver ─▶ CotParser ─▶ Picture (events, TTL)  │
                                       │                                  │                  │
                                       │        ┌─────────────────────────┼───────────────┐  │
                                       │        ▼                         ▼               ▼  │
                                       │  WatchText (cards,        render_map         alerts  │
                                       │  roster)                  (466×466 PNG/Bitmap)       │
                                       │        │                         │               │  │
                                       │        │ dedupe                  ▼               ▼  │
                                       │        │                  map.png / in-app    NOTIFY + │
                                       │        ▼                  preview            FIND_WATCH │
                                       │  CMF BLE link (AES frames)                           │
                                       └────────┼─────────────────────────────────────────┘
                                                ▼
                                       ┌──────────────────────────────┐
                                       │ CMF Watch Pro 3              │
                                       │ music card · contacts list · │
                                       │ notification card · buttons  │
                                       └──────────────────────────────┘
```

## Components

| Component | Python (`atakbridge.py`) | Android (`android/.../atakbridge/`) |
| --- | --- | --- |
| CoT input | `CotUdpSource`, `ScriptSource` | `cot/CotReceiver.kt` (MulticastSocket / DatagramSocket) |
| CoT parsing | `parse_cot`, `classify` | `cot/CotParser.kt`, `cot/CotEvent.kt` |
| Geo math | `haversine_m`, `bearing_deg`, `compass`, `relative_deg`, `fmt_*`, `project` | `geo/Geo.kt` |
| Tactical picture | `Picture` | `tactical/Picture.kt` |
| Watch text | `card_overview`, `card_nav`, `roster_rows` | `tactical/WatchText.kt` |
| Map renderer | `Canvas` + 5×7 font + `render_map` → PNG bytes | `map/MapRenderer.kt` (Android Canvas → Bitmap) |
| Watch protocol | `encode`/`decode`, `Op`, `p_*`, `SimWatch`, `BleTransport` | `cmf/CmfFrame.kt`, `CmfOps.kt`, `CmfCrypto.kt`, `CmfPayloads.kt`, `CmfLink.kt` |
| Orchestration | `Bridge` | `service/BridgeService.kt` |
| UI | CLI (`render`, `sim`, `listen`, `run`) | `ui/MainActivity.kt` + `tactical/MapBus.kt` |

The Python and Kotlin implementations mirror each other: the same classification,
sorting, formatting, alert rules, and thresholds, so behaviour can be tested in Python
without a phone.

## Rules

1. **Listen-only.** The bridge never transmits to ATAK and never changes ATAK's network
   configuration. It only reads CoT datagrams on a local UDP port.
2. **The watch gets finished strings.** No CoT, no XML, no geometry, no map on the
   watch. Two GATT writes (music card) per refresh at most, plus a roster write when it
   changes and notification/buzz on alerts.
3. **Dedupe before transmit.** Identical music-card or roster frames are never resent.
4. **Monotonic time.** Freshness uses `time.monotonic()` / `elapsedRealtime()`; a CoT
   event's TTL comes from its own `stale − time` (clamped 1 s … 24 h, fallback 300 s).
5. **Stale = gone.** Expired events are pruned; contacts lost this way produce a
   `CONTACT LOST` notification (no buzz). Self position is re-resolved if self expires.
6. **Alerts never fire on the first batch.** The first batch after start primes the
   picture quietly, so joining a busy network does not buzz for every existing contact.
7. **Self identification.** `--self` / `SELF_CALLSIGN` matches a CoT uid or callsign;
   otherwise the first friendly ground unit (`a-f-G…`) is treated as self.

## Data flow per refresh

1. Collect all CoT datagrams received since the last refresh (or time out after the
   refresh interval: 30 s idle, 2 s active).
2. Parse each into `CotEvent`, ingest into the `Picture` (updating TTL).
3. Prune expired events → `lost` list.
4. Ensure `selected_uid` still exists; if not, select the nearest selectable item.
5. If primed, evaluate alerts (hostile-near, arrival, lost).
6. Build the card for the current screen (overview or nav) and push if changed.
7. Build the roster (nearest first, max 20) and push if changed.
8. Render the 466×466 map (written to `map.png` in Python; published to `MapBus` in
   Android for the in-app preview).
9. Sleep until the next batch or timeout.

Because the loop wakes on every incoming datagram, an important event (hostile crossing
the alert radius, arriving at a waypoint) triggers a notification immediately, even
while idle refresh is 30 s.

## Alerts

| Alert | Trigger | Buzz | Repeat rule |
| --- | --- | --- | --- |
| `HOSTILE NEAR` | hostile contact within `alert_m` (300 m) | yes (`FIND_WATCH`) | at most once per `alert_cooldown_s` (300 s) per contact |
| `ARRIVED` | within `arrive_m` (25 m) of a waypoint | yes | once per waypoint per session |
| `CONTACT LOST` | contact expired without a refresh | no | once per expiry |

Notification card title ≤ 20 bytes, body ≤ 128 bytes (watch limits). Bodies are short:
`RAVEN 194m 248°WSW`, `LZ-1 17m 015°NNE`, `VIPER last 121m 053°NE`.

## Android app specifics

- `BridgeService` is a foreground service (`connectedDevice`) holding a `WifiManager
  MulticastLock` so multicast CoT reaches the socket on Wi-Fi.
- `CotReceiver` binds UDP 6969, joins `239.2.3.1` when multicast is enabled (it also
  receives unicast sent to port 6969), parses with `XmlPullParser`, and feeds a
  `Channel` consumed by the tick loop.
- `MapBus` exposes the latest `Bitmap` + status as `StateFlow`s; `MainActivity` shows
  the map preview, status, and Start/Stop buttons.
- `CmfLink` serialises GATT writes (waits for `onCharacteristicWrite`), waits for
  service discovery, completes the connect waiter on `STATE_CONNECTED` (the original
  RadiaBridge draft hung here), retries pairing if a stored key is rejected, and
  exposes `notify()`, `alarmCard()`, `showStatus()`, `setLog()`.

## Failure modes

| Failure | Handling |
| --- | --- |
| No CoT yet / ATAK not sending | watch shows `NO ATAK DATA` / `listening for CoT`; map renders empty frame |
| ATAK stops updating a contact | TTL expires → pruned → `CONTACT LOST` |
| UDP port busy / multicast not joined | receiver catches, service keeps running; app status still updates; check port conflicts |
| Watch out of range | connect loop retries every 15 s; disconnect triggers reconnect after 5 s |
| Stored watch auth key rejected | key discarded and pairing retried |
| Phone reboot | `BootReceiver` restarts the foreground service |
| Service restart | picture starts fresh (next CoT batch repopulates it); watch cards dedupe from empty |
