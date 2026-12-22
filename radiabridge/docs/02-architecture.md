# Architecture

All arithmetic, thresholds, latching, and persistence are phone-side. The watch
receives finished strings and a vibration trigger.

```
┌────────────────────┐  BLE   ┌──────────────────────┐  notification  ┌──────────────────────────────┐
│ RadiaCode detector │ ─────▶ │ Official RadiaCode   │ ─────────────▶ │ RadiaBridge (phone)          │
│ RC-10x             │        │ app (sole BLE owner) │                │ parser → dose integral →     │
└────────────────────┘        └──────────────────────┘                │ alarm state machine          │
                                                                       └──────────────┬───────────────┘
                                                                                      │ BLE GATT
                                                                                      ▼
                                                                       ┌──────────────────────────────┐
                                                                       │ CMF Watch Pro 3              │
                                                                       │ music card · notification ·  │
                                                                       │ buzz · media buttons         │
                                                                       └──────────────────────────────┘
```

## Components

| Component | Python (`radiabridge.py`) | Android (`android/.../radiabridge/`) |
| --- | --- | --- |
| Reading source | `AdbSource`, `ScriptSource` | `RadiaNotificationListener` → `ReadingBus` |
| Parser | `parse()` | `ReadingParser` |
| Dose integral | `Integrator` | `DoseIntegrator` |
| Alarm | `Alarm`, `Cfg` | `AlarmEngine`, `AlarmSettings` |
| Watch protocol | `encode`/`decode`, `Op`, `p_*` payloads, `SimWatch`, `BleTransport` | `CmfFrame`, `CmfOps`, `CmfCrypto`, `CmfPayloads`, `CmfLink` |
| Orchestration | `Bridge` | `BridgeService` |
| UI | CLI output | `MainActivity` (Compose) |

## Rules

1. The bridge never opens a BLE connection to the detector.
2. A reading older than 90 s is absent, not zero, so a dropped link cannot drag the
   integral down or trigger alarms across the gap.
3. Timestamps use a monotonic clock (`time.monotonic()` / `elapsedRealtime()`), immune
   to wall-clock changes.
4. Deduplicate before transmit; identical frames are wasted radio.
5. A `NO DATA` gap pauses the integral (the next reading starts a fresh segment) and
   drops the alarm dwell/clear timers.
6. The session dose is persisted on Android (`SharedPreferences`) so a service restart
   does not lose the total; the dose-rate history is intentionally not persisted (the
   first sample after a restart only seeds the integral).

## Failure modes

| Failure | Handling |
| --- | --- |
| RadiaCode app killed | staleness → `NO DATA`, integral paused, dwell/clear timers reset |
| Notification access revoked | listener stops receiving; staleness takes over; re-grant access |
| Watch out of range | connect loop retries every 15 s; disconnect triggers reconnect after 5 s; alarm still shows as a phone notification (`ALARM` in the ongoing notification) |
| Stored auth key rejected (watch reset) | key is discarded and the bridge pairs again |
| Phone reboot | `BootReceiver` restarts the foreground service; session total restored from disk |
| Alarm ack | watch media button `2` or the phone notification **Acknowledge** action |
| Service restart | session dose restored; integrator resumes from the next fresh reading |

## Android app specifics

- `BridgeService` is a foreground service (`connectedDevice`) so Android keeps the
  BLE session alive.
- `CmfLink` serialises GATT writes (waits for `onCharacteristicWrite`) and waits for
  service discovery instead of sleeping blindly.
- The ongoing RadiaBridge notification shows the bridge state (`idle`, `monitoring`,
  `connected`, `ALARM`, `watch not found`, …) and carries the Acknowledge action.
- `MainActivity` shows the latest reading and has buttons for notification access,
  start/stop, and resetting the session dose.
