package dev.venice.atakbridge.geo

import java.util.Locale
import kotlin.math.abs
import kotlin.math.asin
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sin
import kotlin.math.sqrt

/** Geodesic helpers. Mirrors the geo functions in atakbridge.py. */
object Geo {
    const val EARTH_R = 6371008.8
    private val COMPASS = arrayOf(
        "N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
        "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW",
    )

    fun haversineM(lat1: Double, lon1: Double, lat2: Double, lon2: Double): Double {
        val p1 = Math.toRadians(lat1)
        val p2 = Math.toRadians(lat2)
        val dp = p2 - p1
        val dl = Math.toRadians(lon2 - lon1)
        val a = sin(dp / 2) * sin(dp / 2) + cos(p1) * cos(p2) * sin(dl / 2) * sin(dl / 2)
        return 2 * EARTH_R * asin(min(1.0, sqrt(a)))
    }

    fun bearingDeg(lat1: Double, lon1: Double, lat2: Double, lon2: Double): Double {
        val p1 = Math.toRadians(lat1)
        val p2 = Math.toRadians(lat2)
        val dl = Math.toRadians(lon2 - lon1)
        val y = sin(dl) * cos(p2)
        val x = cos(p1) * sin(p2) - sin(p1) * cos(p2) * cos(dl)
        return (Math.toDegrees(atan2(y, x)) + 360.0) % 360.0
    }

    fun compass(deg: Double): String {
        val norm = ((deg % 360.0) + 360.0) % 360.0
        return COMPASS[(((norm + 11.25) / 22.5).toInt()) % 16]
    }

    /** Signed angle from heading to bearing: negative = left, positive = right. */
    fun relativeDeg(bearing: Double, heading: Double): Double =
        (bearing - heading + 540.0) % 360.0 - 180.0

    fun fmtDist(m: Double): String =
        if (m < 1000.0) "${m.roundToInt()}m" else String.format(Locale.US, "%.1fkm", m / 1000.0)

    fun fmtBearing(deg: Double): String =
        String.format(Locale.US, "%03d°%s", deg.roundToInt().mod(360), compass(deg))

    fun fmtRel(rel: Double): String =
        String.format(Locale.US, "%s%03d°", if (rel < 0) "L" else "R", abs(rel.roundToInt()))

    /** Local equirectangular projection in metres: (east, north) from (lat0, lon0). */
    fun project(lat: Double, lon: Double, lat0: Double, lon0: Double): Pair<Double, Double> {
        val x = Math.toRadians(lon - lon0) * cos(Math.toRadians(lat0)) * EARTH_R
        val y = Math.toRadians(lat - lat0) * EARTH_R
        return x to y
    }

    /** Truncate to a UTF-8 byte budget without leaving a broken trailing code point. */
    fun clip(text: String, limit: Int): String {
        val raw = text.toByteArray(Charsets.UTF_8)
        if (raw.size <= limit) return text
        return String(raw, 0, limit, Charsets.UTF_8).trimEnd('\uFFFD')
    }

    fun short(text: String, limit: Int): String {
        val t = text.trim()
        return if (t.length <= limit) t else t.take(max(1, limit - 1)) + "…"
    }
}
