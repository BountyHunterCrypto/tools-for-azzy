package dev.venice.atakbridge.tactical

import dev.venice.atakbridge.cot.Kind
import dev.venice.atakbridge.geo.Geo
import java.util.Locale

/**
 * Compact two-line watch cards + contacts roster. Mirrors card_overview / card_nav /
 * roster_rows in atakbridge.py so the phone and the Python bridge show the same text.
 */
object WatchText {
    const val ARRIVE_M = 25.0

    fun overview(pic: Picture, now: Long): Pair<String, String> {
        val s = pic.selfEvent()
        val contacts = pic.contacts(now)
        val wps = pic.waypoints(now)
        if (s == null && contacts.isEmpty() && wps.isEmpty()) {
            return "NO ATAK DATA" to "listening for CoT"
        }
        val hdg = s?.course?.let {
            String.format(Locale.US, "%03d°%s", it.toInt().mod(360), Geo.compass(it))
        } ?: "--"
        val line1 = "HDG $hdg  ${contacts.size} CTS ${wps.size} WP"
        val line2 = when {
            contacts.isNotEmpty() -> {
                val c = contacts[0]
                val (d, b) = pic.distBearing(c, now)
                if (d != null && b != null) {
                    "NEAR ${Geo.short(c.label, 10)} ${Geo.fmtDist(d)} ${Geo.fmtBearing(b)}"
                } else {
                    "NEAR ${Geo.short(c.label, 16)}"
                }
            }
            wps.isNotEmpty() -> {
                val w = wps[0]
                val (d, b) = pic.distBearing(w, now)
                if (d != null && b != null) {
                    "NEAR ${Geo.short(w.label, 10)} ${Geo.fmtDist(d)} ${Geo.fmtBearing(b)}"
                } else {
                    "NEAR ${Geo.short(w.label, 16)}"
                }
            }
            s != null -> String.format(Locale.US, "NO CONTACTS  %.4f %.4f", s.lat, s.lon)
            else -> "NO CONTACTS"
        }
        return Geo.clip(line1, 64) to Geo.clip(line2, 64)
    }

    fun nav(pic: Picture, now: Long, selectedUid: String?): Pair<String, String> {
        val e = pic.event(selectedUid) ?: return overview(pic, now)
        val s = pic.selfEvent()
        val (d, b) = pic.distBearing(e, now)
        val prefix = when (e.kind) {
            Kind.WAYPOINT -> "WP "
            Kind.MARKER -> "MK "
            Kind.HOSTILE -> "! "
            else -> ""
        }
        val line1 = "$prefix${Geo.short(e.label, 12)} " +
            "${if (d != null) Geo.fmtDist(d) else "--"} ${if (b != null) Geo.fmtBearing(b) else "--"}"
        if (d == null) return Geo.clip(line1, 64) to "NO SELF POSITION"

        val parts = ArrayList<String>()
        val heading = s?.course
        if (heading != null && b != null) parts.add("REL ${Geo.fmtRel(Geo.relativeDeg(b, heading))}")
        if (e.kind.isWaypoint) {
            parts.add("ARR ${Geo.fmtDist(ARRIVE_M)}")
        } else if (e.battery != null) {
            parts.add("BAT ${e.battery}%")
        }
        if (e.speed != null) parts.add(String.format(Locale.US, "%.1fm/s", e.speed))
        if (e.role.isNotBlank()) parts.add(Geo.short(e.role, 10))
        if (parts.isEmpty()) parts.add(e.kind.name)
        return Geo.clip(line1, 64) to Geo.clip(parts.joinToString("  "), 64)
    }

    fun card(pic: Picture, now: Long, screen: String, selectedUid: String?): Pair<String, String> =
        if (screen == "nav" && selectedUid != null) nav(pic, now, selectedUid)
        else overview(pic, now)

    /** Contacts screen payload: name (32 B) + detail (25 B), nearest first, max 20. */
    fun roster(pic: Picture, now: Long, limit: Int = 20): List<Pair<String, String>> {
        val rows = ArrayList<Pair<String, String>>()
        for (e in pic.contacts(now) + pic.waypoints(now)) {
            val (d, b) = pic.distBearing(e, now)
            val name = when (e.kind) {
                Kind.WAYPOINT -> "WP ${e.label}"
                Kind.MARKER -> "MK ${e.label}"
                Kind.HOSTILE -> "! ${e.label}"
                else -> e.label
            }
            val detail = if (d != null && b != null) "${Geo.fmtDist(d)} ${Geo.fmtBearing(b)}"
            else e.kind.name.take(3)
            rows.add(Geo.clip(name, 32) to Geo.clip(detail, 25))
            if (rows.size >= limit) break
        }
        return rows
    }
}
