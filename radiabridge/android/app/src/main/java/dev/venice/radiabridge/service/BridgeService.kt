package dev.venice.radiabridge.service

import android.app.Notification
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.os.IBinder
import android.os.SystemClock
import androidx.core.app.NotificationCompat
import dev.venice.radiabridge.RadiaBridgeApp
import dev.venice.radiabridge.alarm.AlarmEngine
import dev.venice.radiabridge.alarm.AlarmSettings
import dev.venice.radiabridge.alarm.AlarmState
import dev.venice.radiabridge.cmf.CmfLink
import dev.venice.radiabridge.data.ReadingBus
import dev.venice.radiabridge.dose.DoseIntegrator
import dev.venice.radiabridge.ui.MainActivity
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

class BridgeService : Service() {

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private lateinit var link: CmfLink
    private val integ = DoseIntegrator()
    private val alarm = AlarmEngine(AlarmSettings())
    private val prefs by lazy { getSharedPreferences("bridge", MODE_PRIVATE) }
    private var active = false
    private var lastPushed: Pair<String, String>? = null

    override fun onCreate() {
        super.onCreate()
        integ.restore(Double.fromBits(prefs.getLong(KEY_SESSION, 0.0.toRawBits())))
        startForeground(1, buildNotification("idle"))
        link = CmfLink(this, scope).apply {
            onButton = ::onButton
            onState = { s ->
                updateNotification(s)
                if (s == "disconnected") reconnect()
            }
        }
        scope.launch { connectLoop() }
        scope.launch { sampleLoop() }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_ACK -> onButton(2)
            ACTION_RESET -> resetDose()
        }
        return START_STICKY
    }

    private fun resetDose() = scope.launch {
        integ.resetSession()
        persist()
        lastPushed = null
        updateNotification(if (alarm.state == AlarmState.ALARM) "ALARM" else "idle")
    }

    private fun persist() {
        prefs.edit().putLong(KEY_SESSION, integ.sessionUsv.toRawBits()).apply()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }

    private suspend fun connectLoop() {
        while (currentCoroutineContext().isActive) {
            if (link.connect()) return
            updateNotification("watch not found")
            delay(15_000)
        }
    }

    private fun reconnect() = scope.launch {
        delay(5_000)
        if (link.connect()) updateNotification("connected")
    }

    /** Watch media buttons: 1 = toggle fast mode, 2 = acknowledge. */
    private fun onButton(code: Int) = scope.launch {
        when (code) {
            1 -> {
                active = !active
                updateNotification(if (active) "monitoring" else "idle")
            }
            2 -> if (alarm.state == AlarmState.ALARM) {
                alarm.acknowledge()
                lastPushed = null
                link.showStatus("Radiation", "acknowledged")
            }
        }
    }

    private suspend fun sampleLoop() {
        while (currentCoroutineContext().isActive) {
            val r = ReadingBus.latest.value
            val now = SystemClock.elapsedRealtime()

            if (r == null || now - r.at > 90_000) {
                integ.pause()
                alarm.pause()
                push("NO DATA", "waiting for RadiaCode")
            } else {
                if (integ.add(r) > 0.0) persist()
                when (alarm.update(r, integ.sessionUsv)) {
                    AlarmEngine.Event.Trigger -> {
                        integ.startEvent()
                        link.alarmCard(
                            "RADIATION ALARM",
                            "%.2f uSv/h over %.2f".format(r.doseUsvH, alarm.cfg.rateUsvH),
                        )
                    }
                    AlarmEngine.Event.Clear -> link.alarmCard(
                        "Radiation normal", "%.2f uSv in event".format(integ.eventUsv),
                    )
                    null -> Unit
                }
                if (alarm.state == AlarmState.ALARM) {
                    push(
                        "%.2f uSv/h".format(r.doseUsvH),
                        "%s +%.2f uSv".format(alarm.elapsedText(now), integ.eventUsv),
                    )
                } else {
                    push(
                        "%.2f uSv/h".format(r.doseUsvH),
                        "%.0f CPM  D %.3f uSv".format(r.cpm, integ.sessionUsv),
                    )
                }
            }
            delay(
                when {
                    alarm.state == AlarmState.ALARM -> alarm.cfg.alarmMs
                    active -> alarm.cfg.activeMs
                    else -> alarm.cfg.idleMs
                }
            )
        }
    }

    private suspend fun push(track: String, artist: String) {
        if (lastPushed == track to artist) return
        lastPushed = track to artist
        link.showStatus(track, artist)
    }

    private fun buildNotification(text: String): Notification {
        val open = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE,
        )
        val ack = PendingIntent.getService(
            this, 1,
            Intent(this, BridgeService::class.java).setAction(ACTION_ACK),
            PendingIntent.FLAG_IMMUTABLE,
        )
        return NotificationCompat.Builder(this, RadiaBridgeApp.CHANNEL)
            .setSmallIcon(android.R.drawable.stat_notify_sync)
            .setContentTitle("RadiaBridge")
            .setContentText(text)
            .setOngoing(true)
            .setContentIntent(open)
            .addAction(0, "Acknowledge", ack)
            .build()
    }

    private fun updateNotification(text: String) =
        getSystemService(NotificationManager::class.java).notify(1, buildNotification(text))

    companion object {
        const val ACTION_ACK = "dev.venice.radiabridge.ACK"
        const val ACTION_RESET = "dev.venice.radiabridge.RESET"
        private const val KEY_SESSION = "sessionUsvBits"
    }
}
