package app.viola.phone

import android.annotation.SuppressLint
import android.content.Context
import android.content.pm.PackageManager
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.view.View
import kotlin.math.sqrt

/** Cuts what the microphone hears into phrases. Only a phrase leaves the phone; silence and small noises never do. */
class Phrases {
    private val before = ArrayDeque<ShortArray>()  // the moment before the voice rose above the room
    private val kept = ArrayList<ShortArray>()
    private var floor = 120.0
    private var loud = 0
    private var voiced = 0
    private var quiet = 0
    private val lately = ArrayDeque<Double>()  // how loud the last second and a half were
    private var peak = 0.0  // the loudest of this phrase

    val speaking get() = kept.isNotEmpty()
    val still get() = quiet  // for how many pieces nobody has spoken
    fun sofar(): List<ShortArray> = kept.toList()

    /** One piece of STEP samples (20 ms). The whole phrase once it is over, else null. */
    fun add(piece: ShortArray): ShortArray? {
        val level = sqrt(piece.sumOf { it.toDouble() * it } / piece.size)
        // Only the room decides what is loud: a soft voice counts, and inside a sentence even its softest words.
        val voice = level > if (kept.isEmpty()) maxOf(floor * 2.4, floor + 45) else maxOf(floor * 1.6, floor + 25, room(level))
        floor = if (level < floor) floor * 0.9 + level * 0.1 else floor + minOf(level - floor, floor) * 0.004  // a room that stays loud becomes the new silence
        if (kept.isEmpty()) {
            before.addLast(piece); if (before.size > 25) before.removeFirst()
            loud = if (voice) loud + 1 else maxOf(0, loud - 1)
            if (loud >= 4) { kept.addAll(before); before.clear(); voiced = loud; loud = 0; quiet = 0 }
            return null
        }
        kept.add(piece)
        if (voice) { voiced++; quiet = 0 } else quiet++
        if (quiet < 30 && kept.size < LONGEST) return null
        return whole()
    }

    /** The phrase as it is now; the next piece begins anew. Null when hardly anybody spoke in it. */
    fun whole(): ShortArray? {
        val phrase = if (voiced >= 9) ShortArray(kept.sumOf { it.size }).also { all -> var at = 0; kept.forEach { it.copyInto(all, at); at += it.size } } else null
        if (lately.size >= 50) floor = maxOf(floor, lately.sorted()[lately.size / 10])  // so the same noise doesn't begin the next one
        clear()
        return phrase
    }

    /** What the room itself makes of noise inside a phrase: a fan or a television that came on while somebody spoke. Speech has gaps, so
     *  its softest tenth is far below the rest; noise has none. And what is far softer than the speaker is somebody else. */
    private fun room(level: Double): Double {
        lately.addLast(level); if (lately.size > 75) lately.removeFirst()
        peak = maxOf(peak * .998, level)
        return maxOf(peak * .07, if (lately.size < 75) 0.0 else lately.sorted()[7] * 1.8)
    }

    fun clear() { kept.clear(); before.clear(); lately.clear(); peak = 0.0; loud = 0; voiced = 0; quiet = 0 }

    companion object {
        const val RATE = 16000
        const val STEP = 320
        private const val LONGEST = 600  // 12 s
    }
}

