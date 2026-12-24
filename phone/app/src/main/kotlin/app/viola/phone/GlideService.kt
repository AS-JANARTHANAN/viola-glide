package app.viola.phone

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.app.KeyguardManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.Color
import android.graphics.Path
import android.graphics.PixelFormat
import android.graphics.PointF
import android.graphics.Rect
import android.graphics.drawable.GradientDrawable
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.util.Base64
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import android.view.accessibility.AccessibilityWindowInfo
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputMethodManager
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.util.concurrent.Executors

/**
 * Glide on the phone: Viola's eyes and hands on this screen, and the pill round the camera that shows it.
 *
 * The service is switched on once by the user. It sits still until a task comes from the PC (agent/screen_agent.py) over
 * the link: `screen_start`, then one action after the other. After each it waits for the screen to settle and answers with
 * the visible elements as numbered lines ("7 [button] Add to cart") and, only when asked, a small picture.
 *
 * What holds whatever the model asks:
 * - A payment, bank or settings app in front ends the task at once.
 * - Payment choices (UPI, card, net banking, wallet, "Pay now") are refused; only Cash on Delivery may be chosen.
 * - What sends, posts, deletes, installs or orders is refused until the user has pressed Yes for exactly that button (Risk.kt). The phone
 *   puts the question into words itself and makes the number that the yes comes back with; it counts once, on the same screen.
 * - Password, OTP, PIN and card fields are never typed into.
 * - The pill with its Stop button shows the whole time. A task ends by itself after 90 s without an instruction, or 10 min.
 */
class GlideService : AccessibilityService() {
    private val main = Handler(Looper.getMainLooper())
    private val worker = Executors.newSingleThreadExecutor()
    private val nodes = mutableListOf<AccessibilityNodeInfo>()
    private var anchor: Flight? = null  // full screen, never touchable: reads the camera cutout, keeps the screen on, draws the bubble's flight
    private var bar: View? = null
    @Volatile private var session = ""  // the task that runs now; "" between tasks
    @Volatile private var lastCmd = ""  // the newest instruction: an older one still in the queue is never done
    // The user's own touches while Viola works: anything that happens when it isn't acting.
    @Volatile private var busy = false
    @Volatile private var quietSince = 0L
    @Volatile private var lastAct = 0L     // when the current step began
    @Volatile private var lastChange = 0L  // when something on the screen last changed
    @Volatile private var lastWindow = 0L  // when a window last came up
    @Volatile private var lastPkg = ""
    @Volatile private var userSeq = 0
    @Volatile private var lastUserReport = 0L
    @Volatile private var userActivity = ""
    private var closing = false  // the pill is folding away
    private var stays = false  // the user started Glide here: the pill stays for the next task until they close it
    private var thread = ""  // the History entry this Glide belongs to
    private var asked = false  // a task was sent to the PC and hasn't begun yet
    private var unhear: (() -> Unit)? = null
    private var unwatch: (() -> Unit)? = null
    private val idle = Runnable { endTask("No instruction for 90 seconds, so I stopped.") }
    private val cap = Runnable { endTask("The task took over 10 minutes, so I stopped.") }
    private val awake = object : BroadcastReceiver() {
        override fun onReceive(c: Context, i: Intent) {
            if (i.action != Intent.ACTION_SCREEN_OFF) return Link.kick()
            voice.stop()
            if (panel != null && !closing) { if (session.isNotEmpty()) { Link.ask("stop"); endTask("Stopped: the screen went off.") }; closing = true; stays = false; thread = ""; asked = false; cleanup() }  // Glide ends with the screen
        }
    }
    private var hears = false  // the user wants to be heard: from Start Glide until they type, press the microphone or close the bar
    private var typed = false  // the microphone waits while the user types, and comes back by itself
    private var mood = "idle"
    @Volatile private var plays = false  // the phone itself makes sound: only "stop" and "Glide" count
    @Volatile private var until = ""  // "stop when he says ...": the words to wait for in the video
    private val voice by lazy { Voice(this, { getSystemService(android.media.AudioManager::class.java).isMusicActive }, ::fast, ::spoken,
        { on -> main.post { if (hears) setWord(if (on) "Hearing" else wordFor(mood)) }; if (on) worker.execute { shown = onScreen().split(", ").filter { it.isNotEmpty() } } },
        { deaf -> main.post { if (hears) { setWord(if (deaf) "Mic busy" else wordFor(mood)); if (deaf) say("Another app is using the microphone. Glide listens again as soon as it is free.") } } },
        { on -> plays = on; main.post { if (hears && session.isEmpty() && !asked) setWord(wordFor(mood)); if (on) say("While this plays I only follow \u201cstop\u201d and \u201cGlide\u201d.") } }, { shown }) }
    @Volatile private var shown = listOf<String>()  // the buttons' names, as hints for the phone's own recogniser

    override fun onServiceConnected() {
        super.onServiceConnected()
        kotlin.concurrent.thread(name = "apps") { try { loadApps() } catch (_: Exception) {} }
        instance = this
        Money.aside(this, false)
        Link.hold(this, "glide")
        unhear = Link.listen(::heard)
        unwatch = Link.watch { if (Link.state != Link.State.ON && session.isEmpty() && panel != null) nowLine?.swap(offline()) }
        registerReceiver(awake, IntentFilter(Intent.ACTION_SCREEN_ON).apply { addAction(Intent.ACTION_SCREEN_OFF) })
        if (Link.state == Link.State.ON) Link.hello()
        changed?.invoke()
    }

    override fun onDestroy() {
        if (session.isNotEmpty()) endTask("Screen control was switched off, so I stopped.")
        cleanup()
        unhear?.invoke(); unwatch?.invoke()
        try { unregisterReceiver(awake) } catch (_: Exception) {}
        if (instance === this) instance = null
        if (Link.state == Link.State.ON) Link.hello()
        Link.release("glide")
        changed?.invoke()
        super.onDestroy()
    }

    override fun onInterrupt() {}

    override fun onConfigurationChanged(newConfig: android.content.res.Configuration) {
        super.onConfigurationChanged(newConfig)
        anchor?.post { placePillForCutout(forceRotationCheck = true) }
    }

    // --- What comes from the PC ----------------------------------------------------------------------------------

    private fun heard(kind: String, msg: JSONObject) {
        val news = msg.optJSONObject("event")
        if (kind == "state" && news != null) {
            if (news.optString("kind") == "message" && thread.isNotEmpty() && news.optString("thread") == thread) main.post {
                val text = news.optString("text").replace("**", "")
                if (news.optString("who") == "viola") say(text) else youLine?.swap(text)
            }
            return
        }
        if (kind != "cmd" || msg.optString("device") != "phone") return
        val id = msg.optString("id")
        when (msg.optString("channel")) {
            "device" -> when (msg.optString("action")) {
                "screen_start" -> begin(id, msg)
                "fingerprint" -> AuthActivity.ask(this, id, msg.optString("reason"))
                else -> refuse(id, "", "This phone can't do that.")
            }
            "screen" -> {
                if (session.isEmpty() || msg.optString("session") != session || id == lastCmd) return
                lastCmd = id
                main.post { main.removeCallbacks(idle); main.postDelayed(idle, IDLE_MS) }
                val fields = msg.map()
                worker.execute { handle(id, fields) }
            }
        }
    }

    private fun refuse(id: String, sid: String, why: String) =
        Link.send("state", mapOf("channel" to "device", "device" to "phone:device", "cmd_id" to id, "session" to sid, "state" to "failed", "ok" to false, "error" to why))

    /** A task begins: show the pill (or go on in the one that is there), open its first link, and send the screen. */
    private fun begin(id: String, msg: JSONObject) {
        val sid = msg.optString("session")
        forget()
        val front = root()?.packageName?.toString() ?: ""
        val why = when {
            getSystemService(KeyguardManager::class.java).isKeyguardLocked || !getSystemService(android.os.PowerManager::class.java).isInteractive ->
                "the phone is locked. Unlock it and ask again"
            blocked(front) && front != "com.android.settings" -> "${label(front)} is open. I never work inside payment or bank apps"
            else -> null
        }
        if (why != null) { asked = false; main.post { setMood("idle"); nowLine?.swap(why.replaceFirstChar { it.uppercase() }) }; return refuse(id, sid, why) }
        session = sid; lastCmd = id
        asked = false; busy = false; quietSince = 0L; userSeq = 0; userActivity = ""
        done.clear(); undone.clear()
        main.post {
            main.removeCallbacks(cap); main.postDelayed(cap, MAX_MS)
            main.removeCallbacks(idle); main.postDelayed(idle, IDLE_MS)
            if (panel == null) showOverlay(null)
            youLine?.swap(msg.optString("goal"))
            say("")
            setMood("working"); setStep("Looking at the screen")
        }
        val url = msg.optString("url")
        worker.execute {
            if (front == packageName || front == "com.android.settings") { performGlobalAction(GLOBAL_ACTION_HOME); settle() }
            openFirst(url)
            report(id, null, state = "ready")
        }
    }

    /** The task is over, for whatever reason. The PC hears it; the pill says it, and stays only if the user opened it. */
    private fun endTask(reason: String) {
        val sid = session
        if (sid.isEmpty()) return
        session = ""
        forget()
        Link.send("state", mapOf("channel" to "screen", "device" to "phone:screen", "cmd_id" to lastCmd, "session" to sid, "state" to "ended", "reason" to reason))
        main.post {
            main.removeCallbacks(idle); main.removeCallbacks(cap)
            anchor?.keepScreenOn = false
            val how = if (DONE.containsMatchIn(reason)) "done" else if (STOPPED.containsMatchIn(reason)) "stopped" else "ended"
            beacon?.mood = how
            pillStop?.shape = if (how == "done") "tick" else "stop"
            setWord(when (how) { "done" -> "Done"; "stopped" -> "Stopped"; else -> "Ended" })
            nowLine?.swap(if (how == "done") "Done" else reason)
            main.postDelayed({ if (session.isEmpty() && !asked) { if (stays) setMood("idle") else close() } }, if (hears) 700 else 1300)
        }
    }

    // --- Glide started on the phone itself ------------------------------------------------------------------------

    /** Start Glide in the app was pressed: the bubble leaves the button at `from`, flies to the camera and becomes the pill. */
    fun open(from: PointF?, inThread: String = "") = main.post {
        stays = true
        if (inThread.isNotEmpty() || session.isEmpty()) thread = inThread
        if (panel == null) showOverlay(from)
        setMood(if (session.isEmpty()) "idle" else "working")
        nowLine?.text = if (Link.state == Link.State.ON) "What should I do?" else offline()
        val speak = Voice.allowed(this)
        if (speak) listen()
        main.postDelayed({ if (panel != null && collapsed && !docked && session.isEmpty() && !speak) toggle(typing = true) }, if (from == null) 260 else FLIGHT_MS + 240)
    }

    // --- Speaking to it --------------------------------------------------------------------------------------------

