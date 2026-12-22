# Map, views, alerts, and refresh

## Phone-side map (`render_map` / `MapRenderer`)

Both renderers (Python stdlib → PNG, Android Canvas → Bitmap) produce the same layout at
**466×466**:

- **Background:** dark navy `#0a0e12` (battery-friendly on AMOLED).
- **Projection:** local equirectangular around self (or the first item when there is no
  self): `x = Δlon · cos(lat₀) · R`, `y = Δlat · R`, in metres. Good enough for the
  few-kilometre scale a watch readout covers.
- **Orientation:** north-up. A small `N ↑` sits below the top bar; your heading is in
  the top-left (`HDG 045°NE`) and the self arrow points along your course.
- **Auto-fit:** the view radius is `max(150 m, 1.18 × farthest item)` so everything
  visible fits with a margin. Range rings are drawn at a "nice" step (10, 20, 25, 50,
  100, 200, 250, 500 m, 1, 2, 2.5, 5, 10, … km); the step is shown bottom-right
  (`R 500m`).
- **Markers:**
  - self — cyan triangle rotated to `track@course` (points up when course is unknown);
  - friendly — green disc with dark centre;
  - hostile — red diamond with a dark cross;
  - neutral — grey disc; unknown/pending — yellow disc;
  - waypoint — orange diamond with hole;
  - marker — purple square with hole;
  - selected — white ring around the glyph plus a thin line from self.
- **Labels:** callsign (max 10 chars) next to each glyph, on a dark backing rectangle.
- **Top bar:** `HDG 045°NE` left; `3 CTS 2 WP` right, plus `ACT` when active mode is on.
- **Bottom bar:** selected item `VIPER 462m 053°NE REL R008°`, or `NEAR …` for the
  nearest contact, or `NO CONTACTS <lat> <lon>`, or `NO ATAK DATA`; ring step on the
  right.

Map updates: re-rendered every refresh tick, but only published/written when the bytes
change. In Python `--out map.png` writes the file (open it in any image viewer, or
share it from the phone); in Android the bitmap is shown live in `MainActivity`.

## Watch views

### Overview (default)

```
HDG 045°NE  3 CTS 2 WP
NEAR VIPER 462m 053°NE
```

- Line 1: heading (with 16-point compass) and counts of contacts and waypoints/markers.
- Line 2: nearest contact (any affiliation — a hostile closer than your teammates is
  what you want to see) or nearest waypoint if there are no contacts, or
  `NO CONTACTS  <lat> <lon>` if only self is known.
- Before any CoT: `NO ATAK DATA` / `listening for CoT`.

### Nav (selected item)

```
VIPER 462m 053°NE
REL R008°  BAT 76%  1.0m/s  Team Member
```

- Line 1: `[! | WP | MK ]<label> <distance> <bearing><compass>`.
- Line 2: `REL` = signed relative bearing from your heading (`L` left, `R` right),
  then kind-specific info:
  - contact: `BAT <n>%`, `<speed>m/s`, `<role>`;
  - waypoint/marker: `ARR <arrival radius>`;
  - no self position: `NO SELF POSITION`.
- Truncated to 64 UTF-8 bytes per line (music-card field size).

### Contacts list (watch's contacts screen)

Up to 20 rows, nearest first, contacts then waypoints/markers:

| Row name | Detail |
| --- | --- |
| `VIPER` | `462m 053°NE` |
| `BRAVO` | `497m 228°SW` |
| `! RAVEN` (hostile) | `1.1km 306°NW` |
| `WP LZ-1` | `361m 023°NNE` |
| `MK OBJ-7` | `512m 116°ESE` |

Sent as one chunked `CONTACTS` payload (`00D5:0001`) and only re-sent when the rows
change.

### Notification card + buzz

| Title | Body example | Buzz |
| --- | --- | --- |
| `HOSTILE NEAR` | `RAVEN 194m 248°WSW` | yes |
| `ARRIVED` | `LZ-1 17m 015°NNE` | yes |
| `CONTACT LOST` | `VIPER last 121m 053°NE` | no |

## Interaction map (media buttons)

| Default code | Action | Effect |
| --- | --- | --- |
| 1 | Select next | Cycles contacts (nearest first) then waypoints/markers, opens NAV |
| 2 | Screen | Toggles overview ↔ nav |
| 3 | Active | Toggles active mode (2 s refresh) and shows `ACT` on the map |
| 4 | Back | Overview, deselect (selection re-defaults to nearest) |
| other | ignored | — |

Button codes are hardware/firmware dependent. Learn yours with
`python atakbridge.py dump` (press each media button; the code prints). In Python use
`Cfg` fields (`select_button`, `screen_button`, `active_button`, `back_button`) or edit
the defaults; in Android edit `BTN_*` in `BridgeService.kt`.

Because watch → phone input is limited to button presses, zoom/pan is not available;
the map auto-fits instead. "Open tactical map display" maps to the always-on music
card; "switch between map and contact-list views" maps to the music card (map summary
/ nav) and the watch's own contacts screen (roster).

## Refresh strategy

| Mode | Interval | Notes |
| --- | --- | --- |
| Passive | — | The watch keeps showing the last music card / roster until replaced. |
| Normal (idle) | 30 s | Default cadence; dedupe keeps the radio silent when nothing changed. |
| Active map | 2 s | Toggled with the active button; shows `ACT` in the map top bar. |
| Contact selection | immediate | Button presses force a fresh push of the new view. |
| Navigation | on every refresh | Distance/bearing/relative recomputed from the latest positions. |
| Important event | immediate | The UDP loop wakes on each incoming datagram, so alerts fire on the batch that triggers them, even while idle. |

Every incoming CoT datagram wakes the loop; the 30 s timeout only drives periodic
refresh when nothing is arriving. That is how alerts stay immediate without paying for
constant updates.

## Tuning

| Goal | Change |
| --- | --- |
| More/less urgent hostile alerts | `alert_m` (default 300 m), `alert_cooldown_s` (300 s) |
| Arrival radius | `arrive_m` (25 m) — also change `ARRIVE_M` in Android `WatchText.kt` and `BridgeService.kt` |
| Contacts vanish too soon | ATAK `stale` duration, or `--stale` / `STALE_MS` fallback when CoT has no usable times |
| Faster/slower idle updates | `--idle` / `IDLE_MS`; active via `--active` / `ACTIVE_MS` |
| Fewer rows on the watch | `max_roster` / `WatchText.roster(limit)` (max 20 by protocol) |
| Map scale too zoomed in/out | auto-fit uses 1.18× farthest item; adjust the factor in `render_map` / `MapRenderer.render` if you want a different margin |
