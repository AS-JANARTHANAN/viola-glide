package app.viola.phone

import android.content.Context
import android.content.Intent
import android.media.AudioFormat
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.ParcelFileDescriptor
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import java.util.concurrent.LinkedBlockingQueue

/** What is said, word by word, from Android's own recogniser on the phone (Android 13 and newer): no key, no internet, about 0.2 s
 *  behind the voice. Used for the few words that must work at once; whole sentences are written down better on the PC. It gets its
 *  sound from Voice and never opens the microphone itself. */
class Quick(private val context: Context, private val hints: () -> List<String>, private val words: (String) -> Unit) {
    private val main = Handler(Looper.getMainLooper())
    private var turn: Turn? = null

    private inner class Turn {
        val queue = LinkedBlockingQueue<ByteArray>(400)
        var ear: SpeechRecognizer? = null
        @Volatile var over = false
    }

    val on get() = turn?.over == false

    fun begin() {
        end()
        if (!there(context)) return
        val t = Turn(); turn = t
        main.post { if (!t.over) try { open(t) } catch (_: Exception) { t.over = true } }
    }

    fun feed(piece: ShortArray) { turn?.let { if (!it.over) it.queue.offer(Voice.bytes(piece)) } }

    fun end() { val t = turn ?: return; turn = null; t.over = true; t.queue.offer(ByteArray(0)); main.post { try { t.ear?.destroy() } catch (_: Exception) {} } }

    private fun open(t: Turn) {
        if (Build.VERSION.SDK_INT < 33) return
        val pipe = ParcelFileDescriptor.createPipe()
        val ear = SpeechRecognizer.createOnDeviceSpeechRecognizer(context); t.ear = ear
        fun heard(b: Bundle?) { val said = b?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull() ?: return; if (!t.over && said.isNotBlank()) words(said) }
        ear.setRecognitionListener(object : RecognitionListener {
            override fun onPartialResults(b: Bundle?) = heard(b)
            override fun onResults(b: Bundle?) { heard(b); t.over = true }
            override fun onError(e: Int) { t.over = true }
            override fun onReadyForSpeech(b: Bundle?) {}
            override fun onBeginningOfSpeech() {}
            override fun onRmsChanged(v: Float) {}
            override fun onBufferReceived(b: ByteArray?) {}
            override fun onEndOfSpeech() {}
            override fun onEvent(k: Int, b: Bundle?) {}
        })
        ear.startListening(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
            .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            .putExtra(RecognizerIntent.EXTRA_LANGUAGE, "en-IN").putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
            .putStringArrayListExtra(RecognizerIntent.EXTRA_BIASING_STRINGS, ArrayList(listOf("stop", "pause", "play", "play it", "undo", "redo", "Glide", "open Edits", "close Edits", "open Snapseed") + hints()))
            .putExtra(RecognizerIntent.EXTRA_AUDIO_SOURCE, pipe[0]).putExtra(RecognizerIntent.EXTRA_AUDIO_SOURCE_CHANNEL_COUNT, 1)
            .putExtra(RecognizerIntent.EXTRA_AUDIO_SOURCE_ENCODING, AudioFormat.ENCODING_PCM_16BIT)
            .putExtra(RecognizerIntent.EXTRA_AUDIO_SOURCE_SAMPLING_RATE, Phrases.RATE))
        kotlin.concurrent.thread(name = "quick") {
            try {
                ParcelFileDescriptor.AutoCloseOutputStream(pipe[1]).use { out -> while (!t.over) { val b = t.queue.take(); if (b.isEmpty()) break; out.write(b) } }
            } catch (_: Exception) { t.over = true }
            try { pipe[0].close() } catch (_: Exception) {}
        }
    }

    companion object {
        fun there(c: Context) = Build.VERSION.SDK_INT >= 33 && SpeechRecognizer.isOnDeviceRecognitionAvailable(c)
    }
}

/** The few words the phone carries out itself. */
object Fast {
    private val STOP = setOf("stop", "stopit", "stopthevideo", "stopthis", "stopvideo", "pause", "pauseit", "pausethevideo", "pausevideo", "holdon")
    private val PLAY = setOf("play", "playit", "playthevideo", "playvideo", "playthis")
    private val NAME = setOf("glide", "heyglide", "okglide", "viola", "heyviola")

    fun letters(s: String) = s.lowercase().filter { it.isLetter() }

    /** The whole phrase is one of these words: "stop", "play", "undo", "redo", else "". */
    fun whole(said: String): String = when (val w = letters(said)) { in STOP -> "stop"; in PLAY -> "play"; "undo", "undothat", "undoit" -> "undo"; "redo", "redothat", "redoit" -> "redo"; else -> "" }

    /** While a film talks: "stop" or "glide" when the newest words are that, else "". */
    fun last(said: String): String {
        val w = said.trim().split(Regex("\\s+")).takeLast(3)
        for (n in 1..w.size) { val end = letters(w.takeLast(n).joinToString("")); if (end in STOP) return "stop"; if (end in NAME) return "glide" }
        return ""
    }

    private val CAREFUL = Regex("next|done|close|back|apply|cancel|send|delete|remove|clear|discard|reset|pay|buy|order|post|share|publish|export|submit|confirm|install|sign|log|report|call|" +
        "accept|allow|subscribe|follow|save|replace|open|home|exit|leave|skip|upload|download", RegexOption.IGNORE_CASE)

    /** The one button that was named, word for word ("crop", "tap Crop"), else "". */
    fun button(said: String, shown: List<String>): String {
        val w = letters(said.trim().lowercase().replace(Regex("^(tap|press|select|click)( on)?( the)? "), ""))
        val hit = shown.filter { letters(it) == w }
        return if (w.length >= 4 && hit.size == 1 && !CAREFUL.containsMatchIn(hit[0])) hit[0] else ""
    }

    /** Were these words just said in the film? One word in four may be misheard. */
    fun says(said: String, wanted: String): Boolean {
        fun parts(s: String) = s.lowercase().split(Regex("[^\\p{L}\\p{N}]+")).filter { it.isNotEmpty() }
        val want = parts(wanted); val all = parts(said).takeLast(want.size + 6)
        if (want.isEmpty()) return false
        var at = 0; var hit = 0
        for (w in want) { val i = (at until all.size).firstOrNull { all[it] == w || w.length > 4 && all[it].length > 4 && all[it].take(4) == w.take(4) }; if (i != null) { hit++; at = i + 1 } }
        return hit >= Math.ceil(want.size * .75).toInt()
    }
}
