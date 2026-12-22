package dev.venice.atakbridge.tactical

import android.graphics.Bitmap
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow

/** Latest rendered tactical map + bridge status, observed by MainActivity. */
object MapBus {
    private val _map = MutableStateFlow<Bitmap?>(null)
    val map = _map.asStateFlow()

    private val _status = MutableStateFlow("idle")
    val status = _status.asStateFlow()

    fun publishMap(b: Bitmap) { _map.value = b }
    fun publishStatus(s: String) { _status.value = s }
}
