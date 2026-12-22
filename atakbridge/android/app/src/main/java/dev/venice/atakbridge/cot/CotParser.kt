package dev.venice.atakbridge.cot

import android.util.Xml
import org.xmlpull.v1.XmlPullParser
import java.io.StringReader
import java.time.Instant

/** Parses CoT XML (<event> ... </event>) into [CotEvent]s. Bad input yields an empty list. */
object CotParser {

    fun parse(xml: String, defaultTtlMs: Long = 300_000L): List<CotEvent> {
        val out = ArrayList<CotEvent>()
        try {
            val p = Xml.newPullParser()
            p.setFeature(XmlPullParser.FEATURE_PROCESS_NAMESPACES, false)
            p.setInput(StringReader(xml))

            var inEvent = false
            var uid = ""
            var type = ""
            var time = ""
            var stale = ""
            var lat: Double? = null
            var lon: Double? = null
            var callsign = ""
            var course: Double? = null
            var speed: Double? = null
            var battery: Int? = null
            var group = ""
            var role = ""
            var remarks = ""

            var ev = p.eventType
            while (ev != XmlPullParser.END_DOCUMENT) {
                val name = p.name
                when (ev) {
                    XmlPullParser.START_TAG -> when (name) {
                        "event" -> {
                            inEvent = true
                            uid = p.getAttributeValue(null, "uid") ?: ""
                            type = p.getAttributeValue(null, "type") ?: ""
                            time = p.getAttributeValue(null, "time") ?: ""
                            stale = p.getAttributeValue(null, "stale") ?: ""
                            lat = null; lon = null; callsign = ""; course = null; speed = null
                            battery = null; group = ""; role = ""; remarks = ""
                        }
                        "point" -> if (inEvent) {
                            lat = p.getAttributeValue(null, "lat")?.toDoubleOrNull()
                            lon = p.getAttributeValue(null, "lon")?.toDoubleOrNull()
                        }
                        "contact" -> if (inEvent) {
                            callsign = (p.getAttributeValue(null, "callsign") ?: "").trim()
                        }
                        "track" -> if (inEvent) {
                            course = p.getAttributeValue(null, "course")?.toDoubleOrNull()
                            speed = p.getAttributeValue(null, "speed")?.toDoubleOrNull()
                        }
                        "status" -> if (inEvent) {
                            battery = p.getAttributeValue(null, "battery")?.toDoubleOrNull()?.toInt()
                        }
                        "__group" -> if (inEvent) {
                            group = (p.getAttributeValue(null, "name") ?: "").trim()
                            role = (p.getAttributeValue(null, "role") ?: "").trim()
                        }
                        "remarks" -> if (inEvent) {
                            remarks = p.nextText().trim()
                        }
                    }

                    XmlPullParser.END_TAG -> if (name == "event" && inEvent) {
                        inEvent = false
                        if (uid.isNotEmpty() && type.isNotEmpty() && lat != null && lon != null) {
                            out.add(
                                CotEvent(
                                    uid = uid, type = type, lat = lat, lon = lon,
                                    callsign = callsign, course = course, speed = speed,
                                    battery = battery, group = group, role = role, remarks = remarks,
                                    ttlMs = ttlMs(time, stale, defaultTtlMs),
                                )
                            )
                        }
                    }
                }
                ev = p.next()
            }
        } catch (_: Exception) {
            // malformed datagram: keep whatever was parsed before the error
        }
        return out
    }

    private fun ttlMs(time: String, stale: String, defaultMs: Long): Long {
        return try {
            val t0 = Instant.parse(time).toEpochMilli()
            val t1 = Instant.parse(stale).toEpochMilli()
            if (t1 > t0) (t1 - t0).coerceIn(1_000L, 24 * 3600_000L) else defaultMs
        } catch (_: Exception) {
            defaultMs
        }
    }
}
