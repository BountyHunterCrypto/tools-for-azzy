package dev.venice.atakbridge.service

import android.app.Notification
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.net.wifi.WifiManager
import android.os.IBinder
import android.os.SystemClock
import androidx.core.app.NotificationCompat
import dev.venice.atakbridge.AtakBridgeApp
import dev.venice.atakbridge.cmf.CmfLink
import dev.venice.atakbridge.cot.CotEvent
import dev.venice.atakbridge.cot.CotReceiver
import dev.venice.atakbridge.cot.Kind
import dev.venice.atakbridge.geo.Geo
import dev.venice.atakbridge.map.MapRenderer
import dev.venice.atakbridge.tactical.MapBus
import dev.venice.atakbridge.tactical.Picture
import dev.venice.atakbridge.tactical.WatchText
import dev.venice.atakbridge.ui.MainActivity
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withTimeoutOrNull

/**
 * Foreground service that owns everything:
 *   UDP CoT listener -> Picture -> watch cards/roster/alerts -> CMF BLE link
 *   Picture -> MapRenderer -> MapBus (preview in MainActivity)
 */
class BridgeService : Service() {

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private lateinit var link: CmfLink
    private val picture = Picture(selfCallsignCfg = SELF_CALLSIGN, staleMs = STALE_MS)
    private val incoming = Channel<List<CotEvent>>(Channel.UNLIMITED)
    private val tickLock = Mutex()
    private var receiver: CotReceiver? = null
    private var multicastLock: WifiManager.MulticastLock? = null
    private var selectedUid: String? = null
    private var screen = "overview"
    private var active = false
    private var lastPush: Pair<String, String>? = null
    private var lastRoster: List<Pair<String, String>>? = null
    private var primed = false
    private val arrived = HashSet<String>()
    private val alertedAt = HashMap<String, Long>()

