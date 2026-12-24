package app.viola.phone

/** Which buttons do something final: send, post, delete, install, order. No Android in here, so the rules can be tested. The words
 *  are in Words.kt; agent/risk.py has the same rule for names, and agent/tests_risk.json is checked against both. */
object Risk {
    private const val SHORT = 6   // a button's name is short; more words are a sentence, a headline or a message
    private const val LONG = 10

    /** What is known about the thing that would be pressed. */
    data class Button(
        val names: List<String>,                  // its text, its description, its tooltip: each on its own
        val inside: List<String> = emptyList(),   // the words in the part that really reacts, when that is a larger frame
        val id: String = "",                      // the name its maker gave it
        val kind: String = "button",              // button, choice (switch, tick box), field
        val sure: Boolean = false,                // it is a real button, not a row of a list
        val drawing: Boolean = false,             // it shows no words, only a description
        val beside: Boolean = false,              // right next to a box with text in it
        val held: Boolean = false,                // it would be held down, not tapped
    )

    /** What stands round it. */
    data class Around(
        val texts: List<String> = emptyList(),    // what can only be read
        val buttons: List<String> = emptyList(),  // the names of the other buttons
        val written: Boolean = false,             // a box with text in it, that is no search box
        val caption: Boolean = false,             // a box for the words of a post
        val editor: Boolean = false,              // a photo or video editor: "Confirm" ends a small edit there
    )

    /** The name to ask about, or null when this may be pressed without a question. */
    fun need(b: Button, a: Around): String? {
        if (b.kind == "field") return null
        val names = b.names.filter { words(it).isNotEmpty() }
        val soft = !a.editor
        if (b.kind == "choice") return names.firstOrNull { consent(it) }  // "Delete after 30 days" only chooses
        // A row of a chat or a list has a name, a text and a time in it: those are what somebody wrote, not what the row does.
        val inside = b.inside.filter { words(it).isNotEmpty() }  // not the "\u00D7" beside it
        val own = names + if (inside.size in 1..2) inside.take(1) else emptyList()
        for (n in own) {
            if (final(n, soft, b.sure) || a.written && final(n, soft, b.sure, "box") || a.caption && words(n) == listOf("share")) return n
            if (b.held && has("voice", words(n))) return n
        }
        if (b.drawing) names.firstOrNull { words(it).let { w -> w == listOf("trash") || w == listOf("bin") } }?.let { return it }
        if (own.any { words(it) == listOf("your", "story") } && a.buttons.any { words(it) == listOf("close", "friends") }) return own.first()
        val told = names.isNotEmpty() || inside.isNotEmpty()
        if (!told && finalId(b.id)) return Names.ofId(b.id).ifEmpty { "a button without a name" }
        if (!told && b.beside && Names.ofId(b.id).isEmpty()) return "the button beside your text"
        val label = own.firstOrNull() ?: ""
        if (label.isNotEmpty() && wayOut(label)) return null
        val asks = a.texts.any { question(it) }
        val noReturn = a.texts.any { has("final", words(it)) }
        val yes = label.isEmpty() && Names.ofId(b.id).isEmpty() || words(label).let { w -> w.isNotEmpty() && w.all { it in Words.set("affirm") } }
        if ((asks || noReturn) && yes || noReturn && a.buttons.size <= 6) return label.ifEmpty { "a button without a name" }
        return null
    }

    /** Lower-case words: letters, marks and digits. "Don't" is "dont" and "&" counts as one. No regular expression: Android and the
     *  tests' Java don't agree on what a letter is in one. */
    fun words(text: String): List<String> {
        val out = ArrayList<String>(); val now = StringBuilder()
        fun end() { if (now.isNotEmpty()) { out += now.toString(); now.setLength(0) } }
        var i = 0; val s = text.take(400).lowercase(java.util.Locale.ROOT)
        while (i < s.length) {
            val c = s.codePointAt(i); i += Character.charCount(c)
            when (Character.getType(c).toByte()) {
                Character.UPPERCASE_LETTER, Character.LOWERCASE_LETTER, Character.TITLECASE_LETTER, Character.MODIFIER_LETTER, Character.OTHER_LETTER,
                Character.NON_SPACING_MARK, Character.ENCLOSING_MARK, Character.COMBINING_SPACING_MARK,
                Character.DECIMAL_DIGIT_NUMBER, Character.LETTER_NUMBER, Character.OTHER_NUMBER -> now.appendCodePoint(c)
                else -> if (c != '\''.code && c != 0x2019 && c != 0x200C && c != 0x200D) { end(); if (c == '&'.code) out += "&" }
            }
        }
        end()
        return out
    }

    /** Is one of this list's phrases in these words? first: only at their beginning. */
    fun has(name: String, w: List<String>, first: Boolean = false): Boolean = Words.list(name).any { p ->
        (0..(if (first) minOf(0, w.size - p.size) else w.size - p.size)).any { i -> w.subList(i, i + p.size) == p }
    }

    /** Is this the name of a button that does something final? */
    fun final(label: String, soft: Boolean = true, long: Boolean = false, extra: String = ""): Boolean {
        val w = words(label)
        if (w.isEmpty() || w.size > (if (long) LONG else SHORT)) return false
        val harmless = w[0] in Words.set("before")
        if (has("phrase", w, harmless) || extra.isNotEmpty() && !harmless && has(extra, w, true)) return true
        if (harmless) return false
        for ((i, x) in w.withIndex()) {
            if (x !in Words.set("do") && !(soft && x in Words.set("soft"))) continue
            val after = w.getOrElse(i + 1) { "" }; val noun = x in Words.set("noun")
            if (after in Words.set("after") || noun && after.isNotEmpty() && after.all { it.isDigit() }) continue
            if (i == 0 || w[i - 1] in Words.set("link") || i == w.size - 1 && !noun) return true
        }
        return false
    }

