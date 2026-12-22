package dev.venice.radiabridge.alarm

import dev.venice.radiabridge.data.RadiaReading

enum class AlarmState { NORMAL, ALARM }

class AlarmEngine(var cfg: AlarmSettings) {

    @Volatile var state = AlarmState.NORMAL
        private set
    @Volatile var startedAt = 0L
        private set

    private var aboveSince = 0L
    private var belowSince = 0L

    sealed interface Event {
        data object Trigger : Event
        data object Clear : Event
    }

    fun update(r: RadiaReading, sessionUsv: Double): Event? {
        val over = r.doseUsvH >= cfg.rateUsvH || sessionUsv >= cfg.doseUsv
        return when (state) {
            AlarmState.NORMAL ->
                if (!over) { aboveSince = 0L; null }
                else {
                    if (aboveSince == 0L) aboveSince = r.at
                    if (r.at - aboveSince >= cfg.dwellMs) {
                        state = AlarmState.ALARM
                        startedAt = r.at
                        Event.Trigger
                    } else null
                }

            AlarmState.ALARM -> {
                val clear = r.doseUsvH < cfg.rateUsvH * (1 - cfg.hysteresis)
                if (!clear) { belowSince = 0L; null }
                else {
                    if (belowSince == 0L) belowSince = r.at
                    if (r.at - belowSince >= cfg.clearMs && !cfg.latching) {
                        state = AlarmState.NORMAL
                        Event.Clear
                    } else null
                }
            }
        }
    }

    fun acknowledge() {
        state = AlarmState.NORMAL
        aboveSince = 0L
        belowSince = 0L
    }

    /** Drop dwell/clear timers so they never span a NO DATA gap. */
    fun pause() {
        aboveSince = 0L
        belowSince = 0L
    }

    fun elapsedText(now: Long): String {
        val s = ((now - startedAt) / 1000).coerceAtLeast(0)
        return "%02d:%02d".format(s / 60, s % 60)
    }
}
