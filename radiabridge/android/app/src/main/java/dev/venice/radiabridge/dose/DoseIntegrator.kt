package dev.venice.radiabridge.dose

import dev.venice.radiabridge.data.RadiaReading
import kotlin.math.max
import kotlin.math.min

/**
 * Trapezoidal integration of dose rate over time.
 * Never rate * elapsed: dose rate is a point estimate, the trapezoid averages
 * the segment. That difference is the whole error over a long night.
 */
class DoseIntegrator(private val maxGapMs: Long = 90_000) {

    private var prev: RadiaReading? = null

    @Volatile var sessionUsv: Double = 0.0
        private set
    @Volatile var eventUsv: Double = 0.0
        private set

    fun add(r: RadiaReading): Double {
        val p = prev
        prev = r
        if (p == null) return 0.0
        val dtMs = max(0L, min(r.at - p.at, maxGapMs))
        val inc = (p.doseUsvH + r.doseUsvH) / 2.0 * (dtMs / 3_600_000.0)
        sessionUsv += inc
        eventUsv += inc
        return inc
    }

    fun startEvent() { eventUsv = 0.0 }

    /** Break the integral after a NO DATA gap: no dose is added across it. */
    fun pause() { prev = null }

    /** Restore a persisted session total after a service restart. */
    fun restore(session: Double) {
        sessionUsv = session
        prev = null
    }

    fun resetSession() {
        sessionUsv = 0.0
        eventUsv = 0.0
        prev = null
    }
}
