package dev.venice.radiabridge.cmf

import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.security.MessageDigest
import java.util.zip.CRC32
import javax.crypto.Cipher
import javax.crypto.spec.IvParameterSpec
import javax.crypto.spec.SecretKeySpec

/**
 * F5 | chunkLen u16 | cmd1 u16 | count u16 | index u16 | cmd2 u16 | chunk
 * chunk = AES-128-CBC/PKCS7( piece || CRC32_LE(piece) ), fixed IV.
 */
object CmfFrame {
    private const val MAGIC = 0xF5
    private const val HEADER = 11
    private val IV = byteArrayOf(
        0x50, 0x51, 0x52, 0x53, 0x54, 0x55, 0x56, 0x57,
        0x60, 0x61, 0x62, 0x63, 0x64, 0x65, 0x66, 0x5A,
    )

    private fun crc(piece: ByteArray): ByteArray {
        val c = CRC32().apply { update(piece) }
        return ByteBuffer.allocate(4).order(ByteOrder.LITTLE_ENDIAN).putInt(c.value.toInt()).array()
    }

    private fun crypt(piece: ByteArray, key: ByteArray, encrypt: Boolean): ByteArray {
        val cipher = Cipher.getInstance("AES/CBC/PKCS5Padding")
        cipher.init(
            if (encrypt) Cipher.ENCRYPT_MODE else Cipher.DECRYPT_MODE,
            SecretKeySpec(key, "AES"),
            IvParameterSpec(IV),
        )
        return cipher.doFinal(piece)
    }

    private fun capacity(mtu: Int, encrypted: Boolean): Int {
        val maxWrite = mtu - 3
        return if (encrypted) ((maxWrite - HEADER) / 16) * 16 - 5 else maxWrite - HEADER - 6
    }

    fun encode(op: Op, payload: ByteArray, key: ByteArray?, mtu: Int = 247): List<ByteArray> {
        val encrypted = key != null
        val cap = capacity(mtu, encrypted).coerceAtLeast(1)
        val pieces = if (payload.isEmpty()) listOf(ByteArray(0))
        else payload.toList().chunked(cap).map { it.toByteArray() }

        return pieces.mapIndexed { i, piece ->
            val body = piece + crc(piece)
            val wire = if (encrypted) crypt(body, key!!, true) else body
            ByteBuffer.allocate(HEADER + wire.size).order(ByteOrder.BIG_ENDIAN)
                .put(MAGIC.toByte())
                .putShort(wire.size.toShort())
                .putShort(op.a.toShort())
                .putShort(pieces.size.toShort())
                .putShort((i + 1).toShort())
                .putShort(op.b.toShort())
                .put(wire)
                .array()
        }
    }

    fun decode(body: ByteArray, key: ByteArray?): ByteArray {
        val plain = if (key != null) crypt(body, key, false) else body
        return plain.copyOfRange(0, plain.size - 4)
    }

    fun sha256(vararg parts: ByteArray): ByteArray {
        val md = MessageDigest.getInstance("SHA-256")
        parts.forEach(md::update)
        return md.digest()
    }
}
