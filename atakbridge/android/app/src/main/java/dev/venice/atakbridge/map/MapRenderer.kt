package dev.venice.atakbridge.map

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.Typeface
import dev.venice.atakbridge.cot.CotEvent
import dev.venice.atakbridge.cot.Kind
import dev.venice.atakbridge.geo.Geo
import dev.venice.atakbridge.tactical.Picture
import java.util.Locale
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.sin

/**
 * Phone-side 466x466 tactical map renderer using Android Canvas. Mirrors render_map()
 * in atakbridge.py: north-up, auto-fit range rings, self arrow, affiliation-coloured
 * contacts, waypoint/marker glyphs, selected-item line + ring, top/bottom info bars.
 */
object MapRenderer {
    const val SIZE = 466
    private val BG = Color.rgb(10, 14, 18)
    private val BAR = Color.rgb(16, 22, 28)
    private val GRID = Color.rgb(30, 46, 56)
    private val TEXT = Color.rgb(226, 238, 242)
    private val DIM = Color.rgb(128, 150, 162)
    private val SELF = Color.rgb(90, 225, 255)
    private val SELECTED = Color.WHITE

    private data class Pt(val e: CotEvent, val x: Double, val y: Double)

    private fun kindColor(k: Kind): Int = when (k) {
        Kind.FRIENDLY -> Color.rgb(90, 220, 120)
        Kind.HOSTILE -> Color.rgb(255, 90, 90)
        Kind.NEUTRAL -> Color.rgb(180, 190, 200)
        Kind.UNKNOWN, Kind.PENDING -> Color.rgb(255, 200, 70)
        Kind.WAYPOINT -> Color.rgb(255, 160, 60)
        Kind.MARKER -> Color.rgb(190, 130, 255)
        Kind.OTHER -> DIM
    }

    private fun niceStep(v: Double): Double {
        val steps = doubleArrayOf(
            10.0, 20.0, 25.0, 50.0, 100.0, 200.0, 250.0, 500.0, 1000.0, 2000.0,
            2500.0, 5000.0, 10000.0, 20000.0, 25000.0, 50000.0, 100000.0, 200000.0, 500000.0,
        )
        return steps.firstOrNull { it >= v } ?: 1_000_000.0
    }

    private fun diamond(cx: Float, cy: Float, r: Float): Path = Path().apply {
        moveTo(cx, cy - r)
        lineTo(cx + r, cy)
        lineTo(cx, cy + r)
        lineTo(cx - r, cy)
        close()
    }

    fun render(pic: Picture, now: Long, selectedUid: String?, active: Boolean): Bitmap {
        val bmp = Bitmap.createBitmap(SIZE, SIZE, Bitmap.Config.ARGB_8888)
        val c = Canvas(bmp)
        c.drawColor(BG)
        val cx = SIZE / 2f
        val cy = SIZE / 2f

        val s = pic.selfEvent()
        val contacts = pic.contacts(now)
        val wps = pic.waypoints(now)
        val items = contacts + wps
        val lat0 = s?.lat ?: items.firstOrNull()?.lat ?: 0.0
        val lon0 = s?.lon ?: items.firstOrNull()?.lon ?: 0.0

        val pts = items.map { e ->
            val p = Geo.project(e.lat, e.lon, lat0, lon0)
            Pt(e, p.first, p.second)
        }
        val extent = max(pts.maxOfOrNull { hypot(it.x, it.y) } ?: 100.0, 100.0)
        val viewM = max(150.0, extent * 1.18)
        val scale = (SIZE / 2.0 - 16.0) / viewM

        // range rings
        val thin = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE; strokeWidth = 1.5f; color = GRID
        }
        val step = niceStep(viewM / 2.4)
        var r = step
        while (r <= viewM * 1.02) {
            c.drawCircle(cx, cy, (r * scale).toFloat(), thin)
            r += step
        }