    /** Listen until the user types, presses the microphone again or closes the bar. */
    fun listen() {
        if (panel == null || closing) return
        if (!Voice.allowed(this)) {
            startActivity(Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK).putExtra("mic", true)); return
        }
        typed = false; typing(false)
        hears = true; voice.start(); mic?.on = true
        if (session.isEmpty() && !asked) setMood("idle")
    }

    private fun quietly() {
        hears = false; voice.stop(); mic?.on = false
        if (session.isEmpty() && !asked) setMood("idle")
    }

    /** A phrase goes to the PC, which writes it down with the user's own key and starts it. */
    private fun spoken(sound: ByteArray, film: Boolean, near: String) {
        val names = if (film) "" else onScreen()
        val text = Base64.encodeToString(sound, Base64.NO_WRAP)
        main.post {
            if (!hears || panel == null) return@post
            if (film) return@post Link.ask("heard", "sound" to text, "film" to true) { got -> got.optString("said").takeIf { it.isNotEmpty() }?.let { worker.execute { fast(it, true, true) } } }
            if (session.isEmpty() && !asked) setWord("Thinking")
            Link.ask("heard", "sound" to text, "thread" to thread, "names" to names, "near" to near) { got ->
                val why = got.optString("error")
                thread = got.optString("thread").ifEmpty { thread }
                if (got.optString("said").isNotEmpty()) youLine?.swap(got.optString("said"))
                if (session.isEmpty() && !asked) setMood("idle")
                got.optString("until").takeIf { it.isNotEmpty() }?.let { until = it }
                val answer = why.ifEmpty { got.optString("text") }
                if (answer.isNotEmpty()) { say(answer); flash(if (got.optBoolean("again")) "Say again" else "Tap me") }
                else if (got.optBoolean("more")) flash("Go on")
            }
        }
    }

    /** The names of the buttons on the screen now, so that "Crop" isn't written down as "Drop". */
    private fun onScreen(): String {
        val names = LinkedHashSet<String>(); val queue = ArrayDeque<AccessibilityNodeInfo>()
        val app = try { root() } catch (_: Exception) { null } ?: return ""
        if (blocked(app.packageName?.toString() ?: "")) return ""
        queue.add(app); var seen = 0
        while (queue.isNotEmpty() && names.size < 28 && seen++ < 300) {
            val n = queue.removeFirst()
            for (i in 0 until n.childCount) n.getChild(i)?.let { queue.add(it) }
            if (n.isClickable && n.isVisibleToUser && !n.isEditable) called(n).removePrefix("~").trim().let { if (it.matches(Regex("[A-Za-z][A-Za-z ]{1,22}"))) names += it }
        }
        return names.joinToString(", ")
    }

    /** Words that don't wait for the PC. `film`: the phone plays sound, so only "stop" and Glide's name count, and the words the user
     *  asked to stop at. `sure`: they have been the last words for a moment. True when it was taken care of. */
    private fun fast(said: String, film: Boolean, sure: Boolean): Boolean {
        if (film) {
            if (until.isNotEmpty() && Fast.says(said, until)) { val at = until; until = ""; return press("stop", "Stopped at \u201c$at\u201d.") }
            val word = Fast.last(said)
            return word.isNotEmpty() && sure && press("stop", if (word == "stop") "Stopped." else "Go on, I'm listening.")
        }
        if (session.isNotEmpty() || asked) return false
        val word = Fast.whole(said)
        if (word.isNotEmpty()) return press(word, "Done.")
        // The name of a button on the screen and nothing after it: pressed at once. What sends, deletes or leaves the page goes to the PC.
        return sure && Fast.button(said, shown).let { it.isNotEmpty() && press(it, "Done.") }
    }

    /** Presses the one button with this meaning in the app in front. */
    private fun press(word: String, answer: String): Boolean {
        val names = when (word) { "stop" -> listOf("pause", "stop"); else -> listOf(word.lowercase()) }
        val app = root()
        if (blocked(app?.packageName?.toString() ?: "")) return false
        val found = ArrayList<AccessibilityNodeInfo>(); val queue = ArrayDeque<AccessibilityNodeInfo>(); app?.let { queue.add(it) }
        while (queue.isNotEmpty()) {
            val n = queue.removeFirst()
            if (n.isClickable && n.isEnabled && n.isVisibleToUser && called(n).trim().lowercase().removeSuffix(" video") in names) found += n
            for (i in 0 until n.childCount) n.getChild(i)?.let { queue.add(it) }
        }
        if (word != "stop" && found.any { risk(it) != null }) return false  // the PC asks first
        lastAct = System.currentTimeMillis()
        val sounds = getSystemService(android.media.AudioManager::class.java)
        val done = found.size == 1 && found[0].performAction(AccessibilityNodeInfo.ACTION_CLICK) || word == "stop" && sounds.isMusicActive && run {
            for (a in listOf(android.view.KeyEvent.ACTION_DOWN, android.view.KeyEvent.ACTION_UP)) sounds.dispatchMediaKeyEvent(android.view.KeyEvent(a, android.view.KeyEvent.KEYCODE_MEDIA_PAUSE)); true }
        if (done) main.post { youLine?.swap(word.replaceFirstChar { it.uppercase() }); say(answer); flash(if (word == "stop") "Stopped" else "Done") }
        return done
    }

    /** The pill's word for a moment. The details open only when the user touches the pill. */
    private fun flash(word: String) = main.post {
        setWord(word)
        main.postDelayed({ if (shownWord == word && !closing && panel != null) setWord(wordFor(mood)) }, 2600)
    }

    private fun wordFor(m: String) = when (m) { "waiting" -> "Your turn"; "idle" -> if (hears && plays) "Say stop" else if (hears) "Listening" else "Ready"; else -> "Working" }

    private fun offline() = if (Link.state == Link.State.REFUSED) "This phone was disconnected on your PC. Pair it again in the app." else "Looking for your PC…"

    private fun ask(goal: String) {
        if (goal.isBlank()) return
        typing(false)
        youLine?.swap(goal); say("")
        if (session.isEmpty()) { asked = true; setMood("working"); nowLine?.swap("Starting") }
        if (!collapsed) toggle()
        Link.ask("glide", "goal" to goal, "thread" to thread) { got ->
            thread = got.optString("thread").ifEmpty { thread }
            val said = got.optString("error").ifEmpty { got.optString("text") }
            if (said.isEmpty()) return@ask
            asked = false
            if (session.isEmpty()) setMood("idle")
            say(said); flash("Tap me")
        }
    }

    // The question on the card, with its own two buttons. Only a press on one of them, here or on the PC, is an answer.
    private var askBox: LinearLayout? = null
    private var askLine: TextView? = null
    @Volatile private var askId = ""

    /** Shows the question with this number while it is open; "" takes it away. */
    private fun question(id: String) {
        val open = if (ticket.open(id, now())) id else ""
        if (open == askId) return
        askId = open; val text = ticket.question
        main.post {
            askBox?.visibility = if (open.isEmpty()) View.GONE else View.VISIBLE
            if (open.isEmpty()) { if (mood == "waiting" && session.isNotEmpty()) setMood("thinking"); return@post foldAfter() }
            askLine?.text = text
            setMood("waiting")
            if (docked) undock()
            if (collapsed && panel != null && !closing) { askOpened = true; toggle() } else placeCard()
        }
    }

    /** The card goes again when only the question had opened it. */
    private fun foldAfter() { if (askOpened && !collapsed && !closing && field?.hasFocus() != true) toggle(); askOpened = false }
    private var askOpened = false

    private fun askView(): View = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL; visibility = View.GONE
        setPadding(0, dp(10), 0, dp(2))
        askLine = label("", 14.5f, ON_GLASS, 9, bold = true); addView(askLine)
        addView(LinearLayout(context).apply {
            setPadding(0, dp(10), 0, 0)
            for ((word, yes) in listOf("No" to false, "Yes" to true)) addView(label(word, 14.5f, if (yes) "#20152F" else ON_GLASS, 1, bold = true).apply {
                gravity = Gravity.CENTER; contentDescription = word
                background = GradientDrawable().apply { cornerRadius = dp(20).toFloat(); setColor(Color.parseColor(if (yes) "#D4BEFF" else "#33FFFFFF")) }
                filterTouchesWhenObscured = true  // not while another app lies over it
                press { answer(yes) }
            }, LinearLayout.LayoutParams(0, dp(40), 1f).apply { if (yes) marginStart = dp(10) })
        })
        askBox = this
    }

    private fun answer(yes: Boolean) {
        val id = askId
        if (id.isEmpty()) return
        askBox?.visibility = View.GONE; askId = ""
        if (!yes) ticket.clear()
        setMood("thinking"); foldAfter()
        Link.ask("answer", "id" to id, "yes" to yes) { got -> got.optString("error").takeIf { it.isNotEmpty() }?.let { say(it) } }
    }

    private fun say(text: String) {
        violaLine?.swap(text)
        val show = if (text.isBlank() && youLine?.text.isNullOrBlank()) View.GONE else View.VISIBLE
        linesRule?.visibility = show
        if (!collapsed) main.postDelayed({ if (!collapsed) placeCard() }, 120)
    }

    private fun pressStop() {
        if (session.isNotEmpty() || asked) {
            asked = false
            Link.ask("stop")
            if (session.isEmpty()) { setMood("idle"); nowLine?.swap("Stopped") } else endTask("Stopped by the user.")
        } else close()
    }

    // --- The screen ------------------------------------------------------------------------------------------------

    /** The app in front. Never Viola's own pill, even while the user types in it. */
    private fun root(): AccessibilityNodeInfo? {
        rootInActiveWindow?.let { if (it.packageName != packageName) return it }
        val apps = try { windows.filter { it.type == AccessibilityWindowInfo.TYPE_APPLICATION } } catch (_: Exception) { emptyList() }
        return apps.maxByOrNull { it.layer }?.root
    }

    /** The task's first link, opened while the service starts (no extra round trip), then wait for the page. */
    private fun openFirst(url: String) {
        if (url.isBlank()) return
        lastAct = System.currentTimeMillis()
        val err = openUrl(url)
        if (err == null) settle(maxMs = 5000, opens = true)
    }

    /** Wait until the screen stops changing, instead of a fixed delay. Android says when something on it changes: once
     *  that has been quiet for a moment, it is done. `opens`: another app or window is on its way and has to be there first.
     *  A screen that never keeps still (a video, a banner) is compared by its texts instead: digits are ignored, and 90% of
     *  them staying put twice in a row is enough. */
    private fun settle(minMs: Long = 120, maxMs: Long = 3000, opens: Boolean = false) {
        val began = lastAct
        val end = System.currentTimeMillis() + maxMs
        Thread.sleep(minMs)
        val calm = if (opens) 260L else 170L
        while (System.currentTimeMillis() < minOf(end, began + if (opens) 2600 else 1100)) {
            val now = System.currentTimeMillis()
            if (now - maxOf(lastChange, began) >= calm && (!opens || lastWindow > began && root()?.let { it.childCount > 0 } == true)) return
            Thread.sleep(25)
        }
        var last = fingerprint()
        var stable = 0
        while (System.currentTimeMillis() < end) {
            Thread.sleep(200)
            val now = fingerprint()
            if (now.size >= 3 && mostlySame(last, now)) { if (++stable >= 2) return } else stable = 0
            last = now
        }
    }

    /** True when at least 90% of the texts are the same in both readings. */
    private fun mostlySame(a: Set<Int>, b: Set<Int>): Boolean {
        if (a.isEmpty() || b.isEmpty()) return a == b
        val shared = a.count { it in b }
        return shared * 10 >= maxOf(a.size, b.size) * 9
    }

    /** Hashes of the visible texts in the active window, digits blanked (timers, counts): cheap enough to poll
     *  every 200 ms. */
    private fun fingerprint(): Set<Int> {
        val root = root() ?: return emptySet()
        val seen = HashSet<Int>()
        var count = 0
        val queue = ArrayDeque<AccessibilityNodeInfo>().apply { add(root) }
        while (queue.isNotEmpty() && count < MAX_NODES) {
            val n = queue.removeFirst()
            for (i in 0 until n.childCount) n.getChild(i)?.let { queue.add(it) }
            val text = n.text ?: n.contentDescription ?: continue
            if (!n.isVisibleToUser || text.isEmpty()) continue
            seen.add(DIGITS.replace(text, "#").hashCode())
            count++
        }
        return seen
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        val pkg = event?.packageName?.toString() ?: return
        if (event.eventType == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED && Money.app(pkg)) return stepAside(pkg)
        if (session.isEmpty()) return
        if (pkg != packageName && pkg != "com.android.systemui") {
            lastChange = System.currentTimeMillis()
            if (event.eventType == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED) lastWindow = lastChange
        }
        if (event.eventType == AccessibilityEvent.TYPE_WINDOW_CONTENT_CHANGED) return
        if (event.eventType in MOVED && pkg != packageName && pkg != "com.android.systemui" && !keyboard(pkg) && ticket.any(now()) && now() - ticket.since > 1200) forget()  // another screen than the one he was asked about
        if (event.eventType == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED && blocked(pkg)) {
            endTask("Stopped: ${label(pkg)} opened. I never work inside payment, bank or settings apps.")
            return
        }
        noticeHim(event, pkg)
    }

    /** A payment or bank app came to the front: whatever runs ends, and Glide gives its access to the screen back to Android. */
    private fun stepAside(pkg: String) {
        if (leaving) return
        leaving = true
        if (session.isNotEmpty()) endTask("Stopped: ${label(pkg)} opened. I never work inside payment or bank apps.")
        Money.aside(this, true)
        android.widget.Toast.makeText(applicationContext, "Viola Glide switched itself off so that you can pay. Open Viola to switch it on again.", android.widget.Toast.LENGTH_LONG).show()
        disableSelf()
    }
    private var leaving = false

    /** The user tapped, typed or switched app while Viola was between actions: tell the PC, so it pauses
     *  and asks instead of fighting for the screen. */
    private fun noticeHim(event: AccessibilityEvent, pkg: String) {
        if (busy || session.isEmpty() || quietSince == 0L) return
        val now = System.currentTimeMillis()
        if (now - lastUserReport < 4000) return
        if (pkg == packageName || pkg == "com.android.systemui" || keyboard(pkg)) return
        val what = when (event.eventType) {
            AccessibilityEvent.TYPE_VIEW_CLICKED, AccessibilityEvent.TYPE_VIEW_LONG_CLICKED ->
                "tapped \"${(event.text?.joinToString(" ") ?: "").take(40).ifBlank { "something" }}\""
            AccessibilityEvent.TYPE_VIEW_TEXT_CHANGED -> "typed something"
            AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED -> if (pkg != lastPkg && lastPkg.isNotEmpty()) "switched to ${label(pkg)}" else null
            else -> null
        } ?: return
        // Late events from Viola's own last action settle within ~0.4 s (taps) or ~1.2 s (a new screen opening).
        val calm = if (event.eventType == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED) 1200 else 400
        if (now - quietSince < calm) return
        lastUserReport = now
        userSeq += 1
        userActivity = "The user $what"
        Link.send("state", mapOf("channel" to "screen", "device" to "phone:screen", "cmd_id" to lastCmd, "session" to session, "state" to "running",
            "partial" to true, "user_activity" to userActivity, "user_seq" to userSeq))
        setStep("You took over: paused")
    }

    // --- Commands ------------------------------------------------------------------------------------------

    private fun handle(id: String, c: Map<String, Any?>) {
        // Checked again here, just before acting: while it waited in the queue a newer command, a new task or the end
        // may have come, and then this one is stale.
        if (session.isEmpty() || id != lastCmd || c["session"] != session) return
        busy = true
        val acting = c["action"] !in listOf("read", "wait")
        if (acting && c["approved"] == null) ticket.clear()
        question(c["ask"] as? String ?: "")
        if (acting) setMood("working")
        (c["note"] as? String)?.takeIf { it.isNotBlank() }?.let { setStep(it) }
        lastAct = System.currentTimeMillis()
        val error: String? = try {
            when (c["action"] as? String) {
                "read" -> null
                "tap" -> if (c["n"] == null && c["x"] != null) tapAt(c) else tap((c["n"] as? Number)?.toInt() ?: 0, c)
                "type" -> type((c["n"] as? Number)?.toInt() ?: 0, c["text"] as? String ?: "", c["how"] as? String ?: "", c["old"] as? String ?: "", c["submit"] == true)
                "undo" -> step(back = true)
                "redo" -> step(back = false)
                "scroll" -> if (c["dir"] in listOf("left", "right")) sideways(c["dir"] == "right", (c["n"] as? Number)?.toInt() ?: 0) else swipe(c["dir"] as? String ?: "down", c["amount"] as? String ?: "")
                "drag" -> if (c["n"] == null && c["x"] != null) dragAt(c) else drag((c["n"] as? Number)?.toInt() ?: 0, (c["to"] as? Number)?.toInt() ?: 0, c)
                "set" -> slide((c["n"] as? Number)?.toInt() ?: 0, (c["to"] as? Number)?.toFloat(), c)
                "paint" -> paint(c)
                "back" -> if (performGlobalAction(GLOBAL_ACTION_BACK)) null else "Back failed"
                "home" -> if (performGlobalAction(GLOBAL_ACTION_HOME)) null else "Home failed"
                "open_url" -> openUrl(c["url"] as? String ?: "")
                "open_app" -> openApp(c["app"] as? String ?: "")
                "close_apps" -> closeApps(c["keep"] as? String ?: "")
                "close_app" -> closeOne(c["app"] as? String ?: "")
                "wait" -> { Thread.sleep(1500); null }
                "end" -> { busy = false; endTask(c["text"] as? String ?: "Done."); return }
                else -> "Unknown action"
            }
        } catch (e: Exception) {
            "Failed: ${e.message}"
        }
        when (c["action"]) {
            "read", "wait" -> {}
            "open_url", "open_app" -> if (error == null) settle(maxMs = 5000, opens = true)
            else -> settle()
        }
        report(id, error, wantShot = c["shot"] == true)
        quietSince = System.currentTimeMillis()
        busy = false
        if (acting && session.isNotEmpty()) setMood("thinking")  // deciding the next step
    }

    private fun tap(n: Int, c: Map<String, Any?>): String? {
        val node = nodes.getOrNull(n - 1) ?: return "No element $n on this screen"
        val text = called(node)
        val there = node.refresh()  // what it says now, not what it said when it was listed
        if (text.startsWith("(icon")) noPlace("", true)?.let { return it }
        if (PAYMENT.containsMatchIn(text) && !COD.containsMatchIn(text)) return "Refused: \"$text\" is a payment option. Only Cash on Delivery is allowed."
        gate(node, c, if (text.startsWith("(icon")) c["label"] as? String ?: "" else "")?.let { return it }
        val target = frame(node)
        if (target != null && target.performAction(AccessibilityNodeInfo.ACTION_CLICK)) return null
        val r = Rect().also { node.getBoundsInScreen(it) }
        if (!there && c["approved"] != null) return changed("button")
        // Android didn't press it, so a finger does: then what lies on top there counts, if it is something else.
        val (_, top) = under(r.exactCenterX(), r.exactCenterY())
        if (top == null || top != node && frame(top) != (target ?: node)) gateAt(PointF(r.exactCenterX(), r.exactCenterY()), c - "approved" - "confirm", "", false)?.let { return it }
        return gesture(r.exactCenterX(), r.exactCenterY(), r.exactCenterX(), r.exactCenterY(), 60)
    }

    /** A tap by position, 0 to 1000 across and down: only for screens that have no readable elements at all (games, drawings). */
    private fun tapAt(c: Map<String, Any?>): String? {
        val what = c["label"] as? String ?: ""
        noPlace(what, c["seen"] == true)?.let { return it }
        val at = place(c["x"], c["y"]) ?: return "That is outside the screen"
        gateAt(at, c, what, c["hold"] == true)?.let { return it }
        return gesture(at.x, at.y, at.x, at.y, if (c["hold"] == true) 700 else 60)
    }

    /** A drag by position: the parts an app only draws, like the clips and handles of a video timeline. */
    private fun dragAt(c: Map<String, Any?>): String? {
        noPlace(c["label"] as? String ?: "", c["seen"] == true)?.let { return it }
        val a = place(c["x"], c["y"]) ?: return "That is outside the screen"
        val b = place(c["x2"], c["y2"]) ?: return "Say where to: x2 and y2, on the screen"
        ends(a, b, c)?.let { return it }
        return gesture(a.x, a.y, b.x, b.y, 800, holdMs = if (c["hold"] == true) 600 else 0)
    }

    /** Paint over an area with one finger, to and fro without letting go: a brush in a photo editor. */
    private fun paint(c: Map<String, Any?>): String? {
        noPlace(c["label"] as? String ?: "", c["seen"] == true)?.let { return it }
        val a = place(c["x"], c["y"]) ?: return "That is outside the screen"
        val b = place(c["x2"], c["y2"]) ?: return "Say the area: x, y to x2, y2, on the screen"
        ends(a, b, c)?.let { return it }
        val rows = (kotlin.math.abs(b.y - a.y) / dp(24)).toInt().coerceIn(1, 24)
        val path = Path().apply {
            moveTo(a.x, a.y)
            for (i in 0..rows) { val y = a.y + (b.y - a.y) * i / rows; lineTo(if (i % 2 == 0) a.x else b.x, y); lineTo(if (i % 2 == 0) b.x else a.x, y) }
        }
        val ms = 300L + rows * 130L
        val over = java.util.concurrent.CountDownLatch(1); var done = false
        val told = object : GestureResultCallback() {
            override fun onCompleted(g: GestureDescription?) { done = true; over.countDown() }
            override fun onCancelled(g: GestureDescription?) { over.countDown() }
        }
        if (!withoutPanel(ms) { dispatchGesture(one(GestureDescription.StrokeDescription(path, 0, ms)), told, main) }) return "Gesture failed"
        over.await(ms + 1500, java.util.concurrent.TimeUnit.MILLISECONDS)
        lastAct = System.currentTimeMillis()
        return if (done) null else "The painting was interrupted"
    }

    /** Puts a slider where the app shows this number. */
    private fun slide(n: Int, to: Float?, c: Map<String, Any?>): String? {
        val bar = nodes.getOrNull(n - 1) ?: return "No element $n on this screen"
        if (to == null) return "Say the number: to"
        if (bar.rangeInfo == null) return "Element $n is not a slider"
        gate(bar, c)?.let { return it }  // "Slide to pay"
        var before: Pair<Float, Float>? = null; var byHand = false
        for (go in 0 until 5) {
            bar.refresh()
            val range = bar.rangeInfo ?: return "The slider is gone"
            val at = range.current; val shown = shownBy(bar)?.toFloat() ?: at
            if (kotlin.math.abs(shown - to) < .5f || go > 2 && kotlin.math.abs(shown - to) <= 1f) return null
            if (before != null && at == before.first && shown == before.second) byHand = true
            val aim = Slide.aim(to, at, shown, before, range.min, range.max)
            if (aim == at && go > 0) break
            before = at to shown
            if (!byHand && bar.performAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_SET_PROGRESS.id,
                    android.os.Bundle().apply { putFloat(AccessibilityNodeInfo.ACTION_ARGUMENT_PROGRESS_VALUE, aim) })) { Thread.sleep(120); continue }
            byHand = true
            val r = Rect().also { bar.getBoundsInScreen(it) }; val pad = dp(16)
            fun x(v: Float) = r.left + pad + (r.width() - 2 * pad) * (v - range.min) / (range.max - range.min)
            gesture(x(at), r.exactCenterY(), x(aim), r.exactCenterY(), 350)
            Thread.sleep(550)
        }
        bar.refresh()
        return "The slider stands at ${shownBy(bar) ?: bar.rangeInfo?.current?.toInt()}, it could not be set to ${to.toInt()}"
    }

    /** The number written beside or just above this slider, null when there is none. */
    private fun shownBy(bar: AccessibilityNodeInfo): Int? {
        val b = Rect().also { bar.getBoundsInScreen(it) }
        var best: Int? = null; var near = dp(48)
        val queue = ArrayDeque<AccessibilityNodeInfo>(); root()?.let { queue.add(it) }
        var seen = 0
        while (queue.isNotEmpty() && seen++ < 600) {
            val n = queue.removeFirst()
            for (i in 0 until n.childCount) n.getChild(i)?.let { queue.add(it) }
            if (!n.isVisibleToUser || n.isClickable) continue
            val number = Slide.number(n.text?.toString() ?: continue) ?: continue
            val r = Rect().also { n.getBoundsInScreen(it) }
            val far = maxOf(b.top - r.bottom, r.top - b.bottom, 0)
            if (r.centerX() in b.left - dp(72)..b.right + dp(72) && far < near) { near = far; best = number }
        }
        return best
    }

    private fun place(x: Any?, y: Any?): PointF? {
        val full = realScreen(getSystemService(WindowManager::class.java))
        val px = ((x as? Number)?.toFloat() ?: return null) / 1000f * full.width()
        val py = ((y as? Number)?.toFloat() ?: return null) / 1000f * full.height()
        return if (px in 0f..full.width() - 1f && py in 0f..full.height() - 1f) PointF(px, py) else null
    }

    /** Why nothing may be touched by position here. `seen`: the PC has just looked at a picture of this very screen. Never on a page
     *  where something is paid or ordered: there every press goes by its number, so its words can be checked. */
    private fun noPlace(what: String, seen: Boolean): String? {
        snapshot()
        if (nodes.size >= 5 && !seen) return "Refused: this screen has readable elements. Tap one of them by its number, or look first."
        if (PAYMENT.containsMatchIn(what)) return "Refused: \"$what\" is a payment option."
        val risky = nodes.map { called(it) }.firstOrNull { ORDER.containsMatchIn(it) || PAYMENT.containsMatchIn(it) } ?: return null
        return "Refused: \"${risky.take(40)}\" is on this page, so everything here is tapped by its number only."
    }

    /** Open an installed app by the name under its icon. */
    private fun openApp(name: String): String? {
        val want = plain(name)
        if (want.isEmpty()) return "Which app?"
        val pkg = appNamed(want, apps) ?: appNamed(want, loadApps()) ?: return "$name isn't installed on this phone"
        if (blocked(pkg)) return "Refused: I never work inside payment, bank or settings apps."
        val go = packageManager.getLaunchIntentForPackage(pkg) ?: return "Couldn't open $name"
        startActivity(go.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_RESET_TASK_IF_NEEDED))
        return null
    }

    /** Closes the apps in Android's list of recent ones, all but those in `keep` (names with commas between them) and Viola.
     *  Each card there has its app's name; it goes the way a finger does it: up. "MORE" when it takes longer than one command may. */
    private fun closeApps(keep: String, only: String = ""): String? {
        val stay = keep.split(',', '&').map { plain(it) }.filter { it.length > 1 } + plain(packageManager.getApplicationLabel(applicationInfo).toString())
        val names = (apps.ifEmpty { loadApps() }).map { it.first }.toSet()
        fun cards(): List<Pair<String, Rect>> {
            val out = ArrayList<Pair<String, Rect>>(); val queue = ArrayDeque<AccessibilityNodeInfo>(); root()?.let { queue.add(it) }
            while (queue.isNotEmpty()) {
                val n = queue.removeFirst()
                val name = plain(n.contentDescription?.toString() ?: ""); val at = Rect().also { n.getBoundsInScreen(it) }
                if (n.isVisibleToUser && name in names && at.height() > resources.displayMetrics.heightPixels / 3 && at.width() > dp(60)) out += name to at
                for (i in 0 until n.childCount) n.getChild(i)?.let { queue.add(it) }
            }
            return out
        }
        if (cards().isEmpty() && !performGlobalAction(GLOBAL_ACTION_RECENTS)) return "Android's list of recent apps doesn't open"
        val until = System.currentTimeMillis() + 14000
        var wait = 0
        while (cards().isEmpty() && wait++ < 12) Thread.sleep(150)
        if (wait > 12) return if (root()?.packageName?.contains("launcher") == true) null else "I can't read this phone's list of recent apps"
        Thread.sleep(250)
        var moved = 0; var before = ""
        while (System.currentTimeMillis() < until && session.isNotEmpty()) {
            lastAct = System.currentTimeMillis()  // these moves are Viola's own, not the user's
            val all = cards()
            if (only.isNotEmpty() && moved == 100) { performGlobalAction(GLOBAL_ACTION_HOME); return null }
            val go = all.filter { (name, _) -> if (only.isNotEmpty()) name == only else stay.none { it == name || name.startsWith(it) } }.maxByOrNull { it.second.width() }
            if (go != null) {
                val r = go.second
                val x = r.exactCenterX().coerceIn(dp(24).toFloat(), realScreen(getSystemService(WindowManager::class.java)).width() - dp(24).toFloat())
                gesture(x, r.exactCenterY(), x, dp(20).toFloat(), 160)?.let { return it }
                Thread.sleep(420); if (only.isNotEmpty()) moved = 100; continue
            }
            val now = all.joinToString { "${it.first}${it.second.left}" }
            if (all.isEmpty() || now == before || moved > 25) { performGlobalAction(GLOBAL_ACTION_HOME); return if (only.isEmpty()) null else "NOT OPEN" }  // the end of the list
            before = now; moved++
            val w = realScreen(getSystemService(WindowManager::class.java)).width(); val y = all[0].second.exactCenterY()
            gesture(w * .3f, y, w * .8f, y, 220); Thread.sleep(500)  // older ones are on the left
        }
        return "MORE"
    }

    /** Closes one app: the one with this name, or the one in front when none is given. Then the app that was in front comes back. */
    private fun closeOne(name: String): String? {
        val front = root()?.packageName?.toString() ?: ""
        val all = apps.ifEmpty { loadApps() }
        val pkg = if (name.isBlank()) front else all.firstOrNull { it.first == plain(name) }?.second ?: loadApps().firstOrNull { it.first == plain(name) }?.second ?: return "NO SUCH APP"
        val label = all.firstOrNull { it.second == pkg }?.first ?: return "NO SUCH APP"
        if (pkg == packageName) return "NO SUCH APP"
        val why = closeApps("", label)
        if (front != pkg && all.any { it.second == front }) packageManager.getLaunchIntentForPackage(front)?.let { startActivity(it.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }
        return why
    }

    /** Names and packages of the apps that can be opened. Reading the names is slow (Android opens every app for it), so it is
     *  done once in the background and again only when a name isn't found: a new app, for instance. */
    @Volatile private var apps: List<Pair<String, String>> = emptyList()

    private fun loadApps(): List<Pair<String, String>> {
        apps = packageManager.queryIntentActivities(Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER), 0)
            .map { plain(it.loadLabel(packageManager).toString()) to it.activityInfo.packageName }
        return apps
    }

    /** The app with exactly this name, else one that starts like it, else one that has it in its name. */
    private fun appNamed(want: String, all: List<Pair<String, String>>): String? =
        (all.firstOrNull { it.first == want }
            ?: all.filter { it.first.startsWith(want) || want.startsWith(it.first) && it.first.length > 3 }.minByOrNull { it.first.length }
            ?: all.filter { it.first.contains(want) }.minByOrNull { it.first.length })?.second

    private fun plain(s: String) = s.lowercase().filter { it.isLetterOrDigit() }

    // --- Typing: what the user wrote stays ------------------------------------------------------------------------

    /** One change of Viola's in a field, so "undo" puts back exactly what was there. Memory only, gone with the task. */
    private class Edit(val node: AccessibilityNodeInfo, val before: String, val after: String)
    private val done = ArrayDeque<Edit>()
    private val undone = ArrayDeque<Edit>()

    private fun secret(node: AccessibilityNodeInfo) =
        private(node) || SECRET.containsMatchIn(describe(node) + " " + (node.hintText ?: ""))

    /** A box for a password, a code or a card, by what the app calls it and not by what somebody wrote in it. */
    private fun private(n: AccessibilityNodeInfo) = n.isPassword || Risk.private(listOfNotNull(n.hintText, n.contentDescription, n.viewIdResourceName, if (n.isShowingHintText) n.text else null).map { it.toString() })

    private fun textOf(node: AccessibilityNodeInfo): String =
        if (Build.VERSION.SDK_INT >= 26 && node.isShowingHintText) "" else node.text?.toString() ?: ""

    /** The whole value at once (Android has no partial edit), then the cursor where it belongs; checked afterwards. */
    private fun put(node: AccessibilityNodeInfo, want: String, cursor: Int): Boolean {
        val args = Bundle().apply { putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, want) }
        if (!node.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)) return false
        node.performAction(AccessibilityNodeInfo.ACTION_SET_SELECTION, Bundle().apply {
            putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_START_INT, cursor)
            putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_END_INT, cursor)
        })
        return true
    }

    /** how: insert (at the cursor, the default), append, replace/delete the words in `old`, replace_all. n = 0: the field the cursor is in
     *  (or, when the cursor isn't in one yet, the only text box on the screen). submit: then press the keyboard's search key,
     *  only in a search / address / URL box (in a chat box Enter would send the message without the user's yes). */
    private fun type(n: Int, text: String, how: String, old: String, submit: Boolean = false): String? {
        val node = (if (n == 0) root()?.findFocus(AccessibilityNodeInfo.FOCUS_INPUT)
                        ?: nodes.filter { it.isEditable && it.isVisibleToUser }.singleOrNull()
                    else nodes.getOrNull(n - 1))
            ?: return if (n == 0) "The cursor isn't in a field: give the field's number" else "No element $n on this screen"
        if (secret(node)) return "Refused: that field wants a password, OTP, PIN or card detail. The user types those."
        if (keyboard(node.packageName?.toString() ?: "")) return "Refused: that is the keyboard."
        if (submit && !searchBox(node)) return "Refused: the search key is only pressed in search, address or URL boxes (Enter can send messages). Tap the search button instead."
        node.refresh()
        val wasIn = node.isFocused
        val before = textOf(node)
        val mode = how.ifBlank { if (SEARCH.containsMatchIn(describe(node) + " " + (node.hintText ?: ""))) "replace_all" else "insert" }
            .let { if ((it == "replace" || it == "delete") && old.isEmpty() && (before.isEmpty() || searchBox(node))) "replace_all" else it }
        val (want, cursor) = when (mode) {
            "replace_all" -> (if (how == "delete") "" else text).let { it to it.length }
            "replace", "delete" -> {
                if (old.isEmpty()) return "Refused: say which words to $mode (\"old\")."
                val at = before.lastIndexOf(old).takeIf { it >= 0 } ?: before.lastIndexOf(old, ignoreCase = true)
                if (at < 0) return "Refused: \"${old.take(40)}\" isn't in that field, so nothing was changed."
                val new = if (mode == "replace") text else ""
                before.replaceRange(at, at + old.length, new) to at + new.length
            }
            else -> {
                val end = node.textSelectionEnd
                val at = if (mode == "append" || end < 0 || end > before.length || (!wasIn && end == 0)) before.length else maxOf(end, node.textSelectionStart)
                val gap = at > 0 && text.firstOrNull()?.isLetterOrDigit() == true && (before[at - 1].isLetterOrDigit() || before[at - 1] in ",.;:!?)")
                val add = if (gap) " $text" else text
                before.replaceRange(at, at, add) to at + add.length
            }
        }
        if (want != before) {
            node.performAction(AccessibilityNodeInfo.ACTION_FOCUS)
            if (!put(node, want, cursor)) return "Couldn't type into ${if (n == 0) "that field" else "element $n"}"
            done.addLast(Edit(node, before, want)); undone.clear()
            if (done.size > 20) done.removeFirst()
        }
        if (!submit) return null
        if (Build.VERSION.SDK_INT < 30) return "Typed, but this phone can't press the search key for me: tap the search button."
        node.refresh()
        return if (node.performAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_IME_ENTER.id)) null
               else "Typed, but the search key didn't work there: tap the search button or a suggestion."
    }

    /** A search, address or URL box, judged by what the app says the box IS (hint, id, kind, label), never by the words
     *  in it: a chat box with "find" typed in it is still a chat box. */
    private fun searchBox(node: AccessibilityNodeInfo): Boolean =
        node.isEditable && Risk.searches(listOfNotNull(node.hintText, node.viewIdResourceName, node.contentDescription).map { it.toString() })

    /** Undo or redo the last typing. Never over something the user wrote since: then only Viola's own part goes, or nothing. */
    private fun step(back: Boolean): String? {
        val from = if (back) done else undone
        val e = from.lastOrNull() ?: return "Refused: there is nothing of mine to ${if (back) "undo" else "redo"}."
        if (!e.node.refresh()) return "Refused: that field isn't on the screen any more."
        if (secret(e.node)) return "Refused: that is a private field."
        val was = if (back) e.after else e.before
        val goal = if (back) e.before else e.after
        val now = textOf(e.node)
        var want = goal
        if (now != was) {
            val head = was.commonPrefixWith(goal).length
            val tail = was.substring(head).commonSuffixWith(goal.substring(head)).length
            val mine = was.substring(head, was.length - tail)
            if (mine.isEmpty() || now.indexOf(mine) < 0 || now.indexOf(mine) != now.lastIndexOf(mine)) return "Refused: the text was changed since, so I left it alone."
            want = now.replace(mine, goal.substring(head, goal.length - tail))
        }
        if (!put(e.node, want, want.length)) return "Couldn't change that field"
        from.removeLast()
        (if (back) undone else done).addLast(if (back) Edit(e.node, want, now) else Edit(e.node, now, want))
        return null
    }

    /** A slow, even swipe (no fling): "little" moves about a fifth of the screen, "page" most of it. */
    private fun swipe(dir: String, amount: String): String? {
        val m = resources.displayMetrics
        val x = m.widthPixels / 2f
        val span = when (amount) { "little" -> 0.2f; "page" -> 0.55f; else -> 0.35f }
        val mid = m.heightPixels * 0.55f
        val (y1, y2) = if (dir == "up") mid - m.heightPixels * span / 2 to mid + m.heightPixels * span / 2
                       else mid + m.heightPixels * span / 2 to mid - m.heightPixels * span / 2
        return gesture(x, y1, x, y2, if (amount == "little") 550 else 750)
    }

    /** See what is further right (or left) in a row, for instance an editor's tools: the row that element n is in. */
    private fun sideways(right: Boolean, n: Int): String? {
        val m = resources.displayMetrics
        if (Risk.swipes(root()?.packageName?.toString() ?: "")) return SWIPES
        val y = if (n > 0) Rect().also { (nodes.getOrNull(n - 1) ?: return "No element $n on this screen").getBoundsInScreen(it) }.exactCenterY() else m.heightPixels * 0.5f
        val (a, b) = if (right) 0.82f to 0.22f else 0.22f to 0.82f
        return gesture(m.widthPixels * a, y, m.widthPixels * b, y, 600)
    }

    /** Drag from element n to element to (sliders, reordering): a slow press-and-move. */
    private fun drag(n: Int, to: Int, c: Map<String, Any?>): String? {
        val a = nodes.getOrNull(n - 1) ?: return "No element $n on this screen"
        val b = nodes.getOrNull(to - 1) ?: return "No element $to on this screen"
        val ra = Rect().also { a.getBoundsInScreen(it) }
        val rb = Rect().also { b.getBoundsInScreen(it) }
        ends(PointF(ra.exactCenterX(), ra.exactCenterY()), PointF(rb.exactCenterX(), rb.exactCenterY()), c)?.let { return it }
        return gesture(ra.exactCenterX(), ra.exactCenterY(), rb.exactCenterX(), rb.exactCenterY(), 900)
    }

    // --- Asking before something final --------------------------------------------------------------------------------

    private val ticket = Risk.Ticket()
    @Volatile private var needs: JSONObject? = null  // the question for the user, sent with the next report

    private fun now() = System.currentTimeMillis()

    /** No yes counts any more, and no question stands on the card. */
    private fun forget() { ticket.clear(); needs = null; question("") }

    /** The part that reacts to a press on this one: itself, or a frame around it. */
    private fun frame(n: AccessibilityNodeInfo, held: Boolean = false): AccessibilityNodeInfo? {
        var at: AccessibilityNodeInfo? = n
        while (at != null && !at.isClickable && !(held && at.isLongClickable)) at = at.parent
        return at
    }

    private fun says(n: AccessibilityNodeInfo): List<String> =
        listOfNotNull(n.text, n.contentDescription, if (Build.VERSION.SDK_INT >= 28) n.tooltipText else null).map { it.toString().trim() }.filter { it.isNotEmpty() }.distinct()

    /** What stands on this screen, for the rules in Risk.kt. */
    private class Line(val box: Rect, val text: String, val closed: Boolean)

    private class Seen(val pkg: String, val round: Risk.Around, val written: List<Line>, val head: String)

    private fun look(top: AccessibilityNodeInfo?): Seen {
        val pkg = top?.packageName?.toString() ?: ""
        val texts = ArrayList<String>(); val buttons = ArrayList<String>(); val written = ArrayList<Line>(); var caption = false; var head = ""
        val queue = ArrayDeque<AccessibilityNodeInfo>(); top?.let { queue.add(it) }
        var count = 0; val high = resources.displayMetrics.heightPixels / 7
        while (queue.isNotEmpty() && count++ < 600) {
            val n = queue.removeFirst()
            for (i in 0 until n.childCount) n.getChild(i)?.let { queue.add(it) }
            if (!n.isVisibleToUser) continue
            val box = Rect().also { n.getBoundsInScreen(it) }
            if (n.isEditable) {
                val closed = private(n)
                val hint = Risk.words("${n.hintText ?: ""} ${n.contentDescription ?: ""} ${if (n.isShowingHintText) n.text ?: "" else ""}")
                if (Risk.has("caption", hint)) caption = true
                if (textOf(n).isNotBlank() && !searchBox(n)) written += Line(box, textOf(n), closed)
                continue
            }
            val said = says(n)
            if (head.isEmpty() && box.top < high && said.isNotEmpty() && !n.text.isNullOrBlank() && said[0].length <= 40) head = said[0]
            if (n.isClickable) buttons += said.firstOrNull() ?: "" else texts += said
        }
        return Seen(pkg, Risk.Around(texts, buttons, written.isNotEmpty(), caption, Risk.editor(pkg)), written, head)
    }

    /** What is known about this button. A text in a row of a list belongs to somebody's message, not to what the row does. */
    private fun button(n: AccessibilityNodeInfo, held: Boolean, seen: Seen): Risk.Button {
        val part = frame(n, held) ?: n
        val inside = ArrayList<String>(); val queue = ArrayDeque<AccessibilityNodeInfo>(); queue.add(part); var count = 0
        while (queue.isNotEmpty() && count++ < 40 && inside.size < 8) {
            val at = queue.removeFirst()
            for (i in 0 until at.childCount) at.getChild(i)?.let { if (!it.isClickable) queue.add(it) }
            if (at != part) inside += says(at)
        }
        val own = says(part) + if (part == n) emptyList() else says(n).filter { inside.size <= 2 || Risk.words(it).size <= 2 }
        val at = Rect().also { part.getBoundsInScreen(it) }
        val beside = at.width() < dp(96) && seen.written.any { l -> at.centerY() in l.box.top - dp(24)..l.box.bottom + dp(24) && at.left - l.box.right in -dp(60)..dp(72) && at.centerX() > l.box.centerX() }
        val id = listOfNotNull(part.viewIdResourceName, n.viewIdResourceName).let { ids -> ids.firstOrNull { Risk.finalId(it) } ?: ids.firstOrNull() ?: "" }
        val kind = if (part.isEditable || n.isEditable) "field" else if (part.isCheckable) "choice" else "button"
        return Risk.Button(own.distinct(), inside.distinct(), id, kind, part.className?.endsWith("Button") == true, part.text.isNullOrBlank() && n.text.isNullOrBlank(), beside, held)
    }

    private fun risk(n: AccessibilityNodeInfo): String? { val seen = look(n.window?.root ?: root()); return Risk.need(button(n, false, seen), seen.round) }

    /** Null when this may be pressed now. Otherwise why not, and `needs` has the question for the user. `what`: the AI's words for a place
     *  it only sees in a picture. A yes counts for the same button, in the same place, with the same words in the boxes: once. */
    private fun gate(n: AccessibilityNodeInfo?, c: Map<String, Any?>, what: String = "", held: Boolean = false, at: PointF? = null): String? {
        val seen = look(n?.window?.root ?: root())
        val b = n?.let { button(it, held, seen) }
        val plain = b?.takeIf { it.kind != "field" }?.names.orEmpty()
        val name = b?.let { Risk.need(it, seen.round) } ?: what.takeIf { Risk.claims(it, !seen.round.editor) || ORDER.containsMatchIn(it) }
            ?: plain.firstOrNull { ORDER.containsMatchIn(it) } ?: (if (c["confirm"] == true) plain.firstOrNull() ?: what.ifBlank { "this button" } else null)
        val yes = c["approved"] as? String ?: ""
        if (name == null) return if (yes.isEmpty()) null else { ticket.clear(); changed("button") }
        val part = n?.let { frame(it, held) ?: it }
        val box = Rect().also { part?.getBoundsInScreen(it) }
        val place = Risk.Place(mapOf("task" to session, "app" to seen.pkg, "window" to "${part?.windowId}", "button" to "$name|${part?.viewIdResourceName}", "step" to "$at|${c["x2"]}|${c["y2"]}|${c["to"]}",
            "words beside it" to "${row(part)}", "title" to DIGITS.replace(seen.head, "#"), "your text" to seen.written.joinToString("|") { it.text }), listOf(box.left, box.top, box.right, box.bottom), dp(12))
        if (yes.isNotEmpty()) return if (ticket.use(yes, place, now())) null else changed(ticket.moved.joinToString(", "))
        val order = c["confirm"] == true || ORDER.containsMatchIn(name)
        val text = wording(name, b == null || Risk.need(b, seen.round) == null && what.isNotEmpty(), order, seen)
        needs = JSONObject().put("id", ticket.ask(place, text, now())).put("label", name.take(80)).put("app", label(seen.pkg)).put("kind", if (order) "order" else "action").put("text", text)
        return "Refused: \u201c${name.take(60)}\u201d needs the user's own yes, and the Viola on this PC is too old to ask for it. Update Viola on the PC, or press it yourself."
    }

    /** What didn't fit any more, only by its name and never what stands there. */
    private fun changed(what: String) = if (what == "time") "Refused: the yes came too late, so nothing was pressed." else "Refused: the screen changed after the user's yes ($what), so nothing was pressed."

    /** The words round a button, without their numbers: "Delete" beside another picture is another button. */
    private fun row(n: AccessibilityNodeInfo?): Int {
        val words = ArrayList<String>(); val queue = ArrayDeque<AccessibilityNodeInfo>(); (n?.parent ?: n)?.let { queue.add(it) }; var count = 0
        while (queue.isNotEmpty() && count++ < 40) { val at = queue.removeFirst(); if (!at.isEditable) words += says(at); for (i in 0 until at.childCount) at.getChild(i)?.let { queue.add(it) } }
        return DIGITS.replace(words.joinToString("|"), "#").hashCode()
    }

    /** The question, from what really stands on the screen and not from what the AI says about it. */
    private fun wording(name: String, looks: Boolean, order: Boolean, seen: Seen): String {
        val ask = "Shall I press ${if (looks) "what looks like " else ""}\u201c${name.take(60)}\u201d in ${label(seen.pkg)}${if (seen.written.isNotEmpty() && seen.head.isNotEmpty()) " (${seen.head})" else ""}?"
        val more = when {
            order -> seen.round.texts.filter { BILL.containsMatchIn(it) && it.length <= 160 }.distinct().take(5).joinToString("\n")
            seen.written.isNotEmpty() -> "It says: \u201c" + seen.written.joinToString(" / ") { if (it.closed) "\u2022\u2022\u2022" else it.text.trim() }.let { if (it.length > 240) it.take(240) + "\u2026" else it } + "\u201d"
            else -> seen.round.texts.firstOrNull { it.length <= 200 && Risk.question(it) } ?: ""
        }
        return if (more.isEmpty()) ask else "$ask\n$more"
    }

    /** The window and the part in it that a finger would touch here: the smallest thing that reacts, else the smallest there is. Viola's
     *  own pill and card don't count, they let go of the screen during a gesture. */
    private fun under(x: Float, y: Float): Pair<AccessibilityWindowInfo?, AccessibilityNodeInfo?> {
        val r = Rect(); val px = x.toInt(); val py = y.toInt()
        val at = try { windows.sortedByDescending { it.layer }.firstOrNull { w -> w.getBoundsInScreen(r); r.contains(px, py) && !(w.type == AccessibilityWindowInfo.TYPE_ACCESSIBILITY_OVERLAY && w.root?.packageName.let { it == null || it == packageName }) } } catch (_: Exception) { null }
        val top = (if (at != null) at.root else root()) ?: return at to null
        var reacts: AccessibilityNodeInfo? = null; var any: AccessibilityNodeInfo? = null; var small = Long.MAX_VALUE; var least = Long.MAX_VALUE; var count = 0
        val queue = ArrayDeque<AccessibilityNodeInfo>().apply { add(top) }
        while (queue.isNotEmpty() && count++ < 900) {
            val n = queue.removeFirst()
            for (i in 0 until n.childCount) n.getChild(i)?.let { queue.add(it) }
            n.getBoundsInScreen(r)
            if (!n.isVisibleToUser || !r.contains(px, py)) continue
            val size = r.width().toLong() * r.height()
            if (size <= least) { least = size; any = n }
            if (n.isClickable && size <= small) { small = size; reacts = n }
        }
        return at to (reacts ?: any)
    }

    private fun gateAt(at: PointF, c: Map<String, Any?>, what: String, held: Boolean): String? {
        val (w, n) = under(at.x, at.y)
        if (w?.type == AccessibilityWindowInfo.TYPE_INPUT_METHOD) return "Refused: that is the keyboard, and its keys can send. Type into the field instead."
        if ((n?.packageName ?: w?.root?.packageName) == packageName) return "Refused: that is Viola's own app."
        return gate(n, c, what, held, at)
    }

    /** A drag counts where it begins ("Slide to pay") and where it lets go (the bin). */
    private fun ends(a: PointF, b: PointF, c: Map<String, Any?>): String? {
        if (Risk.swipes(root()?.packageName?.toString() ?: "") && kotlin.math.abs(b.x - a.x) > kotlin.math.abs(b.y - a.y)) return SWIPES
        val what = c["label"] as? String ?: ""
        if (c["approved"] == null) return gateAt(a, c, what, false) ?: gateAt(b, c, "", false)
        // The yes was for one end, the first that needed it; the other one must be harmless.
        val first = under(a.x, a.y).second; val seen = look(first?.window?.root ?: root())
        val begins = c["confirm"] == true || Risk.claims(what, !seen.round.editor) || ORDER.containsMatchIn(what) || first != null && (Risk.need(button(first, false, seen), seen.round) != null || says(first).any { ORDER.containsMatchIn(it) })
        return if (begins) gateAt(a, c, what, false) ?: gateAt(b, c - "approved" - "confirm", "", false) else gateAt(b, c, "", false)
    }

    private fun keyboard(pkg: String) = pkg.contains("inputmethod") || pkg.contains("honeyboard") || pkg.contains("keyboard")

    private fun gesture(x1: Float, y1: Float, x2: Float, y2: Float, ms: Long, holdMs: Long = 0): String? {
        val path = Path().apply { moveTo(x1, y1); lineTo(x2, y2) }
        val ok = withoutPanel(holdMs + ms) {
            if (holdMs == 0L) dispatchGesture(one(GestureDescription.StrokeDescription(path, 0, ms)), null, null)
            else pickUp(x1, y1, path, holdMs, ms)
        }
        return if (ok) null else "Gesture failed"
    }

    private fun one(stroke: GestureDescription.StrokeDescription) = GestureDescription.Builder().addStroke(stroke).build()

    /** Rest on it first, then move without letting go: that is how a clip is picked up. The move may follow only when the rest is over. */
    private fun pickUp(x: Float, y: Float, path: Path, holdMs: Long, ms: Long): Boolean {
        val rest = GestureDescription.StrokeDescription(Path().apply { moveTo(x, y); lineTo(x, y) }, 0, holdMs, true)
        val over = java.util.concurrent.CountDownLatch(1)
        var rested = false
        val told = object : GestureResultCallback() {
            override fun onCompleted(g: GestureDescription?) { rested = true; over.countDown() }
            override fun onCancelled(g: GestureDescription?) { over.countDown() }
        }
        if (!dispatchGesture(one(rest), told, main)) return false
        over.await(holdMs + 1500, java.util.concurrent.TimeUnit.MILLISECONDS)
        return rested && dispatchGesture(one(rest.continueStroke(path, 0, ms, false)), null, null)
    }

    private fun openUrl(url: String): String? {
        if (!url.startsWith("https://") && !url.startsWith("http://")) return "Only web links (they open the shopping apps directly)"
        startActivity(Intent(Intent.ACTION_VIEW, android.net.Uri.parse(url)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        return null
    }

    // --- Reading the screen -------------------------------------------------------------------------------

    private fun describe(n: AccessibilityNodeInfo): String =
        listOfNotNull(n.text?.toString(), n.contentDescription?.toString()).joinToString(" ").trim().take(80)

    /** A button that has no name of its own: the words inside it, else the name its maker gave it in the app ("undo_button"),
     *  else its place on the screen, for a picture to tell what it shows. "" when it is only a frame around other things. */
    private fun unnamed(n: AccessibilityNodeInfo): String {
        val inside = StringBuilder()
        val queue = ArrayDeque<AccessibilityNodeInfo>().apply { add(n) }
        var seen = 0
        while (queue.isNotEmpty() && seen++ < 12) {
            val at = queue.removeFirst()
            for (i in 0 until at.childCount) at.getChild(i)?.let { if (it.isClickable) return ""; queue.add(it) }
            if (at !== n) inside.append(describe(at)).append(' ')
        }
        inside.trim().toString().let { if (it.isNotEmpty()) return if (it.length <= 40) it else "" }
        val b = Rect().also { n.getBoundsInScreen(it) }
        val m = resources.displayMetrics
        if (b.width() !in 1..m.widthPixels / 4 || b.height() !in 1..m.widthPixels / 4) return ""
        val made = Names.ofId(n.viewIdResourceName)
        if (made.isNotEmpty()) return "~$made"
        val whole = realScreen(getSystemService(WindowManager::class.java))
        return "(icon at ${b.centerX() * 1000 / whole.width()} ${b.centerY() * 1000 / whole.height()})"
    }

    /** What an element is called in the list the PC gets. */
    private fun called(n: AccessibilityNodeInfo): String =
        describe(n).ifEmpty { if (n.isClickable && !n.isEditable && !n.isCheckable) unnamed(n) else "" }

    /** Visible UI as numbered lines; the numbers index `nodes` for the next tap/type. */
    private fun snapshot(): Pair<String, String> {
        nodes.clear()
        val root = root() ?: return "" to "(screen not readable)"
        val lines = StringBuilder()
        val queue = ArrayDeque<AccessibilityNodeInfo>().apply { add(root) }
        while (queue.isNotEmpty() && nodes.size < MAX_NODES) {
            val n = queue.removeFirst()
            for (i in 0 until n.childCount) n.getChild(i)?.let { queue.add(it) }
            if (!n.isVisibleToUser) continue
            val text = called(n)
            val role = when {
                n.isEditable -> "field"
                n.rangeInfo != null && n.className?.toString()?.endsWith("SeekBar") == true -> "slider"
                n.isCheckable -> if (n.isChecked) "on" else "off"
                n.isClickable -> "button"
                n.isScrollable -> "list"
                else -> "text"
            }
            if (text.isEmpty() && role != "field" && role != "list" && role != "slider") continue
            nodes.add(n)
            val hint = if (role == "field" && text.isEmpty()) (n.hintText?.toString() ?: "") else ""
            lines.append(nodes.size).append(" [").append(role).append("] ").append(text).append(hint)
            if (role == "slider") lines.append(" at ").append(shownBy(n) ?: n.rangeInfo.current.toInt())
            lines.append('\n')
        }
        return (root.packageName?.toString() ?: "") to lines.toString()
    }

    private fun report(id: String, error: String?, wantShot: Boolean = false, state: String = "running", again: Boolean = true) {
        val sid = session
        if (sid.isEmpty()) return
        val (pkg, screen) = snapshot()
        if (pkg.isNotEmpty()) lastPkg = pkg
        val doc = hashMapOf<String, Any?>("channel" to "screen", "device" to "phone:screen", "cmd_id" to id, "session" to sid, "state" to state,
            "ok" to (error == null), "error" to error, "pkg" to pkg, "screen" to screen, "shot" to null,
            "user_seq" to userSeq, "user_activity" to userActivity, "asks" to 1, "asking" to ticket.any(now()))
        needs?.let { doc["needs_yes"] = it; needs = null }
        if (!wantShot || Build.VERSION.SDK_INT < 30) { Link.send("state", doc); return }
        takeScreenshot(android.view.Display.DEFAULT_DISPLAY, worker, object : TakeScreenshotCallback {
            override fun onSuccess(result: ScreenshotResult) {
                val bmp = Bitmap.wrapHardwareBuffer(result.hardwareBuffer, result.colorSpace)
                if (bmp != null) {
                    val w = 720
                    val small = Bitmap.createScaledBitmap(bmp.copy(Bitmap.Config.ARGB_8888, false), w, bmp.height * w / bmp.width, true)
                    val out = ByteArrayOutputStream()
                    small.compress(Bitmap.CompressFormat.JPEG, 60, out)
                    doc["shot"] = Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP)
                }
                result.hardwareBuffer.close()
                Link.send("state", doc)
            }
            override fun onFailure(code: Int) {
                if (again && code == ERROR_TAKE_SCREENSHOT_INTERVAL_TIME_SHORT) { Thread.sleep(700); report(id, error, true, state, false); return }
                doc["error"] = listOfNotNull(error, "(no picture: $code)").joinToString(" "); Link.send("state", doc)
            }
        })
    }

    // --- Closing, overlay, helpers ----------------------------------------------------------------------------------

    /** The pill folds into the camera and is gone. The service itself stays, quiet, for the next time. */
    fun close() {
        if (closing || panel == null) return
        typed = false; typing(false)
        closing = true; stays = false; thread = ""; asked = false
        hears = false; voice.stop()
        setWord("Ended")
        val pv = panel!!
        val centre = holeCentreInPill().toInt()
        val margin = if (docked || pillMovedByUser) 0 else (placement?.holeGapPx ?: 0) / 2
        widthAnim?.cancel()
        widthAnim = android.animation.ValueAnimator.ofFloat(0f, 1f).apply {
            duration = 200; interpolator = ease
            addUpdateListener {
                val f = it.animatedFraction
                pv.clipBounds = Rect(((centre - margin) * f).toInt(), 0, pv.width - ((pv.width - centre - margin) * f).toInt(), pv.height)
            }
            start()
        }
        cardRoot?.animate()?.alpha(0f)?.setDuration(160)?.start()
        main.postDelayed({ cleanup() }, 230)
    }

    private fun cleanup() {
        hears = false; voice.stop(); mic = null
        main.removeCallbacks(idle); main.removeCallbacks(cap)
        widthAnim?.cancel(); widthAnim = null
        val wm = getSystemService(WindowManager::class.java)
        listOfNotNull(anchor, bar, cardRoot).forEach { try { wm.removeView(it) } catch (_: Exception) {} }
        anchor = null; bar = null; panel = null; panelParams = null; cardRoot = null; cardParams = null; body = null
        header = null; pillLogo = null; pillStop = null; holeSpacer = null; beacon = null; title = null; field = null
        nowLine = null; youLine = null; violaLine = null; linesRule = null; dockTab = null; askBox = null; askLine = null; askId = ""; askOpened = false
        placement = null; lastHoleSide = null; lastCutoutRect = null; lastRotation = -1
        pillMovedByUser = false; currentPillWidth = 0; revealed = false; collapsed = true; docked = false; closing = false; flying = false
        shownWord = "Ready"; typed = false; until = ""; mood = "idle"
        changed?.invoke()
    }

    // --- The pill: a dark island round the front camera, and its details card ------------------------------

    private var panel: LinearLayout? = null      // the pill's own window: the pill, or the tucked-away bubble
    private var body: LinearLayout? = null       // the details card
    private var cardRoot: FrameLayout? = null    // the card's own window, under the pill
    private var cardParams: WindowManager.LayoutParams? = null
    private var title: TextView? = null          // the pill's one word: Working, Your turn, Ready, Done
    private var shownWord = "Ready"
    private var nowLine: TextView? = null        // the card's "Now": what Viola is doing
    private var youLine: TextView? = null
    private var violaLine: TextView? = null
    private var linesRule: View? = null  // shows once there is something to show
    private var mic: MicButton? = null
    private var field: EditText? = null          // where the user types a task
    private var flying = false                   // the bubble is still on its way from the button
    private var collapsed = true  // only the pill; a tap opens the details

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()
    private val ease = android.view.animation.PathInterpolator(0.2f, 0f, 0f, 1f)  // smooth "emphasized" easing
    private var panelParams: WindowManager.LayoutParams? = null
    private var header: LinearLayout? = null
    private var pillLogo: View? = null
    private var pillStop: StopButton? = null
    private var holeSpacer: View? = null
    private var beacon: PulseDot? = null
    private var placement: CutoutPill.Placement? = null
    private var lastHoleSide: CutoutPill.HoleSide? = null
    private var lastRotation = -1
    private var lastCutoutRect: Rect? = null
    private var pillMovedByUser = false
    private var currentPillWidth = 0
    private var widthAnim: android.animation.ValueAnimator? = null
    private var revealed = false
    private var dockTab: View? = null
    private var docked = false
    private var undockX = 0
    private var cardPivotX = 0f
    private val panelW get() = if (currentPillWidth > 0) currentPillWidth else dp(200)
    private val cardW get() = minOf(dp(328), screenW - dp(24))
    private val screenW get() = resources.displayMetrics.widthPixels

    private fun label(text: String, size: Float, color: String, lines: Int = 2, bold: Boolean = false) = TextView(this).apply {
        this.text = text; textSize = size; setTextColor(Color.parseColor(color)); maxLines = lines
        ellipsize = android.text.TextUtils.TruncateAt.END
        setLineSpacing(dp(1).toFloat(), 1f)
        if (bold) setTypeface(android.graphics.Typeface.create("sans-serif-medium", android.graphics.Typeface.NORMAL))
    }

    private fun chip(text: String, fg: String, bg: String, onTap: () -> Unit) = label(text, 11f, fg, 1, bold = true).apply {
        setPadding(dp(10), dp(5), dp(10), dp(5))
        background = GradientDrawable().apply { cornerRadius = dp(14).toFloat(); setColor(Color.parseColor(bg)) }
        press(onTap)
    }

    private fun hair() = (0.7f * resources.displayMetrics.density).toInt().coerceAtLeast(1)

    /** Keep the whole camera well pure black. The flat top meets the bezel without a seam. */
    private fun pillGlass(height: Int, hangs: Boolean) = GradientDrawable().apply {
        val r = height / 2f
        cornerRadii = if (hangs) floatArrayOf(0f, 0f, 0f, 0f, r, r, r, r) else FloatArray(8) { r }
        setColor(Color.BLACK)
    }

    /** The details card's dark glass: near-black with a faint violet rim. */
    private fun glass(radius: Int) = GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM,
        intArrayOf(Color.parseColor("#F81B1628"), Color.parseColor("#F80E0C15"))).apply {
        cornerRadius = dp(radius).toFloat(); setStroke(hair(), Color.parseColor("#33B79DFB"))
    }

    /** The one mark on the pill and the bubble (both dark): swap PILL_MARK to change it. */
    private fun mark(): android.graphics.Bitmap? = theMark ?: try {
        assets.open(PILL_MARK).use { android.graphics.BitmapFactory.decodeStream(it) }.also { theMark = it }
    } catch (_: Exception) { null }
    private var theMark: android.graphics.Bitmap? = null  // read once, not again when the bubble takes off

    /** The mark with a soft violet glow behind it, in a square as tall as the pill. */
    private fun markBox(): View = FrameLayout(this).apply {
        background = GradientDrawable().apply {
            gradientType = GradientDrawable.RADIAL_GRADIENT; gradientRadius = dp(PILL_DP) / 2f
            colors = intArrayOf(Color.parseColor("#6B8B5CF6"), Color.parseColor("#248B5CF6"), Color.parseColor("#008B5CF6"))
        }
        importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        val size = dp(PILL_DP) * 3 / 4
        addView(android.widget.ImageView(context).apply {
            setImageBitmap(mark()); scaleType = android.widget.ImageView.ScaleType.FIT_CENTER
        }, FrameLayout.LayoutParams(size, size, Gravity.CENTER))
    }

    /** A press you can feel: it gives way, then springs back. */
    private fun View.press(onTap: () -> Unit) = setOnClickListener {
        performHapticFeedback(android.view.HapticFeedbackConstants.VIRTUAL_KEY)
        animate().scaleX(0.9f).scaleY(0.9f).setDuration(70).withEndAction {
            animate().scaleX(1f).scaleY(1f).setDuration(160).setInterpolator(android.view.animation.OvershootInterpolator(2.4f)).start()
        }.start()
        onTap()
    }

    private fun dot(color: String, size: Int = 7) = View(this).apply {
        layoutParams = LinearLayout.LayoutParams(dp(size), dp(size))
        background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(Color.parseColor(color)) }
    }

    /** A line that changes with a quick cross-fade instead of a jump. */
    private fun TextView.swap(text: String) {
        if (this.text.toString() == text) return
        animate().alpha(0f).setDuration(90).withEndAction {
            this.text = text
            visibility = if (text.isBlank()) View.GONE else View.VISIBLE
            animate().alpha(1f).setDuration(160).setInterpolator(ease).start()
        }.start()
    }

    private fun realScreen(wm: WindowManager): Rect =
        if (Build.VERSION.SDK_INT >= 30) wm.maximumWindowMetrics.bounds
        else android.util.DisplayMetrics().also { @Suppress("DEPRECATION") wm.defaultDisplay.getRealMetrics(it) }
            .let { Rect(0, 0, it.widthPixels, it.heightPixels) }

    private fun realW() = realScreen(getSystemService(WindowManager::class.java)).width()

    @android.annotation.SuppressLint("DiscouragedApi", "InternalInsetResource")
    private fun statusBarHeight(): Int {
        val id = resources.getIdentifier("status_bar_height", "dimen", "android")
        return if (id > 0) resources.getDimensionPixelSize(id) else dp(24)
    }

    /** Window coordinates are the real screen's: over the status bar and round the camera cutout. */
    private fun WindowManager.LayoutParams.edgeToEdge() {
        if (Build.VERSION.SDK_INT >= 28) layoutInDisplayCutoutMode =
            if (Build.VERSION.SDK_INT >= 30) WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS
            else WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES
        if (Build.VERSION.SDK_INT >= 30) setFitInsetsTypes(0)
    }

    private fun caps(text: String) = label(text.uppercase(), 10.5f, CAPS, 1, bold = true).apply { letterSpacing = 0.08f }

    private fun rule() = View(this).apply {
        setBackgroundColor(Color.parseColor("#24B79DFB"))
        layoutParams = LinearLayout.LayoutParams(-1, hair()).apply { topMargin = dp(12); bottomMargin = dp(10) }
    }

    private fun showOverlay(from: PointF?) {
        val wm = getSystemService(WindowManager::class.java)
        val type = WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY
        // An invisible full-screen stand-in (never takes touches) reads the camera cutout from its insets and keeps the screen on
        // during a task. The bubble's flight is drawn on it too.
        val full = realScreen(wm)
        anchor = Flight(this).apply { importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO }
        wm.addView(anchor, WindowManager.LayoutParams(full.width(), full.height(), type,
            WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE or WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
                WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN or WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,
            PixelFormat.TRANSLUCENT).apply {
            gravity = Gravity.TOP or Gravity.START; x = 0; y = 0
            edgeToEdge()
        })
        anchor?.setOnApplyWindowInsetsListener { _, insets ->
            main.post { placePillForCutout(insets = insets) }
            insets
        }

        val parts = pillParts()
        pillLogo = markBox()
        holeSpacer = View(this).apply { importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO }
        title = label(shownWord, PILL_DP * 0.375f, ON_GLASS, 1, bold = true).apply {
            setLineSpacing(0f, 1f); includeFontPadding = false; gravity = Gravity.CENTER
        }
        beacon = PulseDot(this)
        pillStop = StopButton(this).apply {
            contentDescription = "Stop Glide"
            press { pressStop() }
        }
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            contentDescription = "Glide is on. Opens the details."
            layoutDirection = View.LAYOUT_DIRECTION_LTR  // The gap uses physical display coordinates.
            setOnClickListener { toggle() }
        }
        this.header = header
        lastHoleSide = null
        makeDraggable(header)

        // The details card, in its own window under the pill: what Viola is doing now, the last lines, and where to type.
        nowLine = label("", 14f, ON_GLASS, 3, bold = true).apply { setPadding(0, dp(3), 0, 0) }
        youLine = label("", 12.5f, ON_GLASS_SOFT, 3).apply { visibility = View.GONE }
        violaLine = label("", 13.5f, ON_GLASS, 12).apply { visibility = View.GONE }
        body = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(14), dp(16), dp(14))
            background = glass(22); elevation = dp(8).toFloat()
            layoutParams = FrameLayout.LayoutParams(cardW, FrameLayout.LayoutParams.WRAP_CONTENT)
            addView(caps("Now")); addView(nowLine); addView(askView())
            linesRule = rule().apply { visibility = View.GONE }
            addView(linesRule)
            listOf(youLine, violaLine).forEach { v -> v?.let { addView(it); it.setPadding(0, dp(4), 0, dp(2)) } }
            addView(composer())
        }
        cardRoot = FrameLayout(this).apply {
            setPadding(dp(6), dp(6), dp(6), dp(14))  // room for the card's shadow
            clipToPadding = false
            addView(body)
            visibility = View.GONE
        }
        cardParams = WindowManager.LayoutParams(
            cardW + dp(12), WindowManager.LayoutParams.WRAP_CONTENT, type,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE or
                WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN or WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,
            PixelFormat.TRANSLUCENT).apply {
            gravity = Gravity.TOP or Gravity.START; x = 0; y = 0
            edgeToEdge()
        }
        wm.addView(cardRoot, cardParams)

        // The pill's window is exactly the pill: the app under it gets every touch beside it.
        panel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(header, LinearLayout.LayoutParams(-1, parts.height))
            dockTab = makeBubble()
            addView(dockTab)
            alpha = 0f
        }
        panelParams = WindowManager.LayoutParams(
            parts.plainWidth, WindowManager.LayoutParams.WRAP_CONTENT, type,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS or
                WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
            PixelFormat.TRANSLUCENT).apply {
            gravity = Gravity.TOP or Gravity.LEFT; x = (screenW - parts.plainWidth) / 2; y = dp(2)
            edgeToEdge()
        }
        wm.addView(panel, panelParams)
        bar = panel
        anchor?.keepScreenOn = session.isNotEmpty()
        if (from != null) fly(from)
        placePillForCutout()  // the cutout may not be known yet: the stand-in's insets place it again when they come
        val initial = panel  // if the insets never come, show the plain row
        initial?.postDelayed({ if (panel === initial && !revealed && !closing) fitPill(animate = true) }, 250)
        changed?.invoke()
    }

    /** The bubble's way from the button to the camera. It aims anew on every frame: the camera's place is known only once the insets are. */
    private fun fly(from: PointF) {
        val a = anchor ?: return
        flying = true
        a.bubble = mark()
        android.animation.ValueAnimator.ofFloat(0f, 1f).apply {
            duration = FLIGHT_MS; interpolator = ease
            addUpdateListener {
                val p = panelParams ?: return@addUpdateListener
                val pl = placement
                val to = PointF(p.x + holeCentreInPill(), p.y + (pl?.height ?: dp(PILL_DP)) / 2f)
                a.move(from, to, it.animatedFraction, dp(28).toFloat(), dp(PILL_DP) / 2f)
            }
            addListener(object : android.animation.AnimatorListenerAdapter() {
                override fun onAnimationEnd(animation: android.animation.Animator) { flying = false; a.land(); if (panel != null) fitPill(animate = true) }
            })
            start()
        }
    }

    /** The line to type a task in, with its send button. The card takes the keyboard only while the user types here. */
    private fun composer(): View = LinearLayout(this).apply {
        orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL
        background = GradientDrawable().apply { cornerRadius = dp(21).toFloat(); setColor(Color.parseColor("#26FFFFFF")) }
        setPadding(dp(15), 0, dp(4), 0)
        layoutParams = LinearLayout.LayoutParams(-1, dp(42)).apply { topMargin = dp(13) }
        val f = EditText(context).apply {
            hint = "Type or say a task"; textSize = 14.5f; setTextColor(Color.parseColor(ON_GLASS)); setHintTextColor(Color.parseColor("#9C94B4"))
            background = null; setSingleLine(); imeOptions = EditorInfo.IME_ACTION_SEND or EditorInfo.IME_FLAG_NO_EXTRACT_UI
            inputType = android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_FLAG_CAP_SENTENCES
            setPadding(0, 0, 0, 0)
            setOnTouchListener { v, e -> if (e.actionMasked == android.view.MotionEvent.ACTION_UP) { typing(true); v.performClick() }; false }
            setOnEditorActionListener { _, _, _ -> send(); true }
        }
        field = f
        addView(f, LinearLayout.LayoutParams(0, -1, 1f))
        mic = MicButton(context).apply { on = hears; press { typed = false; if (hears) quietly() else listen() } }
        addView(mic, LinearLayout.LayoutParams(dp(34), dp(34)).apply { marginEnd = dp(4) })
        addView(SendButton(context).apply { contentDescription = "Send"; press { send() } }, LinearLayout.LayoutParams(dp(34), dp(34)))
    }

    private fun send() {
        val text = field?.text?.toString()?.trim() ?: return
        if (text.isEmpty()) return
        field?.setText("")
        ask(text)
    }

    private fun typing(on: Boolean) {
        val f = field ?: return; val cp = cardParams ?: return; val root = cardRoot ?: return
        val keys = getSystemService(InputMethodManager::class.java)
        if (!on) keys.hideSoftInputFromWindow(f.windowToken, 0)
        val none = WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
        val flags = if (on) cp.flags and none.inv() or WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL else cp.flags or none
        if (flags != cp.flags) {
            cp.flags = flags
            cp.softInputMode = WindowManager.LayoutParams.SOFT_INPUT_ADJUST_NOTHING
            try { getSystemService(WindowManager::class.java).updateViewLayout(root, cp) } catch (_: Exception) {}
        }
        if (on && hears) { quietly(); typed = true }
        else if (!on && typed) { typed = false; if (panel != null && !closing) { hears = true; voice.start(); mic?.on = true; if (session.isEmpty() && !asked) setMood("idle") } }
        if (on) { f.requestFocus(); f.postDelayed({ keys.showSoftInput(f, InputMethodManager.SHOW_IMPLICIT) }, 90) } else f.clearFocus()
    }

    /** The lens's centre, measured from the pill's left edge (the pill's middle when it isn't round the camera). */
    private fun holeCentreInPill(): Float {
        val pl = placement; val p = panelParams; val c = pl?.cutoutRect
        return if (pl != null && p != null && c != null && pl.holeSide != CutoutPill.HoleSide.NONE && !pillMovedByUser) c.exactCenterX() - p.x
        else (if (docked) dp(BUBBLE_DP) else currentPillWidth) / 2f
    }

    private fun displayRotation(): Int =
        getSystemService(android.hardware.display.DisplayManager::class.java)
            ?.getDisplay(android.view.Display.DEFAULT_DISPLAY)?.rotation ?: 0

    private fun pillParts(): CutoutPill.Parts {
        val height = dp(PILL_DP)
        val minimum = kotlin.math.ceil(4f * resources.displayMetrics.density).toInt()
        return CutoutPill.Parts(height, word = height * 8 / 5, holePad = maxOf(minimum, height / 8))
    }

    /** Places the pill round the front camera cutout (Android 9+), or top centre in the status-bar row otherwise. */
    private fun placePillForCutout(
        insets: android.view.WindowInsets? = null,
        forceRotationCheck: Boolean = false,
    ) {
        val p = panelParams ?: return
        if (header == null || closing) return

        val wm = getSystemService(WindowManager::class.java)
        val full = realScreen(wm)
        val density = resources.displayMetrics.density
        val rotation = displayRotation()
        val bounds = if (insets != null) CutoutPill.findTopCutout(insets, full.width(), full.height(), density)
        else CutoutPill.readTopCutout(anchor, full.width(), full.height(), density)
        val cutout = bounds?.let { CutoutPill.lens(it, density) }
        val safeTop = if (Build.VERSION.SDK_INT >= 28) (insets ?: anchor?.rootWindowInsets)?.displayCutout?.safeInsetTop ?: 0 else 0

        val rotated = lastRotation != -1 && rotation != lastRotation
        val pl = CutoutPill.compute(full.width(), full.height(), density, cutout, statusBarHeight(), safeTop, pillParts())
        if (rotated || forceRotationCheck || pl != placement || cutout != lastCutoutRect) {
            lastRotation = rotation
            lastCutoutRect = cutout?.let { Rect(it) }
            placement = pl
            if (docked) {
                val size = dp(BUBBLE_DP)
                p.x = if (p.x < full.width() / 2) dp(6) else full.width() - dp(6) - size
                p.y = p.y.coerceIn(pl.clearTop, full.height() - size)
                try { wm.updateViewLayout(panel, p) } catch (_: Exception) {}
                return
            }
            if (rotated || onLens(p.x, p.y, currentPillWidth, pl.parts.height)) pillMovedByUser = false
            layPill(if (pillMovedByUser) CutoutPill.HoleSide.NONE else pl.holeSide)
            p.y = if (pillMovedByUser) p.y.coerceIn(pl.clearTop, full.height() - pl.parts.height) else pl.y
            fitPill(animate = false)
            if (!collapsed) placeCard()
        }
        if (!revealed && (insets != null || anchor?.rootWindowInsets != null)) fitPill(animate = true)
    }

    /** Use the same pixel widths as compute, including the gap on either side of an edge camera. */
    private fun layPill(side: CutoutPill.HoleSide) {
        val h = header ?: return
        val pl = placement ?: return
        val logo = pillLogo ?: return
        val t = title ?: return
        val dotView = beacon ?: return
        val stop = pillStop ?: return
        val spacer = holeSpacer ?: return
        val plain = side == CutoutPill.HoleSide.NONE
        val parts = pl.parts
        val height = if (plain) parts.height else pl.height
        h.layoutParams = LinearLayout.LayoutParams(-1, height)
        h.background = pillGlass(height, !plain && pl.hangsFromTop)
        h.setPadding(0, 0, 0, 0)
        spacer.layoutParams = LinearLayout.LayoutParams(pl.holeGapPx, 1)
        logo.layoutParams = LinearLayout.LayoutParams(parts.markBox, parts.markBox).apply { leftMargin = parts.inset }
        t.layoutParams = LinearLayout.LayoutParams(parts.word, parts.height).apply { rightMargin = parts.space }
        // Keep every label complete on narrow screens and at larger text scales.
        t.textScaleX = 1f
        val widest = listOf("Starting", "Working", "Your turn", "Say again", "Mic busy", "Listening", "Ready", "Done", "Stopped", "Ended")
            .maxOf { t.paint.measureText(it) }
        t.textScaleX = minOf(1f, (parts.word - dp(1)) / widest)
        dotView.layoutParams = LinearLayout.LayoutParams(parts.dot, parts.dot)
        stop.layoutParams = LinearLayout.LayoutParams(parts.stop, parts.stop)
        if (side != lastHoleSide) {
            h.removeAllViews()
            when (side) {
                CutoutPill.HoleSide.BETWEEN -> listOf(logo, t, spacer, dotView, stop)
                CutoutPill.HoleSide.LEFT_EDGE -> listOf(spacer, logo, t, dotView, stop)
                CutoutPill.HoleSide.RIGHT_EDGE -> listOf(logo, t, dotView, stop, spacer)
                CutoutPill.HoleSide.NONE -> listOf(logo, t, dotView, stop)
            }.forEach { h.addView(it) }
            lastHoleSide = side
        }
    }

    private fun pillWidth(plain: Boolean): Int {
        val pl = placement ?: return pillParts().plainWidth
        return pl.parts.plainWidth + if (plain) 0 else pl.holeGapPx
    }

    private fun pillX(w: Int, moved: Boolean): Int =
        if (moved) panelParams?.x ?: 0 else placement?.x ?: (realW() - w) / 2

    /** Reveal by widening a clip from the camera. No artwork moves through the black gap. */
    private fun fitPill(animate: Boolean) {
        val pv = panel ?: return
        val p = panelParams ?: return
        val pl = placement ?: return
        if (docked) return
        currentPillWidth = pillWidth(pillMovedByUser)
        p.width = currentPillWidth
        p.x = pillX(p.width, pillMovedByUser)
        val wm = getSystemService(WindowManager::class.java)
        try { wm.updateViewLayout(pv, p) } catch (_: Exception) {}
        widthAnim?.cancel(); widthAnim = null
        pv.clipBounds = null
        if (!animate || revealed || closing || flying) return
        revealed = true
        val centre = holeCentreInPill().toInt()
        val margin = pl.holeGapPx / 2
        pv.alpha = 1f
        widthAnim = android.animation.ValueAnimator.ofFloat(0f, 1f).apply {
            duration = 190; interpolator = ease
            addUpdateListener {
                val f = 1f - it.animatedFraction
                pv.clipBounds = if (f <= 0f) null else Rect(((centre - margin) * f).toInt(), 0,
                    p.width - ((p.width - centre - margin) * f).toInt(), pl.height)
            }
            start()
        }
    }

    /** A short fade keeps the mark and Stop anchored while the word changes. */
    private fun setWord(word: String) {
        val t = title ?: return
        if (word == shownWord) return
        shownWord = word
        t.animate().cancel()
        t.animate().alpha(0f).setDuration(65).withEndAction {
            t.text = word
            t.animate().alpha(1f).setDuration(135).setInterpolator(ease).start()
        }.start()
    }

    @android.annotation.SuppressLint("ClickableViewAccessibility")
    private fun makeDraggable(handle: View) {
        var downX = 0f; var downY = 0f; var startX = 0; var startY = 0; var moved = false
        val slop = android.view.ViewConfiguration.get(this).scaledTouchSlop
        val wm = getSystemService(WindowManager::class.java)
        handle.setOnTouchListener { _, e ->
            val p = panelParams ?: return@setOnTouchListener false
            when (e.actionMasked) {
                android.view.MotionEvent.ACTION_DOWN -> {
                    downX = e.rawX; downY = e.rawY; startX = p.x; startY = p.y; moved = false; true
                }
                android.view.MotionEvent.ACTION_MOVE -> {
                    val dx = e.rawX - downX; val dy = e.rawY - downY
                    if (moved || kotlin.math.abs(dx) > slop || kotlin.math.abs(dy) > slop) {
                        val pl = placement ?: return@setOnTouchListener true
                        moved = true
                        p.x = startX + dx.toInt()
                        // Preview below the status row. Test the intended drop position on release.
                        p.y = (startY + dy.toInt()).coerceIn(pl.clearTop, realScreen(wm).height() - pl.parts.height)
                        if (!pillMovedByUser) {
                            pillMovedByUser = true
                            layPill(CutoutPill.HoleSide.NONE)
                            fitPill(animate = false)
                        } else {
                            try { wm.updateViewLayout(panel, p) } catch (_: Exception) {}
                        }
                        if (!collapsed) placeCard()
                    }
                    true
                }
                android.view.MotionEvent.ACTION_UP, android.view.MotionEvent.ACTION_CANCEL -> {
                    when {
                        !moved -> if (e.actionMasked == android.view.MotionEvent.ACTION_UP) handle.performClick()
                        p.x < dp(6) -> dock(left = true, fromX = startX)
                        p.x + panelW > screenW - dp(6) -> dock(left = false, fromX = startX)
                        else -> homeIfOverLens((startY + (e.rawY - downY).toInt()).coerceAtLeast(0))
                    }
                    true
                }
                else -> false
            }
        }
    }

    /** Include the full black margin when testing a drop on the lens. */
    private fun onLens(x: Int, y: Int, w: Int, h: Int): Boolean {
        val pl = placement ?: return false
        val lens = pl.cutoutRect ?: return false
        val pad = pl.parts.holePad
        return Rect(x, y, x + w, y + h).intersects(lens.left - pad, lens.top - pad, lens.right + pad, lens.bottom + pad)
    }

    /** Nothing is ever drawn on the lens: a plain pill let go (or brought back) on top of the camera settles back
     *  round it instead. Anywhere else it stays where the user put it. */
    private fun homeIfOverLens(dropY: Int) {
        val pl = placement ?: return
        val p = panelParams ?: return
        if (!pillMovedByUser || !onLens(p.x, dropY, pl.parts.plainWidth, pl.parts.height)) return
        pillMovedByUser = false
        layPill(pl.holeSide)
        p.y = pl.y
        fitPill(animate = false)
        if (!collapsed) placeCard()
    }

    /** Tuck the pill away into a small round bubble at the side; a tap on the bubble brings it back. */
    private fun dock(left: Boolean, fromX: Int) {
        val p = panelParams ?: return
        val pv = panel ?: return
        if (docked) return
        docked = true
        widthAnim?.cancel(); widthAnim = null
        pv.clipBounds = null
        undockX = fromX.coerceIn(dp(8), maxOf(dp(8), screenW - panelW - dp(8)))
        hideCard()
        header?.visibility = View.GONE; dockTab?.visibility = View.VISIBLE
        val size = dp(BUBBLE_DP)
        p.width = size
        p.x = if (left) dp(6) else screenW - dp(6) - size
        val wm = getSystemService(WindowManager::class.java)
        p.y = p.y.coerceAtMost(realScreen(wm).height() - size)
        try { wm.updateViewLayout(pv, p) } catch (_: Exception) {}
        dockTab?.apply {
            alpha = 0f; scaleX = 0.85f; scaleY = 0.85f
            animate().alpha(1f).scaleX(1f).scaleY(1f).setDuration(180).setInterpolator(ease).start()
        }
    }

    /** The bubble: tap to open the pill, drag to move it (it snaps to the nearer side). */
    @android.annotation.SuppressLint("ClickableViewAccessibility")
    private fun makeBubble(): View {
        val size = dp(BUBBLE_DP)
        val wrap = FrameLayout(this).apply {
            layoutParams = LinearLayout.LayoutParams(size, size)
            background = GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM,
                intArrayOf(Color.parseColor("#1B1626"), Color.parseColor("#09080D"))).apply {
                shape = GradientDrawable.OVAL; setStroke(hair(), Color.parseColor("#40B79DFB"))
            }
            visibility = View.GONE
            contentDescription = "Glide is on. Opens the bar."
            setOnClickListener { undock() }
        }
        wrap.addView(markBox(), FrameLayout.LayoutParams(dp(PILL_DP), dp(PILL_DP), Gravity.CENTER))
        var downX = 0f; var downY = 0f; var startX = 0; var startY = 0; var moved = false
        val slop = android.view.ViewConfiguration.get(this).scaledTouchSlop
        val wm = getSystemService(WindowManager::class.java)
        wrap.setOnTouchListener { _, e ->
            val p = panelParams ?: return@setOnTouchListener false
            when (e.actionMasked) {
                android.view.MotionEvent.ACTION_DOWN -> {
                    downX = e.rawX; downY = e.rawY; startX = p.x; startY = p.y; moved = false
                    wrap.animate().scaleX(0.9f).scaleY(0.9f).setDuration(80).start(); true
                }
                android.view.MotionEvent.ACTION_MOVE -> {
                    val dx = e.rawX - downX; val dy = e.rawY - downY
                    if (moved || kotlin.math.abs(dx) > slop || kotlin.math.abs(dy) > slop) {
                        moved = true
                        pillMovedByUser = true
                        p.x = startX + dx.toInt()
                        val clear = placement?.clearTop ?: statusBarHeight()
                        p.y = (startY + dy.toInt()).coerceIn(clear, realScreen(wm).height() - size)
                        try { wm.updateViewLayout(panel, p) } catch (_: Exception) {}
                    }
                    true
                }
                android.view.MotionEvent.ACTION_UP, android.view.MotionEvent.ACTION_CANCEL -> {
                    wrap.animate().scaleX(1f).scaleY(1f).setDuration(120).start()
                    if (!moved && e.actionMasked == android.view.MotionEvent.ACTION_UP) wrap.performClick()
                    else {  // snap to the nearer side
                        p.x = if (p.x + size / 2 < screenW / 2) dp(6) else screenW - dp(6) - size
                        undockX = (if (p.x < screenW / 2) dp(8) else maxOf(dp(8), screenW - panelW - dp(8)))
                        try { wm.updateViewLayout(panel, p) } catch (_: Exception) {}
                    }
                    true
                }
                else -> false
            }
        }
        return wrap
    }

    private fun undock() {
        val p = panelParams ?: return
        val pv = panel ?: return
        if (!docked) return
        docked = false
        dockTab?.visibility = View.GONE; header?.visibility = View.VISIBLE
        layPill(CutoutPill.HoleSide.NONE)
        p.x = undockX.coerceIn(0, maxOf(0, realW() - pillWidth(true)))
        // A bubble against the top limit represents a drop in the status row.
        val pl = placement
        val dropY = if (pl != null && p.y == pl.clearTop) pl.y else p.y
        homeIfOverLens(dropY)
        if (pillMovedByUser) fitPill(animate = false)
        if (!collapsed) showCard()
        pv.alpha = 0f
        pv.animate().alpha(1f).setDuration(160).setInterpolator(ease).start()
    }

    /** The card sits just under the pill: centred on the screen while the pill is round the camera, under the pill
     *  wherever it was moved (above it in the lower half, if it wouldn't fit below). */
    private fun placeCard() {
        val root = cardRoot ?: return
        val cp = cardParams ?: return
        val p = panelParams ?: return
        val wm = getSystemService(WindowManager::class.java)
        val full = realScreen(wm)
        val pillH = if (pillMovedByUser) dp(PILL_DP) else placement?.height ?: dp(PILL_DP)
        val w = cp.width
        root.measure(View.MeasureSpec.makeMeasureSpec(w, View.MeasureSpec.EXACTLY),
            View.MeasureSpec.makeMeasureSpec(0, View.MeasureSpec.UNSPECIFIED))
        val pillCentre = p.x + currentPillWidth / 2
        cp.x = if (!pillMovedByUser) (full.width() - w) / 2 else (pillCentre - w / 2).coerceIn(0, maxOf(0, full.width() - w))
        val below = p.y + pillH + dp(2)  // with the card's own 6 dp top margin: 8 dp under the pill
        val above = p.y - root.measuredHeight + dp(4)
        val clear = placement?.clearTop ?: statusBarHeight()
        cp.y = if (below + root.measuredHeight > full.height() && above >= clear) above else below
        cardPivotX = (pillCentre - cp.x - dp(6)).toFloat()
        try { wm.updateViewLayout(root, cp) } catch (_: Exception) {}
    }

    private fun showCard() {
        placeCard()
        cardRoot?.alpha = 1f; cardRoot?.translationY = 0f
        cardRoot?.visibility = View.VISIBLE
        touchable(cardRoot, cardParams, true)
    }

    private fun hideCard() {
        cardRoot?.visibility = View.GONE
        touchable(cardRoot, cardParams, false)
    }

    /** Expand from the pill and stop intercepting touches as soon as the card closes. */
    private fun toggle(typing: Boolean = false) {
        val card = body ?: return
        collapsed = !collapsed
        card.animate().cancel()
        if (collapsed) {
            typing(false)
            touchable(cardRoot, cardParams, false)
            card.animate().alpha(0f).scaleX(0.94f).scaleY(0.86f).setDuration(130).setInterpolator(ease)
                .withEndAction { if (collapsed) hideCard() }.start()
        } else {
            showCard()
            card.pivotX = cardPivotX; card.pivotY = 0f
            card.alpha = 0f; card.scaleX = 0.9f; card.scaleY = 0.72f
            card.animate().alpha(1f).scaleX(1f).scaleY(1f).setDuration(210).setInterpolator(ease).start()
            if (typing) typing(true)
        }
        header?.contentDescription = "Glide is on. ${if (collapsed) "Opens" else "Closes"} the details."
    }

    fun setStep(text: String) = main.post {
        nowLine?.swap(text.ifBlank { "Ready" })
        when {
            WAITING.containsMatchIn(text) -> setMood("waiting")  // "Paused: waiting for you", "You took over: paused"
            IDLE.containsMatchIn(text) -> setMood("idle")  // "Waiting for your next instruction"
            text.isNotBlank() -> setMood("working")  // a new step
        }
    }

    /** The dot breathes violet while Viola works, turns amber when it is the user's turn, and dims when it is only ready;
     *  the pill's word says the same. */
    private fun setMood(m: String) = main.post {
        if (closing || panel == null) return@post
        mood = m
        beacon?.mood = m
        pillStop?.shape = if (m == "idle") "close" else "stop"
        if (session.isNotEmpty()) anchor?.keepScreenOn = true
        setWord(wordFor(m))
    }

    private fun touchable(v: View?, p: WindowManager.LayoutParams?, on: Boolean) {
        if (v == null || p == null) return
        p.flags = if (on) p.flags and WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE.inv()
                  else p.flags or WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE
        try { getSystemService(WindowManager::class.java).updateViewLayout(v, p) } catch (_: Exception) {}
    }

    private fun setPanelTouchable(on: Boolean) {
        touchable(panel, panelParams, on)
        touchable(cardRoot, cardParams, on && !collapsed && !docked)
    }

    /** Coordinate taps and swipes go under the pill and card: hide them for the gesture. */
    private fun withoutPanel(ms: Long, block: () -> Boolean): Boolean {
        val latch = java.util.concurrent.CountDownLatch(1)
        main.post {
            setPanelTouchable(false); panel?.visibility = View.INVISIBLE
            if (cardRoot?.visibility == View.VISIBLE) cardRoot?.visibility = View.INVISIBLE
            latch.countDown()
        }
        latch.await(300, java.util.concurrent.TimeUnit.MILLISECONDS)
        Thread.sleep(60)
        val ok = block()
        main.postDelayed({
            if (closing) return@postDelayed
            val cardOpen = !collapsed && !docked
            panel?.visibility = View.VISIBLE
            if (cardOpen) cardRoot?.visibility = View.VISIBLE
            setPanelTouchable(true)
            panel?.alpha = 0f; panel?.animate()?.alpha(1f)?.setDuration(150)?.start()
            if (cardOpen) { cardRoot?.alpha = 0f; cardRoot?.animate()?.alpha(1f)?.setDuration(150)?.start() }
        }, ms + 250)
        return ok
    }

    private fun label(pkg: String): String = try {
        packageManager.getApplicationLabel(packageManager.getApplicationInfo(pkg, 0)).toString()
    } catch (_: PackageManager.NameNotFoundException) { pkg }

    companion object {
        /** The running service, or null while the user hasn't switched it on. */
        @Volatile var instance: GlideService? = null
            private set
        /** The app's screen hears here when the service or the pill comes or goes. */
        var changed: (() -> Unit)? = null
        const val FLIGHT_MS = 430L
        private const val MAX_MS = 10 * 60_000L  // includes up to 5 min waiting for the user's yes on an order
        private const val IDLE_MS = 90_000L
        private const val MAX_NODES = 150
        private val DIGITS = Regex("\\d+")  // settle(): timers and counts changing don't mean the screen is busy
        private const val ON_GLASS = "#F4F1FF"       // text on the dark pill and card (the laptop bar's dark glass)
        private const val ON_GLASS_SOFT = "#C9C1E6"
        private const val CAPS = "#A99FD0"           // the card's small headings and the timer
        private const val PILL_DP = 40
        private const val BUBBLE_DP = PILL_DP * 13 / 10
        private const val PILL_MARK = "glide.png"
        // The pill's word, from the phrases the PC sends and the reasons a task ends with.
        private val WAITING = Regex("^paused\\b|\\bwaiting for you\\b|\\btook over\\b", RegexOption.IGNORE_CASE)
        private val IDLE = Regex("\\bnext instruction\\b|\\bwaiting for what\\b|^ready\\b", RegexOption.IGNORE_CASE)
        private val MOVED = setOf(AccessibilityEvent.TYPE_VIEW_CLICKED, AccessibilityEvent.TYPE_VIEW_LONG_CLICKED, AccessibilityEvent.TYPE_VIEW_TEXT_CHANGED, AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED)
        private const val SWIPES = "Refused: in this app a sideways swipe can delete or archive a message. Open it and use its buttons."
        private val DONE = Regex("^done\\b", RegexOption.IGNORE_CASE)
        private val STOPPED = Regex("\\bstopped\\b", RegexOption.IGNORE_CASE)

        fun blocked(pkg: String) = pkg == "com.android.settings" || Money.app(pkg)

        private val PAYMENT = Regex("\\b(upi|pay now|pay ₹|pay rs|pay using|credit card|debit card|net ?banking|wallet|emi\\b|add (a |new )?card|gpay|google pay|phonepe|paytm|bhim|amazon pay|cvv)", RegexOption.IGNORE_CASE)
        private val COD = Regex("cash on delivery|pay on delivery|\\bcod\\b", RegexOption.IGNORE_CASE)
        private val ORDER = Regex("place (your )?order|confirm (the )?order|buy now|complete (the )?order|order now|proceed to pay|continue to payment|pay & place|swipe to pay", RegexOption.IGNORE_CASE)
        private val SEARCH = Regex("search|find|address|\\burl\\b", RegexOption.IGNORE_CASE)  // typed into anew each time
        private val BILL = Regex("₹|\\brs\\b|\\$|€|£|total|deliver|address|cash on|\\bcod\\b|\\bpay|qty|quantity", RegexOption.IGNORE_CASE)
        private val SECRET = Regex("password|passcode|\\botp\\b|one.time|\\bpin\\b|cvv|card number|expiry|upi id", RegexOption.IGNORE_CASE)
    }
}


