package dev.venice.radiabridge.data

import android.os.SystemClock

/** Normalised sample. `at` is elapsedRealtime - monotonic. */
data class RadiaReading(
    val doseUsvH: Double,
    val cpm: Double,
    val at: Long = SystemClock.elapsedRealtime(),
)
