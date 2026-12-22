package dev.venice.atakbridge.tactical

import android.os.SystemClock
import dev.venice.atakbridge.cot.CotEvent
import dev.venice.atakbridge.cot.Kind
import dev.venice.atakbridge.geo.Geo

/**
 * Simplified tactical picture built from CoT events. Mirrors Picture in atakbridge.py.
 * All public methods are synchronized: the UDP thread, the tick loop and button presses
 * all touch it.
 */
class Picture(
    private val selfUidCfg: String? = null,
    private val selfCallsignCfg: String? = null,
    private val staleMs: Long = 300_000L,
) {
    private val events = LinkedHashMap<String, CotEvent>()

    var selfId: String? = null
        private set

    @Synchronized
    fun ingest(e: CotEvent, now: Long = SystemClock.elapsedRealtime()) {
        e.receivedAt = now
        e.expiresAt = now + if (e.ttlMs > 0) e.ttlMs else staleMs
        events[e.uid] = e
        resolveSelf()
    }

    @Synchronized
    fun ingestAll(list: List<CotEvent>, now: Long = SystemClock.elapsedRealtime()) {
        for (e in list) ingest(e, now)
    }

    private fun resolveSelf() {
        val uidCfg = selfUidCfg
        if (uidCfg != null && events.containsKey(uidCfg)) {
            selfId = uidCfg
            return
        }
        val csCfg = selfCallsignCfg
        if (!csCfg.isNullOrBlank()) {
            val match = events.values.firstOrNull { it.callsign.equals(csCfg, ignoreCase = true) }
            if (match != null) {
                selfId = match.uid
                return
            }
        }
        if (selfId != null && events.containsKey(selfId)) return
        selfId = events.values.firstOrNull {
            it.kind == Kind.FRIENDLY && it.type.lowercase().startsWith("a-f-g")
        }?.uid
    }

    /** Remove expired events; returns them so the bridge can raise CONTACT LOST alerts. */
    @Synchronized
    fun prune(now: Long = SystemClock.elapsedRealtime()): List<CotEvent> {
        val lost = events.values.filter { it.expiresAt <= now }
        for (e in lost) events.remove(e.uid)
        if (selfId != null && !events.containsKey(selfId)) selfId = null
        resolveSelf()
        return lost
    }

    @Synchronized
    fun selfEvent(): CotEvent? = selfId?.let { events[it] }

    @Synchronized
    fun event(uid: String?): CotEvent? = if (uid == null) null else events[uid]

    @Synchronized
    fun heading(): Double? = selfEvent()?.course

    private fun distanceTo(e: CotEvent, s: CotEvent?): Double =
        if (s != null) Geo.haversineM(s.lat, s.lon, e.lat, e.lon) else 0.0

    @Synchronized
    fun contacts(now: Long = SystemClock.elapsedRealtime()): List<CotEvent> {
        val s = selfEvent()
        return events.values
            .filter { it.uid != selfId && it.kind.isContact && it.expiresAt > now }
            .sortedWith(compareBy<CotEvent> { distanceTo(it, s) }.thenBy { it.label.lowercase() })
    }

    @Synchronized
    fun waypoints(now: Long = SystemClock.elapsedRealtime()): List<CotEvent> {
        val s = selfEvent()
        return events.values
            .filter { it.uid != selfId && it.kind.isWaypoint && it.expiresAt > now }
            .sortedWith(compareBy<CotEvent> { distanceTo(it, s) }.thenBy { it.label.lowercase() })
    }

    @Synchronized
    fun selectable(now: Long = SystemClock.elapsedRealtime()): List<CotEvent> =
        contacts(now) + waypoints(now)

    @Synchronized
    fun distBearing(e: CotEvent?, now: Long = 0L): Pair<Double?, Double?> {
        val s = selfEvent()
        if (e == null || s == null || e.uid == selfId) return null to null
        return Geo.haversineM(s.lat, s.lon, e.lat, e.lon) to
            Geo.bearingDeg(s.lat, s.lon, e.lat, e.lon)
    }
}