    override fun onCreate() {
        super.onCreate()
        startForeground(1, buildNotification("idle"))
        MapBus.publishStatus("starting")
        link = CmfLink(this, scope).apply {
            onButton = ::onButton
            onState = { s ->
                updateNotification(s)
                MapBus.publishStatus(s)
                if (s == "disconnected") reconnect()
            }
        }
        scope.launch { connectLoop() }
        scope.launch { sampleLoop() }
        startReceiver()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onDestroy() {
        receiver?.stop()
        receiver = null
        try {
            multicastLock?.release()
        } catch (_: Exception) {
        }
        multicastLock = null
        scope.cancel()
        MapBus.publishStatus("stopped")
        super.onDestroy()
    }

    private fun startReceiver() {
        try {
            val wifi = applicationContext.getSystemService(Context.WIFI_SERVICE) as? WifiManager
            multicastLock = wifi?.createMulticastLock("atakbridge")?.apply {
                setReferenceCounted(false)
                acquire()
            }
        } catch (_: Exception) {
        }
        val r = CotReceiver(port = COT_PORT, multicast = COT_MULTICAST, defaultTtlMs = STALE_MS) { events ->
            incoming.trySend(events)
        }
        r.start(scope)
        receiver = r
    }

    private suspend fun connectLoop() {
        while (currentCoroutineContext().isActive) {
            if (link.connect()) return
            updateNotification("watch not found")
            MapBus.publishStatus("watch not found")
            delay(15_000)
        }
    }

    private fun reconnect() = scope.launch {
        delay(5_000)
        if (link.connect()) {
            updateNotification("connected")
            MapBus.publishStatus("connected")
        }
    }

    /** Watch media buttons: 1 = select next (nav), 2 = screen, 3 = active, 4 = back. */
    private fun onButton(code: Int) = scope.launch {
        when (code) {
            BTN_SELECT -> {
                val items = picture.selectable(SystemClock.elapsedRealtime())
                if (items.isNotEmpty()) {
                    val ids = items.map { it.uid }
                    val cur = ids.indexOf(selectedUid)
                    selectedUid = ids[(cur + 1) % ids.size]
                }
                screen = "nav"
            }
            BTN_SCREEN -> screen = if (screen == "nav") "overview" else "nav"
            BTN_ACTIVE -> active = !active
            BTN_BACK -> {
                screen = "overview"
                selectedUid = null
            }
            else -> return@launch
        }
        lastPush = null
        tick(emptyList())
    }

    private fun interval(): Long = if (active) ACTIVE_MS else IDLE_MS

    private suspend fun sampleLoop() {
        while (currentCoroutineContext().isActive) {
            val events = withTimeoutOrNull(interval()) { incoming.receive() }
            tick(events ?: emptyList())
        }
    }

    private suspend fun tick(events: List<CotEvent>) = tickLock.withLock {
        val now = SystemClock.elapsedRealtime()
        picture.ingestAll(events, now)
        val lost = picture.prune(now)
        val ids = picture.selectable(now).map { it.uid }
        if (selectedUid == null || selectedUid !in ids) selectedUid = ids.firstOrNull()

        if (primed) alerts(now, lost)
        if (events.isNotEmpty() || picture.selfEvent() != null || selectedUid != null) primed = true

        val (track, artist) = WatchText.card(picture, now, screen, selectedUid)
        push(track, artist)

        val rows = WatchText.roster(picture, now)
        if (rows.isNotEmpty() && rows != lastRoster) {
            lastRoster = rows
            link.setLog(rows)
        }

        MapBus.publishMap(MapRenderer.render(picture, now, selectedUid, active))
        val state = when {
            !primed -> "waiting for CoT"
            active -> "monitoring"
            else -> "idle"
        }
        updateNotification(state)
        MapBus.publishStatus(state)
    }

    private suspend fun push(track: String, artist: String) {
        if (lastPush == (track to artist)) return
        lastPush = track to artist
        link.showStatus(track, artist)
    }

    private suspend fun alerts(now: Long, lost: List<CotEvent>) {
        for (c in picture.contacts(now)) {
            if (c.kind != Kind.HOSTILE) continue
            val (d, b) = picture.distBearing(c, now)
            if (d == null || b == null || d > ALERT_M) continue
            val last = alertedAt[c.uid]
            if (last != null && now - last < ALERT_COOLDOWN_MS) continue
            alertedAt[c.uid] = now
            link.alarmCard("HOSTILE NEAR", "${Geo.short(c.label, 14)} ${Geo.fmtDist(d)} ${Geo.fmtBearing(b)}")
        }
        for (w in picture.waypoints(now)) {
            if (w.kind != Kind.WAYPOINT || w.uid in arrived) continue
            val (d, b) = picture.distBearing(w, now)
            if (d != null && b != null && d <= ARRIVE_M) {
                arrived.add(w.uid)
                link.alarmCard("ARRIVED", "${Geo.short(w.label, 14)} ${Geo.fmtDist(d)} ${Geo.fmtBearing(b)}")
            }
        }
        val s = picture.selfEvent()
        for (e in lost) {
            if (!e.kind.isContact || e.uid == picture.selfId) continue
            val body = if (s != null) {
                val d = Geo.haversineM(s.lat, s.lon, e.lat, e.lon)
                val b = Geo.bearingDeg(s.lat, s.lon, e.lat, e.lon)
                "${Geo.short(e.label, 12)} last ${Geo.fmtDist(d)} ${Geo.fmtBearing(b)}"
            } else Geo.short(e.label, 24)
            link.notify("CONTACT LOST", body)
        }
    }

    private fun buildNotification(text: String): Notification {
        val open = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE,
        )
        return NotificationCompat.Builder(this, AtakBridgeApp.CHANNEL)
            .setSmallIcon(android.R.drawable.stat_notify_sync)
            .setContentTitle("AtakBridge")
            .setContentText(text)
            .setOngoing(true)
            .setContentIntent(open)
            .build()
    }

    private fun updateNotification(text: String) =
        getSystemService(NotificationManager::class.java).notify(1, buildNotification(text))

    companion object {
        /** Set to your ATAK callsign (e.g. "ALPHA-1"). Blank = first friendly ground unit is you. */
        private const val SELF_CALLSIGN = ""
        private const val COT_PORT = 6969
        private const val COT_MULTICAST = "239.2.3.1"
        private const val STALE_MS = 300_000L
        private const val IDLE_MS = 30_000L
        private const val ACTIVE_MS = 2_000L
        private const val ALERT_M = 300.0
        private const val ARRIVE_M = 25.0
        private const val ALERT_COOLDOWN_MS = 300_000L
        private const val BTN_SELECT = 1
        private const val BTN_SCREEN = 2
        private const val BTN_ACTIVE = 3
        private const val BTN_BACK = 4
    }
}
