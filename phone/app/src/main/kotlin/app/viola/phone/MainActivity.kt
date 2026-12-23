package app.viola.phone

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.graphics.PointF
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.view.Gravity
import android.view.View
import android.view.WindowInsets
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import com.google.zxing.integration.android.IntentIntegrator
import org.json.JSONObject

/** Viola on the phone: connect to the PC, start Glide, and the same chats and History as on the PC. */
class MainActivity : Activity() {
    private companion object {
        const val MIC = 7
        const val NO_KEY = "Glide needs one free key first. On your PC, open Viola, Settings, Your AI, and add a Gemini or Groq key. Without it Glide can't hear you or do tasks."
    }
    private lateinit var ui: Ui
    private lateinit var stage: FrameLayout
    private var shown = ""  // connect, allow, home, chat, settings
    private var thread = ""
    private var title = ""
    private var skipAllow = false
    private var list: LinearLayout? = null
    private var scroll: ScrollView? = null
    private var dot: View? = null
    private var place: TextView? = null
    private var keyless: TextView? = null
    private var unhear: (() -> Unit)? = null
    private var unwatch: (() -> Unit)? = null

    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        ui = Ui(this)
        skipAllow = getPreferences(MODE_PRIVATE).getBoolean("skip", false)
        stage = FrameLayout(this).apply { setBackgroundColor(Ui.GROUND) }
        setContentView(stage)
        if (Build.VERSION.SDK_INT >= 30) {
            window.setDecorFitsSystemWindows(false)
            stage.setOnApplyWindowInsetsListener { v, all ->
                val i = all.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout() or WindowInsets.Type.ime())
                v.setPadding(i.left, i.top, i.right, i.bottom); WindowInsets.CONSUMED
            }
        } else stage.fitsSystemWindows = true
        if (Build.VERSION.SDK_INT >= 33) onBackInvokedDispatcher.registerOnBackInvokedCallback(0) { back() }
    }

    override fun onStart() {
        super.onStart()
        Link.hold(this, "app")
        unhear = Link.listen { _, msg -> msg.optJSONObject("event")?.let { e -> runOnUiThread { news(e) } } }
        unwatch = Link.watch { linked() }
        GlideService.changed = { runOnUiThread { if (shown == "allow" || shown == "home" || shown == "settings") route(true) } }
        route(shown.isEmpty() || shown == "allow" || shown == "connect" || shown == "home")
        if (shown == "chat") load()
        if (Link.state == Link.State.ON && noKey()) Link.hello()  // a key may have been added on the PC since
        offered()
    }

    override fun onNewIntent(intent: Intent) { super.onNewIntent(intent); setIntent(intent); stage.post { offered() } }  // onStart doesn't come when the app was in front already

    /** A pairing code that came as a link: from the camera app, but any app or page could send one, so ask. */
    private fun offered() {
        if (intent?.getBooleanExtra("mic", false) == true) { intent.removeExtra("mic"); if (Voice.allowed(this)) GlideService.instance?.listen() else askMic(null); return }
        val text = intent?.dataString ?: return
        intent.data = null
        val pc = Wire.read(text)?.pc ?: return
        AlertDialog.Builder(this).setTitle("Connect to $pc?").setMessage("Only if you just scanned the code on your own PC. That PC can then use Glide on this phone.")
            .setPositiveButton("Connect") { _, _ -> paired(text) }.setNegativeButton("Cancel", null).show()
    }

    override fun onStop() {
        unhear?.invoke(); unwatch?.invoke(); GlideService.changed = null
        Link.release("app")
        super.onStop()
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() = back()

    private fun back() { if (shown == "chat" || shown == "settings") { shown = ""; route(true) } else moveTaskToBack(true) }

    /** The screen that is due: first connect, then the permission, then home. */
    private fun route(again: Boolean) {
        if (!again) return linked()
        when {
            Pairing.load(this) == null -> connect()
            shown == "settings" -> settings()
            shown == "chat" -> {}
            GlideService.instance == null && (!skipAllow || Money.aside(this)) -> allow()
            else -> home()
        }
        linked()
    }

    private fun put(name: String, view: View) {
        val fresh = shown != name
        shown = name
        stage.removeAllViews(); stage.addView(view)
        if (fresh) { view.alpha = 0f; view.translationY = ui.dp(10).toFloat(); view.animate().alpha(1f).translationY(0f).setDuration(190).setInterpolator(Ui.EASE).withLayer().start() }
    }

    // --- First: connect, and the permission ------------------------------------------------------------------------

    private fun connect(problem: String = "") = put("connect", ui.page {
        addView(ui.mark(84), ui.lp(84, 84, top = 40))
        addView(ui.text("Viola on your phone", 26f, Ui.INK, bold = true), ui.lp(-1, -2, top = 22))
        addView(ui.text("Tell Viola what to do and watch Glide do it, on this phone or on your PC. Your chats stay on your PC.", 15.5f, Ui.SOFT), ui.lp(-1, -2, top = 8))
        listOf("Open Viola on your PC.", "Press Connect a phone, at the top right of its window.", "Scan the code it shows. Both have to be on the same Wi-Fi.").forEachIndexed { i, t ->
            addView(ui.row(ui.text("${i + 1}", 15f, Ui.LILAC, bold = true), ui.text(t, 15.5f, Ui.INK)), ui.lp(-1, -2, top = if (i == 0) 30 else 14))
        }
        if (problem.isNotEmpty()) addView(ui.text(problem, 14.5f, Ui.AMBER), ui.lp(-1, -2, top = 20))
        addView(ui.button("Scan the code", true) { scan() }, ui.lp(-1, 52, top = 34))
        addView(ui.button("Type the code instead", false) { typeCode() }, ui.lp(-1, 48, top = 8))
    })

    @Suppress("DEPRECATION")
    private fun scan() = IntentIntegrator(this).setCaptureActivity(ScanActivity::class.java).setDesiredBarcodeFormats(IntentIntegrator.QR_CODE)
        .setPrompt("Point the camera at the code on your PC").setBeepEnabled(false).setOrientationLocked(true).initiateScan()

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(request: Int, result: Int, data: Intent?) {
        val got = IntentIntegrator.parseActivityResult(request, result, data)
        if (got?.contents != null) paired(got.contents)
        else if (data?.getBooleanExtra("MISSING_CAMERA_PERMISSION", false) == true && Pairing.load(this) == null)
            connect("Viola isn't allowed to use the camera. Allow it in the phone's settings, Apps, Viola, Permissions, or scan the code with the phone's own camera app.")
        else @Suppress("DEPRECATION") super.onActivityResult(request, result, data)
    }

    private fun typeCode() {
        val f = EditText(this).apply { hint = "viola://pair?…"; contentDescription = "Pairing code"; inputType = android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS or android.text.InputType.TYPE_TEXT_FLAG_MULTI_LINE }
        AlertDialog.Builder(this).setTitle("Pairing code").setView(FrameLayout(this).apply { setPadding(ui.dp(20), ui.dp(8), ui.dp(20), 0); addView(f) })
            .setPositiveButton("Connect") { _, _ -> paired(f.text.toString()) }.setNegativeButton("Cancel", null).show()
    }

    private fun paired(text: String) { val wrong = Link.pair(text); if (wrong != null) connect(wrong) else { shown = ""; route(true) } }

    private fun allow() = put("allow", ui.page {
        addView(ui.mark(64), ui.lp(64, 64, top = 40))
        val aside = Money.aside(context)
        addView(ui.text(if (aside) "Glide is off, so you can pay" else "Turn on Viola Glide", 25f, Ui.INK, bold = true), ui.lp(-1, -2, top = 22))
        addView(ui.text(if (aside) "You opened a payment or bank app. Those refuse to pay while Viola may use the screen, so it switched its access off. When you have finished, switch it on again:"
            else "One switch in Android's Accessibility settings lets Viola tap and scroll for you.", 15.5f, Ui.SOFT), ui.lp(-1, -2, top = 6))
        val apps = if (Build.MANUFACTURER.equals("samsung", true)) "Installed apps" else "Downloaded apps (or Installed apps)"
        for ((i, step) in listOf("Press Open Accessibility settings below.", "Press $apps, at the bottom of the list or near it.", "Press Viola Glide.",
            "Switch it on, then press Allow.").withIndex()) addView(LinearLayout(context).apply {
            gravity = Gravity.CENTER_VERTICAL
            addView(ui.text("${i + 1}", 14f, Ui.INK, bold = true).apply { gravity = Gravity.CENTER; background = ui.shape(Ui.PANEL, 14) }, ui.lp(28, 28))
            addView(ui.text(step, 15.5f, Ui.INK), LinearLayout.LayoutParams(0, -2, 1f).apply { marginStart = ui.dp(12) })
        }, ui.lp(-1, -2, top = if (i == 0) 20 else 12))
        addView(ui.button("Open Accessibility settings", true) { openSwitch() }, ui.lp(-1, 52, top = 24))
        addView(ui.text("Come back here afterwards. Viola goes on by itself.", 14f, Ui.SOFT), ui.lp(-1, -2, top = 10))
        for ((a, b) in listOf("Only for your tasks" to "Viola reads the screen and taps for you while a task runs. The bar at the top shows it, with a Stop button.",
            "Never your money or passwords" to "It stops in payment, bank and settings apps, and asks for your fingerprint before private apps like WhatsApp or mail.",
            "When you pay" to "UPI and bank apps refuse to pay while such a service is on. Glide switches itself off when you open one; afterwards you switch it on again here.")) {
            addView(ui.text(a, 15.5f, Ui.INK, bold = true), ui.lp(-1, -2, top = 20)); addView(ui.text(b, 14.5f, Ui.SOFT), ui.lp(-1, -2, top = 3))
        }
        if (Build.VERSION.SDK_INT >= 33) {
            addView(ui.text("Is Viola Glide grey, or does Android say \"Restricted setting\"?", 15.5f, Ui.INK, bold = true), ui.lp(-1, -2, top = 20))
            addView(ui.text("Press Open App info below, then the three dots at the top right, then Allow restricted settings. After that, do the 4 steps again.", 14.5f, Ui.SOFT), ui.lp(-1, -2, top = 3))
        }
        if (Build.VERSION.SDK_INT >= 33) addView(ui.button("Open App info", false) { startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:$packageName"))) }, ui.lp(-1, 48, top = 10))
        addView(ui.button("Not now", false) { skipAllow = true; Money.aside(this@MainActivity, false); getPreferences(MODE_PRIVATE).edit().putBoolean("skip", true).apply(); route(true) }, ui.lp(-1, 48, top = 2))
    })

    /** Android's Accessibility page; phones that know how to, also show where Viola Glide is. */
    private fun openSwitch() {
        val me = android.content.ComponentName(this, GlideService::class.java).flattenToString()
        startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS).putExtra(":settings:fragment_args_key", me)
            .putExtra(":settings:show_fragment_args", Bundle().apply { putString(":settings:fragment_args_key", me) }))
    }

    // --- Home ---------------------------------------------------------------------------------------------------------

    private fun home() {
        val rows = ui.column()
        put("home", ui.column {
            addView(LinearLayout(context).apply {
                gravity = Gravity.CENTER_VERTICAL; setPadding(ui.dp(20), ui.dp(10), ui.dp(10), ui.dp(4))
                addView(ui.text("Viola", 22f, Ui.INK, bold = true))
                dot = ui.dot().also { addView(it, ui.lp(8, 8, left = 14)) }
                place = ui.text("", 13.5f, Ui.SOFT).apply { maxLines = 1; ellipsize = android.text.TextUtils.TruncateAt.END }.also { addView(it, LinearLayout.LayoutParams(0, -2, 1f).apply { marginStart = ui.dp(7) }) }
                addView(ui.icon("gear", "Settings") { settings() }, ui.lp(46, 46))
            })
            addView(LinearLayout(context).apply {
                orientation = LinearLayout.VERTICAL; background = ui.shape(Ui.PANEL, 20); setPadding(ui.dp(18), ui.dp(18), ui.dp(18), ui.dp(18))
                addView(LinearLayout(context).apply {
                    gravity = Gravity.CENTER_VERTICAL
                    addView(ui.mark(46), ui.lp(46, 46))
                    addView(ui.column { addView(ui.text("Glide", 18f, Ui.INK, bold = true)); addView(ui.text("Say it once. It does the tapping.", 14f, Ui.SOFT), ui.lp(-1, -2, top = 1)) }, LinearLayout.LayoutParams(0, -2, 1f).apply { marginStart = ui.dp(14) })
                })
                addView(ui.button("Start Glide", true) { v -> start(v) }, ui.lp(-1, 52, top = 16))
            }, ui.lp(-1, -2, left = 14, right = 14, top = 10))
            addView(ui.text(NO_KEY, 14.5f, Ui.INK).apply {
                background = ui.shape(Ui.PANEL, 16); setPadding(ui.dp(16), ui.dp(13), ui.dp(16), ui.dp(13)); visibility = View.GONE; keyless = this
            }, ui.lp(-1, -2, left = 14, right = 14, top = 10))
            addView(ui.text("History", 13.5f, Ui.SOFT, bold = true), ui.lp(-1, -2, left = 22, top = 22, bottom = 4))
            addView(ScrollView(context).apply { isVerticalScrollBarEnabled = false; addView(rows) }, LinearLayout.LayoutParams(-1, 0, 1f))
            addView(ui.composer("Message Viola") { say(it) }, ui.lp(-1, -2, left = 12, right = 12, top = 6, bottom = 10))
        })
        list = rows
        load()
    }

    /** The PC said it has no Gemini or Groq key: Glide could open, but not hear or do anything. */
    private fun noKey() = Link.about.has("ready") && !Link.about.optBoolean("ready")

    private fun start(button: View, asked: Boolean = false) {
        if (Link.state == Link.State.ON && noKey()) {
            android.widget.Toast.makeText(this, NO_KEY, android.widget.Toast.LENGTH_LONG).show()
            Link.hello(); return
        }
        val s = GlideService.instance
        if (s == null) { shown = ""; allow(); return }
        if (!asked && !Voice.allowed(this)) return askMic(button)
        val at = IntArray(2); button.getLocationOnScreen(at)
        s.open(PointF(at[0] + button.width / 2f, at[1] + button.height / 2f))
        stage.postDelayed({ moveTaskToBack(true) }, 90)
    }

    /** Start Glide, or the microphone in its bar: Android asks once whether Viola may listen. Glide starts either way. */
    private fun askMic(button: View?) {
        from = button
        requestPermissions(arrayOf(android.Manifest.permission.RECORD_AUDIO), MIC)
    }

    override fun onRequestPermissionsResult(request: Int, names: Array<out String>, got: IntArray) {
        super.onRequestPermissionsResult(request, names, got)
        if (request != MIC) return
        val button = from; from = null
        if (button != null) start(button, asked = true)
        else if (Voice.allowed(this)) { GlideService.instance?.listen(); moveTaskToBack(true) }
        else AlertDialog.Builder(this).setMessage("Android doesn't let Viola use the microphone. Allow it under App info, Permissions, Microphone.")
            .setPositiveButton("App info") { _, _ -> startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:$packageName"))) }.setNegativeButton("Not now", null).show()
    }
    private var from: View? = null

    /** What is on the screen now, fetched again. */
    private fun load() {
        val where = shown; val which = thread
        if (where == "home") Link.ask("threads") { got -> if (shown == "home") histories(got) }
        else if (where == "chat" && which.isNotEmpty()) Link.ask("messages", "thread" to which) { got -> if (shown == "chat" && thread == which) bubbles(got) }
    }

    private fun histories(got: JSONObject) {
        val box = list ?: return
        if (got.has("error")) { if (box.childCount == 0) box.addView(ui.text("Your chats show here once your PC is connected.", 14.5f, Ui.SOFT), ui.lp(-1, -2, left = 22, right = 22, top = 6)); return }
        val now = got.toString()
        if (box.tag == now) return  // the same list again: nothing to draw
        val rows = got.optJSONArray("threads").rows()
        val step = if (box.childCount == 0) 12 else maxOf(1, rows.size)  // a list that is there changes in one go: it keeps its place
        box.tag = now; box.removeAllViews()
        if (rows.isEmpty()) box.addView(ui.text("Nothing yet. Start Glide, or write below.", 14.5f, Ui.SOFT), ui.lp(-1, -2, left = 22, right = 22, top = 6))
        // The first time a screenful at a time, one part per frame: a long History must not hold up the page that is just coming in.
        fun add(from: Int) { if (box.tag != now) return; val to = minOf(rows.size, from + step); for (i in from until to) { val r = rows[i]; box.addView(ui.item(r.optString("title"), r.optString("last").replace("**", ""), r.optString("kind") == "glide", {
            openChat(r.optString("id"), r.optString("title"))
        }) {
            AlertDialog.Builder(this).setTitle("Delete this from the History?").setMessage("It is deleted on your PC too.")
                .setPositiveButton("Delete") { _, _ -> Link.ask("remove", "thread" to r.optString("id")) { load() } }.setNegativeButton("Keep", null).show()
        }) }; if (to < rows.size) box.postOnAnimation { add(to) } }
        add(0)
    }

    // --- A chat -------------------------------------------------------------------------------------------------------

    private fun openChat(id: String, name: String) {
        thread = id; title = name
        val rows = ui.column { setPadding(ui.dp(16), ui.dp(4), ui.dp(16), ui.dp(12)) }
        val sc = ScrollView(this).apply { isVerticalScrollBarEnabled = false; isFillViewport = true; addView(rows) }
        put("chat", ui.column {
            addView(LinearLayout(context).apply {
                gravity = Gravity.CENTER_VERTICAL; setPadding(ui.dp(6), ui.dp(6), ui.dp(16), ui.dp(4))
                addView(ui.icon("back", "Back") { back() }, ui.lp(46, 46))
                addView(ui.text(name, 17f, Ui.INK, bold = true).apply { maxLines = 1; ellipsize = android.text.TextUtils.TruncateAt.END }, LinearLayout.LayoutParams(0, -2, 1f).apply { marginStart = ui.dp(4) })
            })
            addView(sc, LinearLayout.LayoutParams(-1, 0, 1f))
            addView(ui.composer("Message Viola") { say(it) }, ui.lp(-1, -2, left = 12, right = 12, top = 6, bottom = 10))
        })
        list = rows; scroll = sc
        load()
    }

    private fun bubbles(got: JSONObject) {
        val box = list ?: return
        if (got.has("error")) return bubble(false, got.optString("error"))
        val now = got.toString()
        if (box.tag == now) return
        box.removeAllViews()
        for (m in got.optJSONArray("messages").rows()) bubble(m.optString("who") == "you", m.optString("text"), m.optJSONArray("steps").rows().map { it.optString("label") }, last = false)
        box.tag = now
        scroll?.post { scroll?.fullScroll(View.FOCUS_DOWN) }  // once, not for every message
    }

    private fun bubble(mine: Boolean, text: String, steps: List<String> = emptyList(), last: Boolean = true) {
        val box = list ?: return
        box.tag = null
        box.findViewWithTag<View>("wait")?.let { box.removeView(it) }
        if (steps.isNotEmpty()) box.addView(ui.text(steps.takeLast(12).joinToString("  ·  "), 12.5f, Ui.DIM), ui.lp(-1, -2, top = 10))
        box.addView(ui.bubble(mine, text.replace("**", "")), LinearLayout.LayoutParams(-2, -2).apply { gravity = if (mine) Gravity.END else Gravity.START; topMargin = ui.dp(if (steps.isEmpty()) 10 else 4); if (mine) marginStart = ui.dp(48) else marginEnd = ui.dp(24) })
        if (last) scroll?.post { scroll?.fullScroll(View.FOCUS_DOWN) }
    }

    private fun say(text: String) {
        val fresh = shown == "home"
        if (fresh) openChat("", text.split(' ').take(8).joinToString(" "))
        bubble(true, text)
        list?.addView(ui.text("Thinking…", 14f, Ui.DIM).apply { tag = "wait" }, ui.lp(-1, -2, top = 10))
        Link.ask("say", "text" to text, "thread" to thread) { got ->
            if (got.has("error")) bubble(false, got.optString("error")) else if (thread.isEmpty()) thread = got.optString("thread")
        }
    }

    private fun news(e: JSONObject) {
        when (e.optString("kind")) {
            "message" -> if (shown == "chat" && e.optString("thread") == thread && e.optString("who") == "viola") bubble(false, e.optString("text"), e.optJSONArray("steps").rows().map { it.optString("label") })
                else if (shown == "home") load()
            "threads" -> if (shown == "home") load()
        }
    }

    private var was = Link.State.UNPAIRED

    /** The line that says whether the PC is there. */
    private fun linked() {
        val s = Link.state
        dot?.background = ui.shape(when (s) { Link.State.ON -> Ui.GREEN; Link.State.REFUSED -> Ui.RED; else -> Ui.AMBER }, 4)
        place?.text = when (s) { Link.State.ON -> Link.pc; Link.State.REFUSED -> "Disconnected on your PC. Pair again."; else -> "Looking for ${Link.pc.ifEmpty { "your PC" }}" }
        keyless?.visibility = if (s == Link.State.ON && noKey()) View.VISIBLE else View.GONE
        if (s == Link.State.ON && was != s) load()
        was = s
    }

    // --- Settings -----------------------------------------------------------------------------------------------------

    private fun settings() {
        put("settings", ui.page {
            setPadding(ui.dp(20), 0, ui.dp(20), ui.dp(24))
            addView(LinearLayout(context).apply {
                gravity = Gravity.CENTER_VERTICAL
                addView(ui.icon("back", "Back") { back() }, ui.lp(46, 46, left = -14)); addView(ui.text("Settings", 20f, Ui.INK, bold = true))
            }, ui.lp(-1, -2, top = 6))
            val on = GlideService.instance != null
            addView(ui.card("Glide on this phone", if (on) "On. Viola may use this screen for your tasks. It switches itself off when you open a UPI or bank app. If one still refuses to pay, switch it off here and restart the phone." else "Off. Viola can't use this screen.") {
                addView(ui.button(if (on) "Switch it off" else "Switch it on", !on) { if (on) { GlideService.instance?.disableSelf() } else { shown = ""; allow() } }, ui.lp(-1, 48, top = 14))
            }, ui.lp(-1, -2, top = 14))
            addView(ui.card("Your PC", "${Link.pc}: " + when (Link.state) { Link.State.ON -> "connected."; Link.State.REFUSED -> "it no longer knows this phone. Pair again."; else -> "not found right now. Is Viola open there, on the same Wi-Fi?" }) {
                addView(ui.button("Pair again", false) { scan() }, ui.lp(-1, 48, top = 14))
                addView(ui.button("Disconnect this phone", false) { Link.unpair(); shown = ""; route(true) }, ui.lp(-1, 48, top = 6))
            }, ui.lp(-1, -2, top = 14))
            addView(ui.text("Your chats are kept on your PC. This phone keeps only the pairing. The link between them is encrypted. What Glide reads on this screen goes to your PC and from there to your AI provider.", 13.5f, Ui.DIM), ui.lp(-1, -2, top = 20))
        })
    }
}
