package dev.venice.atakbridge.cmf

import android.annotation.SuppressLint
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCallback
import android.bluetooth.BluetoothGattCharacteristic
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothProfile
import android.bluetooth.BluetoothStatusCodes
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanResult
import android.content.Context
import android.os.Build
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.TimeoutCancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeout
import kotlinx.coroutines.withTimeoutOrNull
import java.io.ByteArrayOutputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap

/**
 * Authenticated BLE session with one watch.
 * Nothing X must be disconnected: the watch serves a single phone session.
 */
@SuppressLint("MissingPermission")
class CmfLink(private val ctx: Context, private val scope: CoroutineScope) {

    var onButton: ((Int) -> Unit)? = null
    var onState: ((String) -> Unit)? = null

    private var gatt: BluetoothGatt? = null
    private var mtu = 247
    private var key: ByteArray? = null
    private val waiters = ConcurrentHashMap<Int, CompletableDeferred<ByteArray>>()
    private val buf = ByteArrayOutputStream()
    private val partial = mutableMapOf<Int, MutableList<ByteArray>>()
    private val prefs = ctx.getSharedPreferences("cmf", Context.MODE_PRIVATE)
    private var shellWaiter: CompletableDeferred<String>? = null
    private val shellBuf = StringBuilder()
    private val writeLock = Mutex()
    private var connectWaiter: CompletableDeferred<Boolean>? = null
    private var servicesWaiter: CompletableDeferred<Unit>? = null
    private var writeWaiter: CompletableDeferred<Unit>? = null

    private val service get() = gatt?.getService(CMD_SVC)

    suspend fun connect(): Boolean = withTimeoutOrNull(45_000) {
        val adapter = ctx.getSystemService(BluetoothManager::class.java).adapter
            ?: return@withTimeoutOrNull false
        val found = CompletableDeferred<BluetoothDevice?>()
        val scanner = adapter.bluetoothLeScanner
        val cb = object : ScanCallback() {
            override fun onScanResult(type: Int, result: ScanResult) {
                val name = result.scanRecord?.deviceName ?: result.device.name
                if (name?.startsWith("CMF Watch") == true) {
                    scanner.stopScan(this)
                    found.complete(result.device)
                }
            }
        }
        try {
            scanner.startScan(cb)
        } catch (_: SecurityException) {
            return@withTimeoutOrNull false
        }
        val device = (try {
            found.await()
        } finally {
            scanner.stopScan(cb)
        }) ?: return@withTimeoutOrNull false

        connectWaiter = CompletableDeferred()
        servicesWaiter = CompletableDeferred()
        val g = device.connectGatt(ctx, false, callback, BluetoothDevice.TRANSPORT_LE)
        gatt = g
        if (!(connectWaiter?.await() ?: false)) {
            g?.close(); gatt = null
            return@withTimeoutOrNull false
        }

        g?.requestMtu(247)
        delay(400)
        g?.discoverServices()
        withTimeoutOrNull(6_000) { servicesWaiter?.await() }

        g?.getService(SHELL_SVC)?.getCharacteristic(SHELL_NOTIFY)
            ?.let { g?.setCharacteristicNotification(it, true) }
        service?.getCharacteristic(CMD_NOTIFY)
            ?.let { g?.setCharacteristicNotification(it, true) }

        val stored = prefs.getString("authkey", null)?.hexToBytes()
        if (stored == null) {
            pair()
        } else {
            try {
                authenticate(stored)
            } catch (_: TimeoutCancellationException) {
                // Stored key rejected (watch reset?): forget it and pair again.
                prefs.edit().remove("authkey").apply()
                pair()
            }
        }
        true
    } ?: false

    suspend fun disconnect() = withContext(NonCancellable) {
        gatt?.close(); gatt = null; key = null
    }

    private suspend fun shell(cmd: String): String = withTimeout(6_000) {
        val d = CompletableDeferred<String>()
        shellWaiter = d
        write(SHELL_WRITE, "AT $cmd\r\n".toByteArray())
        d.await()
    }

