package dev.venice.radiabridge.cmf

import java.nio.ByteBuffer
import java.nio.ByteOrder

object CmfPayloads {
    val POLL = byteArrayOf(0xA5.toByte())
    const val MUSIC_PLAYING = 2

    private fun fixed(text: String, size: Int): ByteArray {
        val raw = text.toByteArray(Charsets.UTF_8)
        val out = ByteArray(size)
        raw.copyInto(out, 0, 0, minOf(raw.size, size))
        return out
    }

    fun timeSync(epochSec: Long, offsetSec: Int): ByteArray =
        ByteBuffer.allocate(8).order(ByteOrder.BIG_ENDIAN)
            .putInt(epochSec.toInt()).putInt(offsetSec * 1000).array()

    fun notification(
        title: String,
        body: String,
        icon: Int = 0xFF,
        whenSec: Long = System.currentTimeMillis() / 1000,
    ): ByteArray {
        val t = title.toByteArray().take(20).toByteArray()
        val b = body.toByteArray().take(128).toByteArray()
        return ByteBuffer.allocate(2 + 4 + 1 + t.size + b.size).order(ByteOrder.BIG_ENDIAN)
            .put(icon.toByte()).put(0).putInt(whenSec.toInt()).put(t.size.toByte())
            .put(t).put(b).array()
    }

    fun music(track: String, artist: String, state: Int = MUSIC_PLAYING): ByteArray =
        byteArrayOf(state.toByte(), 8, 16) + fixed(track, 64) + fixed(artist, 64)

    /** 199-byte weather record; the city slot carries our text. */
    fun weather(city: String, tempC: Int = 20): ByteArray {
        fun t(c: Int) = ((c + 100) and 0xFF).toByte()
        val day = byteArrayOf(1, t(tempC), t(tempC - 3), t(tempC + 3)) + ByteArray(5)
        val out = ByteArray(199)
        for (d in 0 until 7) day.copyInto(out, d * 9)
        for (h in 0 until 24) { out[63 + h * 2] = 1; out[64 + h * 2] = t(tempC) }
        fixed(city, 32).copyInto(out, 111)
        return out
    }

    fun contacts(entries: List<Pair<String, String>>): ByteArray {
        val out = ByteArray(entries.take(20).size * 57)
        entries.take(20).forEachIndexed { i, (name, detail) ->
            fixed(name, 32).copyInto(out, i * 57)
            fixed(detail, 25).copyInto(out, i * 57 + 32)
        }
        return out
    }
}