/** The full-screen stand-in: invisible, except for the bubble on its way from the button to the camera. */
private class Flight(context: Context) : View(context) {
    var bubble: Bitmap? = null
    private val dark = android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG).apply { color = Color.BLACK }
    private val glow = android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG)
    private val soft = android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG or android.graphics.Paint.FILTER_BITMAP_FLAG)
    private val at = PointF(); private var r = 0f; private var t = 0f
    private val box = android.graphics.RectF(); private val seen = IntArray(2)

    fun move(from: PointF, to: PointF, k: Float, r0: Float, r1: Float) {
        t = k; r = r0 + (r1 - r0) * k
        val bend = (to.x - from.x) * 0.25f + width * 0.10f * (1 - k)  // a slight curve, not a straight line
        val u = 1 - k; val mx = (from.x + to.x) / 2 + bend; val my = (from.y + to.y) / 2
        at.set(u * u * from.x + 2 * u * k * mx + k * k * to.x, u * u * from.y + 2 * u * k * my + k * k * to.y)
        invalidate()
    }

    fun land() { bubble = null; r = 0f; invalidate() }

    override fun onDraw(canvas: android.graphics.Canvas) {
        if (r <= 0f) return
        getLocationOnScreen(seen)
        val x = at.x - seen[0]; val y = at.y - seen[1]
        glow.shader = android.graphics.RadialGradient(x, y, r * 1.9f, intArrayOf(Color.argb((130 * (1 - t)).toInt() + 20, 178, 163, 238), Color.TRANSPARENT), null, android.graphics.Shader.TileMode.CLAMP)
        canvas.drawCircle(x, y, r * 1.9f, glow)
        canvas.drawCircle(x, y, r, dark)
        bubble?.let { box.set(x - r * 0.68f, y - r * 0.68f, x + r * 0.68f, y + r * 0.68f); canvas.drawBitmap(it, null, box, soft) }
    }
}

