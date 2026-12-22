# Reading source

Only notifications from `com.almacode.radiacode` whose text matches the dose-rate
pattern are accepted. That app's own alarm notifications are ignored because they do
not contain a dose-rate value; they never overwrite a reading.

## Accepted formats

The parser looks for a dose rate (`<number> <unit>/h`) and an optional count rate
(`<number> CPM|CPS`) anywhere in the notification text. Examples:

```
RadiaCode: 0.12 µSv/h, 14 CPM
RadiaCode: 0,12 µSv/h, 14 CPM        # decimal comma (locale)
RadiaCode: 1.85 µSv/h, 210 CPM
RadiaCode: 12.4 µR/h, 8 CPM
RadiaCode: 0.0004 mSv/h, 5 CPM
RadiaCode: 22.5 CPS, 0.31 µSv/h      # CPS is converted to CPM (×60)
```

Normalisation to µSv/h:

| Unit | Factor |
| --- | --- |
| nSv | 0.001 |
| µSv / uSv | 1 |
| mSv | 1 000 |
| Sv | 1 000 000 |
| nR | 0.00001 |
| µR / uR | 0.01 |
| mR | 10 |
| R | 10 000 |

CPS is multiplied by 60. Decimal commas are accepted.

A parse failure is not a zero: the last good reading is retained and ages out by the
staleness timer (90 s). If the field format ever changes, `radiabridge.py scan` prints
the raw notification lines so the regex is corrected in one place
(`DOSE_RE` / `RATE_RE` in Python, `ReadingParser` in Kotlin).

## Android source

`RadiaNotificationListener` receives every posted notification and filters on package
name. It joins `EXTRA_TITLE`, `EXTRA_TEXT`, `EXTRA_BIG_TEXT`, and `EXTRA_SUB_TEXT`,
then runs `ReadingParser.parse`. Valid readings are published to `ReadingBus` with an
`elapsedRealtime()` timestamp.

## Optional backend (not implemented here)

An earlier design note kept a `SOURCE=ble` backend that speaks the RadiaCode GATT
protocol directly, giving ~4 Hz and true CPS at the cost of closing the official app.
It is not part of this version; the notification path is the supported one.
