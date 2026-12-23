package app.viola.phone

/** How far a slider has to go so that the app shows the number that is wanted. */
object Slide {
    private val NUMBER = Regex("^([+\\-\u2212\u2013]?)\\s?(\\d{1,4})\\s?%?$")

    /** The number an app writes beside its slider ("+25", "-10", "40%"), null when the text is something else. */
    fun number(text: String): Int? = NUMBER.find(text.trim())?.let { (if (it.groupValues[1] in listOf("", "+")) 1 else -1) * it.groupValues[2].toInt() }

    /** The slider's own value for `want`. It stands at `at` and the app shows `shown`; `before`: an earlier such pair, which tells the
     *  scale when a step of the slider isn't a step of the number. */
    fun aim(want: Float, at: Float, shown: Float, before: Pair<Float, Float>?, min: Float, max: Float): Float {
        val scale = if (before != null && kotlin.math.abs(shown - before.second) > .5f) (at - before.first) / (shown - before.second)
                    else if (max - min <= 2f) (max - min) / 100f else 1f
        return (at + (want - shown) * scale).coerceIn(min, max)
    }
}
