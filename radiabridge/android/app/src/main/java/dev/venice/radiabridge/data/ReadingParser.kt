package dev.venice.radiabridge.data

object ReadingParser {
    private val DOSE = Regex(
        """([\d]+(?:[.,]\d+)?)\s*(nSv|uSv|\u00b5Sv|mSv|Sv|nR|uR|\u00b5R|mR|R)\s*/\s*h""",
        RegexOption.IGNORE_CASE,
    )
    private val RATE = Regex("""([\d]+(?:[.,]\d+)?)\s*(CPM|CPS)\b""", RegexOption.IGNORE_CASE)

    /** uSv/h per unit. 1 uR/h = 0.01 uSv/h. */
    private val DOSE_FACTOR = mapOf(
        "nsv" to 0.001, "usv" to 1.0, "\u00b5sv" to 1.0, "msv" to 1_000.0, "sv" to 1_000_000.0,
        "nr" to 0.00001, "ur" to 0.01, "\u00b5r" to 0.01, "mr" to 10.0, "r" to 10_000.0,
    )

    private fun num(s: String) = s.replace(",", ".").toDouble()

    fun parse(text: String): RadiaReading? {
        val d = DOSE.find(text) ?: return null
        val factor = DOSE_FACTOR[d.groupValues[2].lowercase()] ?: return null
        val cpm = RATE.find(text)?.let {
            val v = num(it.groupValues[1])
            if (it.groupValues[2].equals("CPS", true)) v * 60 else v
        } ?: 0.0
        return RadiaReading(num(d.groupValues[1]) * factor, cpm)
    }
}
