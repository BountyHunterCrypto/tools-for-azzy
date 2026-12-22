package dev.venice.radiabridge.data

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow

/** Single shared sample. null = no valid reading. */
object ReadingBus {
    private val _latest = MutableStateFlow<RadiaReading?>(null)
    val latest = _latest.asStateFlow()

    fun publish(r: RadiaReading) { _latest.value = r }
}
