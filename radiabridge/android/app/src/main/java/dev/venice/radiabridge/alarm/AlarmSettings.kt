package dev.venice.radiabridge.alarm

data class AlarmSettings(
    val rateUsvH: Double = 0.50,
    val doseUsv: Double = 20.0,
    val dwellMs: Long = 3_000,
    val clearMs: Long = 20_000,
    val hysteresis: Double = 0.15,
    val latching: Boolean = true,
    val idleMs: Long = 30_000,
    val activeMs: Long = 2_000,
    val alarmMs: Long = 1_000,
)