    /** The same for what the AI says stands at a place it only sees in a picture: "the red trash can icon", "send arrow". */
    fun claims(what: String, soft: Boolean = true): Boolean {
        val w = words(what).filter { it !in Words.set("filler") }
        return final(w.joinToString(" "), soft, true) || w.isNotEmpty() && w[0] !in Words.set("before") && w.size <= SHORT && has("drawn", w)
    }

    /** Is this box for searching or for a web address? Judged by what the app calls it, never by what is written in it. */
    fun searches(names: List<String>): Boolean {
        val all = names.map { n -> words(n.substringAfterLast('/').replace('_', ' ').replace('.', ' ')) }.filter { it.isNotEmpty() }
        return all.any { it[0] == "search" || it[0] == "find" } || all.any { has("search", it) } && all.none { has("message", it) }
    }

    /** Mail and message apps, where a sideways swipe over a line can delete or archive it. */
    fun swipes(pkg: String) = pkg in Words.set("swipes")

    fun editor(pkg: String) = pkg in Words.set("editors")

    /** Does the app's own code name say it? "row_composer_button_send" does, "post_image" doesn't. */
    fun finalId(id: String): Boolean {
        val parts = words(id.substringAfterLast('/').replace(Regex("([a-z])([A-Z])"), "$1 $2").replace('_', ' ').replace('.', ' ').replace('-', ' '))
        val core = parts.filter { it !in Words.set("id_button") }
        val bare = core.filter { it !in Words.set("id_frame") }
        if (bare.isEmpty() || parts.size > 8 || bare[0] in Words.set("before")) return false
        fun does(x: String) = x in Words.set("do") || x in Words.set("id_do")
        if (does(bare.last()) && bare.last() !in Words.set("noun")) return true     // "row_composer_button_send"
        if (bare.any { it in Words.set("id_other") }) return false
        if (core.size == 1 && core.size < parts.size && does(core[0])) return true  // "post_button"
        return does(bare[0]) && bare[0] !in Words.set("noun") && bare.size <= 3
    }

    /** "Delete this chat?", "Are you sure you want to send this to 5 people?" */
    fun question(text: String): Boolean {
        if ('?' !in text && '\uFF1F' !in text) return false
        val w = words(text)
        if (w.size > 60 || w.isEmpty() || w[0] in setOf("how", "what", "why", "where", "when", "who", "which")) return false
        return has("phrase", w) || w.indices.any { i -> w[i] in Words.set("do") && (i == 0 || w[i - 1] in Words.set("link") || w[i] !in Words.set("noun")) }
    }

    private fun consent(label: String) = words(label).let { w -> w.size <= LONG && w.take(3).any { it in setOf("accept", "agree", "allow", "consent") } && w[0] !in Words.set("before") }

    private fun wayOut(label: String) = words(label).let { it.isNotEmpty() && it[0] in Words.set("before") || has("way_out", it, true) }

    /** Is this box for a password, a code or a card? Judged by what the app calls it: "my OTP is late" in a chat box makes it no code box. */
    fun private(names: List<String>): Boolean = names.any { n -> has("private", words(n.substringAfterLast('/').replace('_', ' ').replace(Regex("([a-z])([A-Z])"), "$1 $2"))) }

    /** Where a button stands: `parts` by name, and its edges, which may be a little off (a keyboard, a line that came in). */
    class Place(val parts: Map<String, String>, val box: List<Int> = emptyList(), private val slack: Int = 0) {
        /** What differs, by name. */
        fun differs(o: Place): List<String> = (parts.keys + o.parts.keys).filter { parts[it] != o.parts[it] } +
            if (box.size == o.box.size && box.indices.all { kotlin.math.abs(box[it] - o.box[it]) <= slack }) emptyList() else listOf("position")
    }

    /** One question at a time, and one press for one yes. The number is made here on the phone, so nobody else can know it before the
     *  question was asked; it counts for the same button on the same screen, once, and not for long. */
    class Ticket(private val lasts: Long = 310_000) {
        private var id = ""; private var place = Place(emptyMap()); private var until = 0L
        var question = ""; private set
        var since = 0L; private set

        var moved = listOf<String>(); private set  // why the last yes didn't fit

        @Synchronized fun ask(place: Place, question: String, now: Long): String {
            id = Wire.nonce(); this.place = place; this.question = question; since = now; until = now + lasts
            return id
        }

        @Synchronized fun open(id: String, now: Long) = id.isNotEmpty() && id == this.id && now < until

        @Synchronized fun any(now: Long) = id.isNotEmpty() && now < until

        /** Is this the yes for this place? Whatever the answer, it is used up. */
        @Synchronized fun use(id: String, place: Place, now: Long): Boolean {
            moved = if (!open(id, now)) listOf("time") else place.differs(this.place)
            val good = moved.isEmpty()
            clear()
            return good
        }

        @Synchronized fun clear() { id = ""; place = Place(emptyMap()); question = ""; until = 0L }
    }
}
