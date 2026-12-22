package dev.venice.atakbridge.cot

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.MulticastSocket

/**
 * Receives CoT XML datagrams (unicast or multicast) on [port] and hands parsed events to
 * [onBatch]. ATAK's Mesh SA default is multicast 239.2.3.1:6969.
 */
class CotReceiver(
    private val port: Int = 6969,
    private val multicast: String? = "239.2.3.1",
    private val defaultTtlMs: Long = 300_000L,
    private val onBatch: (List<CotEvent>) -> Unit,
) {
    private var socket: DatagramSocket? = null
    private var job: Job? = null

    fun start(scope: CoroutineScope) {
        if (job != null) return
        job = scope.launch(Dispatchers.IO) {
            try {
                val s: DatagramSocket = if (!multicast.isNullOrBlank()) {
                    MulticastSocket(null).apply {
                        reuseAddress = true
                        bind(InetSocketAddress(port))
                        joinGroup(InetSocketAddress(InetAddress.getByName(multicast), port))
                    }
                } else {
                    DatagramSocket(null).apply {
                        reuseAddress = true
                        bind(InetSocketAddress(port))
                    }
                }
                socket = s
                val buf = ByteArray(65535)
                while (isActive) {
                    val packet = DatagramPacket(buf, buf.size)
                    s.receive(packet)
                    val text = String(packet.data, packet.offset, packet.length, Charsets.UTF_8)
                    val events = CotParser.parse(text, defaultTtlMs)
                    if (events.isNotEmpty()) onBatch(events)
                }
            } catch (_: Exception) {
                // socket closed by stop(), or the port could not be bound
            }
        }
    }

    fun stop() {
        job?.cancel()
        job = null
        try {
            socket?.close()
        } catch (_: Exception) {
        }
        socket = null
    }
}
