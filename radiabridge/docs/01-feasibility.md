# Phase 1 — Feasibility

## Getting data out of the RadiaCode app

No public API, no broadcast, no exported provider. The app owns the BLE link to the
detector.

It does publish live count rate and dose rate in its ongoing notification — the
official manual, "Quick Start", says:

> If you pull down and open the notification screen, you will see the current values
> of the count rate and dose rate displayed in the device's information field.

That notification is the integration surface. `NotificationListenerService` (Android)
or `adb shell dumpsys notification --noredact` (Python bridge) reads it. The detector
connection is untouched; the official app stays primary.

Rejected alternatives:

- **Direct detector BLE** — cleanest data (~4 Hz, true CPS) but the detector serves
  one central at a time, so the official app has to close. Kept as a possible future
  backend, not the default.
- **Cloud / map** — latency and an account dependency.
- **Accessibility scraping** — fragile and intrusive.

## What the watch can display

No SDK, Zephyr RTOS, ATS3089C. Community protocol:
[joshuapassos/CMF-Watch-Pro-2-BLE-Protocol](https://github.com/joshuapassos/CMF-Watch-Pro-2-BLE-Protocol),
driven unchanged on the Pro 3 by Gadgetbridge.

| Surface | Opcode | Capacity | Behaviour |
| --- | --- | --- | --- |
| Music card | `FFFF:905C` | 64 B × 2 | persists, silent, updates in place |
| Notification card | `0065:0001` | 20 + 128 B | vibrates, overlays |
| Weather tile | `FFFF:906B` | 32 B city slot | static until rewritten |
| Contacts | `00D5:0001` | 20 × 57 B | scrollable, silent |
| Find watch | `005D:0001` | — | vibrates the watch |

Watch → phone input exists on one channel only: media buttons (`FFFF:A05D`).

## Design consequences

- Readout → **music card** (silent updates; the notification card vibrates).
- Alarm → **notification card** + **FIND_WATCH** buzz.
- "Active widget" → pressing media button `1` flips the phone into fast polling.
  There is no way for the watch to launch anything on the phone.
- Watchface → static dial, cosmetic only. Custom dials cannot show live data.
- Optional dose log → contacts list, for post-event review.

## Rates

Idle 30 s, active 2 s, alarm 1 s. The limiter is the source's own update cadence
(~1–2 s); identical frames are deduplicated so the radio stays quiet.

## Unverified

The protocol is exercised against a simulator and unit tests, not a physical Pro 3.
Expect an evening of bring-up on first pairing. Fallback if the music card rejects
payloads: the weather city slot.