/** The live dot in the pill: breathes violet while Viola works and amber when it is the user's turn; still and dim when
 *  it is only ready (or stopped), green when done. */
private class PulseDot(context: Context) : View(context) {
    var mood = "thinking"
        set(v) { field = v; if (alive()) anim.resume() else anim.pause(); invalidate() }
    private val paint = android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG)
    private val anim = android.animation.ValueAnimator.ofFloat(0f, 1f).apply {
        duration = 1400; repeatCount = android.animation.ValueAnimator.INFINITE
        repeatMode = android.animation.ValueAnimator.REVERSE
        interpolator = android.view.animation.AccelerateDecelerateInterpolator(); addUpdateListener { invalidate() }
    }
    init { importantForAccessibility = IMPORTANT_FOR_ACCESSIBILITY_NO }
    private fun alive() = mood == "working" || mood == "thinking" || mood == "waiting"
    override fun onAttachedToWindow() { super.onAttachedToWindow(); anim.start(); if (!alive()) anim.pause() }
    override fun onDetachedFromWindow() { anim.cancel(); super.onDetachedFromWindow() }
    override fun onDraw(canvas: android.graphics.Canvas) {
        val color = when (mood) {
            "waiting" -> "#FBBF24"; "done" -> "#4ADE80"; "idle", "stopped", "ended" -> "#8E86A8"; else -> "#A78BFA"
        }
        val cx = width / 2f; val cy = height / 2f; val r = minOf(width, height) / 4f
        val k = if (alive()) (anim.animatedValue as? Float ?: 0f) else 0f
        paint.color = Color.parseColor(color)
        if (mood != "idle" && mood != "stopped" && mood != "ended") {  // a soft glow round it
            paint.alpha = (255 * (0.10f + 0.12f * k)).toInt(); canvas.drawCircle(cx, cy, r * (1.7f + 0.3f * k), paint)
            paint.alpha = (255 * (0.22f + 0.18f * k)).toInt(); canvas.drawCircle(cx, cy, r * 1.35f, paint)
        }
        paint.alpha = 255; canvas.drawCircle(cx, cy, r * (0.95f + 0.1f * k), paint)
    }
}


