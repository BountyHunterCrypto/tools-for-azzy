package dev.venice.radiabridge

import android.app.Application
import android.app.NotificationChannel
import android.app.NotificationManager

class RadiaBridgeApp : Application() {
    override fun onCreate() {
        super.onCreate()
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(CHANNEL, "RadiaBridge", NotificationManager.IMPORTANCE_LOW)
        )
    }

    companion object { const val CHANNEL = "bridge" }
}
