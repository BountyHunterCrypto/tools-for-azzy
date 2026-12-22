# Dose and alarm tuning

## Integration

Dose = sum over segments of `(rate_prev + rate_now) / 2 × dt`. Trapezoid, not
`rate × elapsed`: the latter assumes the newest sample held for the whole window and
over-reports badly across a long gap.

`dt` is computed from a monotonic clock and clamped at 90 s so a sleeping phone cannot
add phantom dose. When the source reports `NO DATA` (no reading for 90 s), the integral
is paused: the next fresh reading only seeds the integral and adds nothing for the
gap. This is covered by tests:

- `test_trapezoid_value` — midpoint average over the segment.
- `test_beats_rate_times_elapsed` — a step change does not over-report.
- `test_gap_clamped` — a 600 s jump counts at most 90 s.
- `test_pause_adds_no_dose_across_gap` — NO DATA breaks the integral.
- `test_no_data_gap_does_not_add_phantom_dose` — end-to-end pipeline check.

## Thresholds

Background is typically 0.08–0.20 µSv/h. Start `rate` around 3× the local background
average, not at an absolute number.

| Setting | Default | Notes |
| --- | --- | --- |
| `rate` | 0.50 µSv/h | Rate trigger. |
| `dose` | 20.0 µSv | Session dose trigger, for slow buildups. |
| `dwell_s` | 3 s | A single spurious count does not fire an alarm; the timer is reset across a NO DATA gap. |
| `hysteresis` | 0.15 | Clear level is 15% below the trigger, so a hovering reading does not chatter. |
| `clear_s` | 20 s | Must stay below the clear level for 20 s before auto-clear (non-latching only). |
| `latching` | true | Stays until acknowledged; `false` auto-clears. |

While in alarm, the bridge pushes every 1 s and the music card shows:

- line 1: current dose rate
- line 2: elapsed time above threshold + dose accumulated during the event

Acknowledging (media button `2` or the phone notification action) returns to normal
mode. Triggering resets the event dose counter so the next event starts at zero;
the session total keeps accumulating.

## Calibration

Compare the session total against the detector's own accumulated dose over an hour of
steady background. They should agree within a few percent. A persistent offset means a
unit-scaling bug or a stale/duplicated source reading, not drift.

## Tuning on the watch

- If updates feel slow during an event, lower `active_s` (default 2 s) — the RadiaCode
  notification itself updates roughly every 1–2 s, so going much below that only
  re-sends the same reading.
- If the alarm chatters on a noisy source, raise `dwell_s` and `hysteresis`.
- If you want automatic clear after an event, set `latching = false` and tune
  `clear_s`.