/** The pill's button: a square stops the task, a cross closes Glide, a mint tick says it is done. */
private class StopButton(context: Context) : View(context) {
    var shape = "close"
        set(v) { field = v; contentDescription = if (v == "stop") "Stop" else "Close Glide"; invalidate() }
    private val done get() = shape == "tick"
    private val paint = android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG)
    private val tick = Path()

    override fun onDraw(canvas: android.graphics.Canvas) {
        val cx = width / 2f
        val cy = height / 2f
        val size = minOf(width, height).toFloat()
        paint.style = android.graphics.Paint.Style.FILL
        paint.color = Color.parseColor(if (done) "#A7F3D0" else "#D4BEFF")
        canvas.drawCircle(cx, cy, size * 0.375f, paint)
        paint.color = Color.parseColor("#20152F")
        if (done) {
            paint.style = android.graphics.Paint.Style.STROKE
            paint.strokeWidth = size / 16f
            paint.strokeCap = android.graphics.Paint.Cap.ROUND; paint.strokeJoin = android.graphics.Paint.Join.ROUND
            tick.reset()
            tick.moveTo(cx - size * 0.15f, cy)
            tick.lineTo(cx - size * 0.0375f, cy + size * 0.1f)
            tick.lineTo(cx + size * 0.15f, cy - size * 0.1f)
            canvas.drawPath(tick, paint)
        } else if (shape == "close") {
            paint.style = android.graphics.Paint.Style.STROKE; paint.strokeWidth = size / 18f; paint.strokeCap = android.graphics.Paint.Cap.ROUND
            val q = size * 0.115f
            canvas.drawLine(cx - q, cy - q, cx + q, cy + q, paint); canvas.drawLine(cx + q, cy - q, cx - q, cy + q, paint)
        } else {
            val q = size * 0.1375f
            canvas.drawRoundRect(cx - q, cy - q, cx + q, cy + q, size / 20f, size / 20f, paint)
        }
    }
}


/** A lavender disc with an arrow. */
class SendButton(context: Context) : View(context) {
    private val paint = android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG)

    override fun onDraw(canvas: android.graphics.Canvas) {
        val cx = width / 2f; val cy = height / 2f; val s = minOf(width, height).toFloat()
        paint.style = android.graphics.Paint.Style.FILL; paint.color = Color.parseColor("#D4BEFF"); canvas.drawCircle(cx, cy, s / 2, paint)
        paint.style = android.graphics.Paint.Style.STROKE; paint.color = Color.parseColor("#20152F"); paint.strokeWidth = s / 15f
        paint.strokeCap = android.graphics.Paint.Cap.ROUND
        canvas.drawLine(cx, cy + s * .19f, cx, cy - s * .19f, paint)
        canvas.drawLine(cx, cy - s * .19f, cx - s * .15f, cy - s * .03f, paint); canvas.drawLine(cx, cy - s * .19f, cx + s * .15f, cy - s * .03f, paint)
    }
}