    private suspend fun pair() {
        onState?.invoke("pairing")
        val secret = Regex("GETSECRET:([0-9A-Fa-f]{32})")
            .find(shell("GETSECRET"))?.groupValues?.get(1)?.hexToBytes()
            ?: throw IllegalStateException("GETSECRET failed")

        val rnd1 = ByteArray(16).also { java.security.SecureRandom().nextBytes(it) }
        val reply = request(
            CmfOps.AUTH_PAIR_REQ, rnd1 + CmfCrypto.sign(rnd1, secret),
            CmfOps.AUTH_PAIR_REPLY, CmfOps.AUTH_FAILED, plain = true, timeout = 10_000,
        )
        val rnd2 = reply.copyOfRange(0, 16)
        require(reply.copyOfRange(16, 48).contentEquals(CmfCrypto.sign(rnd2, secret))) {
            "bad watch signature"
        }
        val ak = CmfCrypto.authKey(rnd1, rnd2, secret)
        prefs.edit().putString("authkey", ak.toHex()).apply()
        onState?.invoke("accept on watch")
        authenticate(ak, helloTimeout = 60_000)
    }

    private suspend fun authenticate(ak: ByteArray, helloTimeout: Long = 8_000) {
        key = ak
        request(
            CmfOps.AUTH_PHONE_NAME, byteArrayOf(0xA5.toByte()) + "CMF Watch 3 Pro".toByteArray(),
            CmfOps.AUTH_WATCH_MAC, CmfOps.AUTH_FAILED, timeout = helloTimeout,
        )
        val nonce = request(
            CmfOps.AUTH_NONCE_REQ, CmfPayloads.POLL,
            CmfOps.AUTH_NONCE_REPLY, CmfOps.AUTH_FAILED,
        )
        key = CmfCrypto.sessionKey(nonce, ak)
        request(
            CmfOps.AUTH_CONFIRM_REQ, CmfPayloads.POLL,
            CmfOps.AUTH_CONFIRM_REPLY, CmfOps.AUTH_FAILED,
        )
        val offset = java.util.TimeZone.getDefault().getOffset(System.currentTimeMillis()) / 1000
        send(CmfOps.TIME, CmfPayloads.timeSync(System.currentTimeMillis() / 1000, offset))
        onState?.invoke("connected")
    }

    /** Serialised GATT write: waits for onCharacteristicWrite before the next frame. */
    private suspend fun write(char: UUID, data: ByteArray) = writeLock.withLock {
        val g = gatt ?: return@withLock
        val c = (if (char == SHELL_WRITE) g.getService(SHELL_SVC) else g.getService(CMD_SVC))
            ?.getCharacteristic(char) ?: return@withLock
        val done = CompletableDeferred<Unit>()
        writeWaiter = done
        val ok = if (Build.VERSION.SDK_INT >= 33) {
            g.writeCharacteristic(c, data, BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT) ==
                BluetoothStatusCodes.SUCCESS
        } else {
            @Suppress("DEPRECATION")
            run {
                c.writeType = BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT
                c.value = data
                g.writeCharacteristic(c)
            }
        }
        if (!ok) {
            writeWaiter = null
            return@withLock
        }
        withTimeoutOrNull(2_000) { done.await() }
        writeWaiter = null
        delay(12)
    }

    private suspend fun send(op: Op, payload: ByteArray) {
        for (frame in CmfFrame.encode(op, payload, key, mtu)) write(CMD_WRITE, frame)
    }

    private suspend fun request(
        op: Op, payload: ByteArray, vararg replies: Op,
        plain: Boolean = false, timeout: Long = 8_000,
    ): ByteArray {
        val keys = replies.map { it.key }
        val d = CompletableDeferred<ByteArray>()
        keys.forEach { waiters[it] = d }
        val saved = key
        if (plain) key = null
        for (frame in CmfFrame.encode(op, payload, key, mtu)) write(CMD_WRITE, frame)
        key = saved
        try {
            return withTimeout(timeout) { d.await() }
        } finally {
            keys.forEach { waiters.remove(it) }
        }
    }

    suspend fun showStatus(track: String, artist: String) =
        send(CmfOps.MUSIC_SET, CmfPayloads.music(track, artist))

    /** Notification card only (no vibration). */
    suspend fun notify(title: String, body: String) =
        send(CmfOps.NOTIFY, CmfPayloads.notification(title, body))

    /** Notification card + FIND_WATCH vibration. */
    suspend fun alarmCard(title: String, body: String) {
        notify(title, body)
        send(CmfOps.FIND_WATCH, byteArrayOf(1))
    }

    suspend fun buzz() = send(CmfOps.FIND_WATCH, byteArrayOf(1))

    suspend fun setWeather(city: String) = send(CmfOps.WEATHER_SET, CmfPayloads.weather(city))

    suspend fun setLog(rows: List<Pair<String, String>>) =
        send(CmfOps.CONTACTS_SET, CmfPayloads.contacts(rows))

