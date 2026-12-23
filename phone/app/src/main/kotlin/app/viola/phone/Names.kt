package app.viola.phone

/** Names for buttons that show only a drawing. */
object Names {
    private val FILLER = setOf("button", "btn", "icon", "ic", "iv", "ib", "img", "image", "imageview", "view", "bar", "action", "new", "id", "clickable")
    private val FRAME = Regex("container|layout|wrapper|frame|root|group|holder|parent|content|row|cell|item|touch|overlay|background|surface")

    /** "com.app:id/timeline_undo_button" -> "timeline undo"; "" for frames and for names that say nothing. */
    fun ofId(id: String?): String {
        val raw = id?.substringAfterLast('/')?.replace(Regex("([a-z])([A-Z])"), "$1_$2")?.lowercase() ?: return ""
        if (FRAME.containsMatchIn(raw)) return ""
        val words = raw.split(Regex("[^a-z]+")).filter { it.length > 1 && it !in FILLER }
        return if (words.isEmpty() || words.none { it.length >= 3 }) "" else words.takeLast(4).joinToString(" ")
    }
}