        // selected-item line from self
        val sel = pts.firstOrNull { it.e.uid == selectedUid }
        if (sel != null) {
            val line = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = DIM; strokeWidth = 1.5f }
            c.drawLine(cx, cy, (cx + sel.x * scale).toFloat(), (cy - sel.y * scale).toFloat(), line)
        }

        val label = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            textSize = 11f
            typeface = Typeface.create(Typeface.MONOSPACE, Typeface.BOLD)
        }
        val fill = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
        val stroke = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE; strokeWidth = 2f
        }
        val backing = Paint().apply { color = BG }
        val cross = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = BG; strokeWidth = 1.6f }

        for (p in pts) {
            val px = (cx + p.x * scale).toFloat().coerceIn(14f, SIZE - 15f)
            val py = (cy - p.y * scale).toFloat().coerceIn(36f, SIZE - 40f)
            val col = kindColor(p.e.kind)
            fill.color = col
            when (p.e.kind) {
                Kind.WAYPOINT -> {
                    c.drawPath(diamond(px, py, 8f), fill)
                    fill.color = BG
                    c.drawPath(diamond(px, py, 3.5f), fill)
                }
                Kind.MARKER -> {
                    c.drawRect(px - 6f, py - 6f, px + 6f, py + 6f, fill)
                    fill.color = BG
                    c.drawRect(px - 2.5f, py - 2.5f, px + 2.5f, py + 2.5f, fill)
                }
                Kind.HOSTILE -> {
                    c.drawPath(diamond(px, py, 8f), fill)
                    c.drawLine(px - 4f, py - 4f, px + 4f, py + 4f, cross)
                    c.drawLine(px - 4f, py + 4f, px + 4f, py - 4f, cross)
                }
                else -> {
                    c.drawCircle(px, py, 6f, fill)
                    fill.color = BG
                    c.drawCircle(px, py, 2.5f, fill)
                }
            }
            if (p.e.uid == selectedUid) {
                stroke.color = SELECTED
                c.drawCircle(px, py, 11f, stroke)
            }
            val text = Geo.short(p.e.label, 10).uppercase(Locale.US)
            label.color = col
            val tw = label.measureText(text)
            val lx = if (px < SIZE - 100) px + 11f else px - 11f - tw
            val ly = py.coerceIn(40f, SIZE - 44f)
            c.drawRect(lx - 2f, ly - 10f, lx + tw + 2f, ly + 3f, backing)
            c.drawText(text, lx, ly, label)
        }

        // self marker: triangle pointing along heading
        val hdg = s?.course ?: 0.0
        val th = Math.toRadians(hdg)
        fun pt(radius: Float, angle: Double): Pair<Float, Float> =
            (cx + radius * sin(angle)).toFloat() to (cy - radius * cos(angle)).toFloat()
        val tip = pt(14f, th)
        val left = pt(10f, th + Math.toRadians(140.0))
        val right = pt(10f, th + Math.toRadians(220.0))
        val tri = Path().apply {
            moveTo(tip.first, tip.second)
            lineTo(left.first, left.second)
            lineTo(right.first, right.second)
            close()
        }
        c.drawPath(tri, Paint(Paint.ANTI_ALIAS_FLAG).apply { color = SELF; style = Paint.Style.FILL })

        val ui = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            textSize = 11f
            typeface = Typeface.create(Typeface.MONOSPACE, Typeface.BOLD)
        }
        ui.color = SELF
        c.drawRect(cx + 8f, cy + 8f, cx + 34f, cy + 21f, backing)
        c.drawText("YOU", cx + 10f, cy + 19f, ui)

        // north arrow
        ui.color = DIM
        c.drawText("N", cx - 4f, 41f, ui)
        c.drawLine(cx, 44f, cx, 52f, thin)
        c.drawLine(cx, 44f, cx - 3f, 48f, thin)
        c.drawLine(cx, 44f, cx + 3f, 48f, thin)

        // top bar
        val bar = Paint().apply { color = BAR }
        c.drawRect(0f, 0f, SIZE.toFloat(), 22f, bar)
        ui.color = TEXT
        val leftText = if (s?.course != null) {
            String.format(Locale.US, "HDG %03d°%s", hdg.toInt().mod(360), Geo.compass(hdg))
        } else "HDG --"
        c.drawText(leftText, 8f, 16f, ui)
        val rightText = "${contacts.size} CTS ${wps.size} WP" + if (active) "  ACT" else ""
        ui.color = if (active) TEXT else DIM
        c.drawText(rightText, SIZE - 8f - ui.measureText(rightText), 16f, ui)

        // bottom bar
        c.drawRect(0f, SIZE - 22f, SIZE.toFloat(), SIZE.toFloat(), bar)
        val bottom: String = if (sel != null) {
            val (d, b) = pic.distBearing(sel.e, now)
            if (d != null && b != null) {
                var line = "${Geo.short(sel.e.label, 12)} ${Geo.fmtDist(d)} ${Geo.fmtBearing(b)}"
                val heading = s?.course
                if (heading != null) line += " REL ${Geo.fmtRel(Geo.relativeDeg(b, heading))}"
                line
            } else "${Geo.short(sel.e.label, 12)} (NO SELF POSITION)"
        } else if (contacts.isNotEmpty()) {
            val c0 = contacts[0]
            val (d, b) = pic.distBearing(c0, now)
            if (d != null && b != null) {
                "NEAR ${Geo.short(c0.label, 12)} ${Geo.fmtDist(d)} ${Geo.fmtBearing(b)}"
            } else "${contacts.size} CONTACTS"
        } else if (s != null) {
            String.format(Locale.US, "NO CONTACTS  %.4f %.4f", s.lat, s.lon)
        } else "NO ATAK DATA"
        ui.color = TEXT
        c.drawText(bottom, 8f, SIZE - 7f, ui)
        val rings = "R ${Geo.fmtDist(step)}"
        ui.color = DIM
        c.drawText(rings, SIZE - 8f - ui.measureText(rings), SIZE - 7f, ui)

        return bmp
    }
}