/** The phone's microphone while Glide's bar says Listening. Android shows its green dot the whole time. */
class Voice(private val app: Context, private val sounds: () -> Boolean, private val fast: (String, Boolean, Boolean) -> Boolean, private val said: (ByteArray, Boolean, String) -> Unit,
            private val speaking: (Boolean) -> Unit, private val deaf: (Boolean) -> Unit, private val plays: (Boolean) -> Unit, hints: () -> List<String>) {
    @Volatile private var text = ""  // what the phone itself has understood of this phrase
    @Volatile private var since = 0L  // when that last changed
    private val quick = Quick(app, hints) { if (it != text) { text = it; since = System.currentTimeMillis() } }
    @Volatile private var turn: Any? = null
    val on get() = turn != null

    /** Listens until stop(). When another app takes the microphone it says so and tries again until it is free: it never gives up by itself. */
    fun start() {
        if (on) return
        val mine = Any(); turn = mine
        kotlin.concurrent.thread(name = "voice") {
            var lost = 0
            while (turn === mine) {
                try { listen(mine) { if (lost > 1) deaf(false); lost = 0 } } catch (_: Exception) { if (++lost == 2 && turn === mine) deaf(true); Thread.sleep(700) }
            }
        }
    }

    fun stop() { turn = null }

    @SuppressLint("MissingPermission")  // asked for in MainActivity, checked in allowed()
    private fun listen(mine: Any, hearing: () -> Unit) {
        val room = maxOf(AudioRecord.getMinBufferSize(Phrases.RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT), Phrases.STEP * 20)
        // The plain microphone hears a soft voice. While a video plays its own sound is a hundred times that loud: the one for calls,
        // with the echo taken out, leaves an eighth of it. What is still heard of it is never a command (see film()).
        val film = sounds()
        val mic = AudioRecord(if (film) MediaRecorder.AudioSource.VOICE_COMMUNICATION else MediaRecorder.AudioSource.MIC, Phrases.RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, room)
        var echo: android.media.audiofx.AudioEffect? = null
        var was = false
        try {
            check(mic.state == AudioRecord.STATE_INITIALIZED)
            if (film) echo = try { android.media.audiofx.AcousticEchoCanceler.create(mic.audioSessionId)?.also { it.enabled = true } } catch (_: Exception) { null }
            mic.startRecording()
            if (film) { if (turn === mine) plays(true); return film(mine, mic, hearing) }
            val cut = Phrases()
            var dead = 0
            var pieces = 0
            while (turn === mine) {
                val piece = ShortArray(Phrases.STEP)
                var n = 0
                while (n < piece.size) { val got = mic.read(piece, n, piece.size - n); check(got > 0); n += got }
                dead = if (piece.all { it.toInt() == 0 }) dead + 1 else 0
                check(dead < 100)  // another app has it: Android gives silence
                if (++pieces == 10 && dead < 10) hearing()
                if (pieces % 15 == 0 && !cut.speaking && sounds() != film) return  // a video began or ended: the other microphone
                var phrase = cut.add(piece)
                // Nothing new was said for a while, whatever else can be heard: the phrase is over.
                if (phrase == null && was && cut.speaking && text.isNotEmpty() && System.currentTimeMillis() - since > 1100) phrase = cut.whole()
                if (cut.speaking != was) {
                    was = cut.speaking; if (turn === mine) speaking(was)
                    if (was) { text = ""; quick.begin(); cut.sofar().forEach(quick::feed) }
                } else if (was) quick.feed(piece)
                if (was && cut.still >= 8 && text.isNotEmpty() && turn === mine && fast(text, false, cut.still >= 20)) { cut.clear(); text = ""; continue }  // "play": no need to wait
                if (phrase != null && turn === mine && !sounds()) said(bytes(phrase), false, text)  // a video that has just begun is not the user
            }
        } finally { quick.end(); echo?.release(); mic.release(); if (turn === mine) { if (was) speaking(false); if (film) plays(false) } }
    }

    /** While the phone itself plays sound. Whatever is heard is the video, but for the few words that `fast` takes. */
    private fun film(mine: Any, mic: AudioRecord, hearing: () -> Unit) {
        var pieces = 0; var dead = 0; var quietFor = 0
        val some = if (Quick.there(app)) null else ArrayList<ShortArray>()  // an older Android: the PC writes it down, three seconds at a time
        text = ""
        while (turn === mine) {
            val piece = ShortArray(Phrases.STEP)
            var n = 0
            while (n < piece.size) { val got = mic.read(piece, n, piece.size - n); check(got > 0); n += got }
            dead = if (piece.all { it.toInt() == 0 }) dead + 1 else 0
            check(dead < 250)
            if (++pieces == 10) hearing()
            if (!quick.on && pieces % 10 == 1) { text = ""; quick.begin() }
            for (i in piece.indices) piece[i] = (piece[i] * 4).coerceIn(-32768, 32767).toShort()  // taking the echo out makes the voice soft as well
            some?.let { it.add(piece); if (it.size == 150) { said(bytes(ShortArray(150 * Phrases.STEP) { i -> it[i / Phrases.STEP][i % Phrases.STEP] }), true, ""); it.clear() } }
            quick.feed(piece)
            if (text.isNotEmpty() && fast(text, true, System.currentTimeMillis() - since >= 120)) { text = ""; quick.begin() }
            if (pieces % 10 == 0) { quietFor = if (sounds()) 0 else quietFor + 1; if (quietFor >= 1) return }
        }
    }

    companion object {
        fun allowed(c: Context) = c.checkSelfPermission(android.Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
        fun bytes(s: ShortArray) = ByteArray(s.size * 2).also { b -> s.forEachIndexed { i, v -> b[i * 2] = v.toByte(); b[i * 2 + 1] = (v.toInt() shr 8).toByte() } }
    }
}

/** The microphone beside the line to type in: filled while it listens. */
class MicButton(context: Context) : View(context) {
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG)
    var on = false
        set(v) { field = v; contentDescription = if (v) "Stop listening" else "Speak"; invalidate() }

    init { contentDescription = "Speak" }

    override fun onDraw(canvas: Canvas) {
        val cx = width / 2f; val cy = height / 2f; val s = minOf(width, height).toFloat()
        if (on) { paint.style = Paint.Style.FILL; paint.color = Color.parseColor("#8B6CF0"); canvas.drawCircle(cx, cy, s / 2, paint) }
        paint.color = Color.parseColor(if (on) "#FFFFFF" else "#C9C1E6")
        paint.style = Paint.Style.FILL
        canvas.drawRoundRect(cx - s * .09f, cy - s * .25f, cx + s * .09f, cy + s * .06f, s * .09f, s * .09f, paint)
        paint.style = Paint.Style.STROKE; paint.strokeWidth = s / 17f; paint.strokeCap = Paint.Cap.ROUND
        canvas.drawArc(cx - s * .17f, cy - s * .17f, cx + s * .17f, cy + s * .15f, 10f, 160f, false, paint)
        canvas.drawLine(cx, cy + s * .15f, cx, cy + s * .25f, paint)
    }
}
