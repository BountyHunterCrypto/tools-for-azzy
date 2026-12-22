package dev.venice.atakbridge

import android.app.Application
import android.app.NotificationChannel
import android.app.NotificationManager

class AtakBridgeApp : Application() {
    override fun onCreate() {
        super.onCreate()
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(CHANNEL, "AtakBridge", NotificationManager.IMPORTANCE_LOW)
        )
    }

    companion object { const val CHANNEL = "bridge" }
}
