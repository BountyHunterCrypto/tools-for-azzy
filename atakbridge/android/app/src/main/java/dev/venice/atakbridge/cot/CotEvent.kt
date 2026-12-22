package dev.venice.atakbridge.cot

enum class Kind {
    FRIENDLY, HOSTILE, NEUTRAL, UNKNOWN, PENDING, WAYPOINT, MARKER, OTHER;

    val isContact: Boolean
        get() = this == FRIENDLY || this == HOSTILE || this == NEUTRAL || this == UNKNOWN || this == PENDING

    val isWaypoint: Boolean
        get() = this == WAYPOINT || this == MARKER
}

/** Map a CoT type string (e.g. "a-f-G-U-C", "b-m-p-w") to a display kind. */
fun classifyCot(type: String): Kind {
    val t = type.lowercase()
    return when {
        t.startsWith("a-f") -> Kind.FRIENDLY
        t.startsWith("a-h") -> Kind.HOSTILE
        t.startsWith("a-n") -> Kind.NEUTRAL
        t.startsWith("a-u") -> Kind.UNKNOWN
        t.startsWith("a-p") -> Kind.PENDING
        t.startsWith("b-m-p-w") -> Kind.WAYPOINT
        t.startsWith("b") -> Kind.MARKER
        else -> Kind.OTHER
    }
}

/** One parsed Cursor on Target event. `receivedAt` / `expiresAt` are elapsedRealtime ms. */
data class CotEvent(
    val uid: String,
    val type: String,
    val lat: Double,
    val lon: Double,
    val callsign: String = "",
    val course: Double? = null,
    val speed: Double? = null,
    val battery: Int? = null,
    val group: String = "",
    val role: String = "",
    val remarks: String = "",
    val ttlMs: Long = 300_000L,
    var receivedAt: Long = 0L,
    var expiresAt: Long = 0L,
) {
    val label: String get() = callsign.ifBlank { uid }
    val kind: Kind get() = classifyCot(type)
}
