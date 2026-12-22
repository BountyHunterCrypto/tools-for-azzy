package dev.venice.radiabridge.data

import android.app.Notification
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification

/**
 * The RadiaCode app publishes live dose rate and CPM in its ongoing
 * notification. Read that text and nothing else.
 */
class RadiaNotificationListener : NotificationListenerService() {

    override fun onNotificationPosted(sbn: StatusBarNotification) {
        if (sbn.packageName != TARGET_PKG) return
        val text = extract(sbn.notification) ?: return
        ReadingParser.parse(text)?.let(ReadingBus::publish)
    }

    private fun extract(n: Notification): String? {
        val e = n.extras
        return listOfNotNull(
            e.getCharSequence(Notification.EXTRA_TITLE),
            e.getCharSequence(Notification.EXTRA_TEXT),
            e.getCharSequence(Notification.EXTRA_BIG_TEXT),
            e.getCharSequence(Notification.EXTRA_SUB_TEXT),
        ).joinToString(" ").takeIf { it.isNotBlank() }
    }

    companion object { const val TARGET_PKG = "com.almacode.radiacode" }
}