    private val callback = object : BluetoothGattCallback() {
        override fun onConnectionStateChange(g: BluetoothGatt, status: Int, newState: Int) {
            if (newState == BluetoothProfile.STATE_CONNECTED) {
                connectWaiter?.complete(true)
            } else if (newState == BluetoothProfile.STATE_DISCONNECTED) {
                connectWaiter?.complete(false)
                servicesWaiter?.complete(Unit)
                val wasCurrent = gatt === g
                if (wasCurrent) { gatt = null; key = null }
                g.close()
                if (wasCurrent) onState?.invoke("disconnected")
            }
        }

        override fun onServicesDiscovered(g: BluetoothGatt, status: Int) {
            servicesWaiter?.complete(Unit)
        }

        override fun onMtuChanged(g: BluetoothGatt, mtuValue: Int, status: Int) { mtu = mtuValue }

        override fun onCharacteristicWrite(
            g: BluetoothGatt, c: BluetoothGattCharacteristic, status: Int,
        ) {
            writeWaiter?.complete(Unit); writeWaiter = null
        }

        override fun onCharacteristicChanged(
            g: BluetoothGatt, c: BluetoothGattCharacteristic, value: ByteArray,
        ) = onNotify(c.uuid, value)

        @Deprecated("pre-33")
        override fun onCharacteristicChanged(g: BluetoothGatt, c: BluetoothGattCharacteristic) {
            c.value?.let { onNotify(c.uuid, it) }
        }
    }

    private fun onNotify(char: UUID, data: ByteArray) {
        if (char == SHELL_NOTIFY) {
            shellBuf.append(String(data))
            val s = shellBuf.toString()
            if (s.trimEnd().endsWith("OK") || s.contains("ERROR")) {
                shellWaiter?.complete(s.trim()); shellWaiter = null; shellBuf.clear()
            }
            return
        }
        if (char != CMD_NOTIFY) return
        buf.write(data)
        drain()
    }

    private fun drain() {
        var bytes = buf.toByteArray()
        while (bytes.size >= 11) {
            if (bytes[0] != 0xF5.toByte()) {
                bytes = bytes.copyOfRange(1, bytes.size); continue
            }
            val h = ByteBuffer.wrap(bytes).order(ByteOrder.BIG_ENDIAN)
            val len = h.getShort(1).toInt() and 0xFFFF
            if (bytes.size < 11 + len) break
            val op = Op(h.getShort(3).toInt() and 0xFFFF, h.getShort(9).toInt() and 0xFFFF)
            val count = h.getShort(5).toInt() and 0xFFFF
            val idx = h.getShort(7).toInt() and 0xFFFF
            val body = bytes.copyOfRange(11, 11 + len)
            bytes = bytes.copyOfRange(11 + len, bytes.size)
            val piece = try {
                CmfFrame.decode(body, if (op == CmfOps.AUTH_PAIR_REPLY) null else key)
            } catch (_: Exception) { continue }

            if (count <= 1) { deliver(op, piece); continue }
            val list = partial.getOrPut(op.key) { mutableListOf() }
            if (idx == 1) list.clear()
            list += piece
            if (idx == count) {
                deliver(op, list.reduce { x, y -> x + y }); partial.remove(op.key)
            }
        }
        buf.reset(); buf.write(bytes)
    }

    private fun deliver(op: Op, payload: ByteArray) {
        waiters[op.key]?.complete(payload)
        if (op == CmfOps.MUSIC_BUTTON && payload.isNotEmpty()) onButton?.invoke(payload[0].toInt())
    }

    companion object {
        private val CMD_SVC: UUID = UUID.fromString("0000fff0-0000-1000-8000-00805f9b34fb")
        private val CMD_WRITE: UUID = UUID.fromString("0000fff2-0000-1000-8000-00805f9b34fb")
        private val CMD_NOTIFY: UUID = UUID.fromString("0000fff1-0000-1000-8000-00805f9b34fb")
        private val SHELL_SVC: UUID = UUID.fromString("77d4e67c-2fe2-2334-0d35-9ccd078f529c")
        private val SHELL_WRITE: UUID = UUID.fromString("77d4ff01-2fe2-2334-0d35-9ccd078f529c")
        private val SHELL_NOTIFY: UUID = UUID.fromString("77d4ff02-2fe2-2334-0d35-9ccd078f529c")

        fun ByteArray.toHex() = joinToString("") { "%02x".format(it) }
        fun String.hexToBytes() = chunked(2).map { it.toInt(16).toByte() }.toByteArray()
    }
}
