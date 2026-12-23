package app.viola.phone

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.content.res.ColorStateList
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.View
import android.view.animation.PathInterpolator
import android.view.inputmethod.EditorInfo
import android.widget.Button
import android.widget.EditText
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView

/** The look of the app, the same as Viola's window on the PC, in plain Android views. */
class Ui(private val ctx: Context) {
    fun dp(v: Int) = (v * ctx.resources.displayMetrics.density).toInt()

    fun lp(w: Int, h: Int, left: Int = 0, top: Int = 0, right: Int = 0, bottom: Int = 0) =
        LinearLayout.LayoutParams(if (w > 0) dp(w) else w, if (h > 0) dp(h) else h).apply { setMargins(dp(left), dp(top), dp(right), dp(bottom)) }

    fun shape(color: Int, radius: Int, line: Int = 0) = GradientDrawable().apply { cornerRadius = dp(radius).toFloat(); setColor(color); if (line != 0) setStroke(maxOf(1, dp(1)), line) }

    private fun pressable(color: Int, radius: Int, line: Int = 0) = RippleDrawable(ColorStateList.valueOf(Color.parseColor("#33FFFFFF")), shape(color, radius, line), shape(Color.WHITE, radius))

    fun column(fill: LinearLayout.() -> Unit = {}) = LinearLayout(ctx).apply { orientation = LinearLayout.VERTICAL; fill() }

    fun page(fill: LinearLayout.() -> Unit) = ScrollView(ctx).apply {
        isVerticalScrollBarEnabled = false; isFillViewport = true
        addView(column { setPadding(dp(26), 0, dp(26), dp(24)); fill() })
    }

    fun text(s: String, size: Float, color: Int, bold: Boolean = false) = TextView(ctx).apply {
        text = s; textSize = size; setTextColor(color); setLineSpacing(dp(2).toFloat(), 1f)
        if (bold) typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
    }

    fun row(a: View, b: View) = LinearLayout(ctx).apply { addView(a, lp(26, -2)); addView(b, LinearLayout.LayoutParams(0, -2, 1f)) }

    fun mark(size: Int) = ImageView(ctx).apply {
        setImageBitmap(glide ?: ctx.assets.open("glide.png").use { BitmapFactory.decodeStream(it) }.also { glide = it })
        scaleType = ImageView.ScaleType.FIT_CENTER; importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        layoutParams = lp(size, size)
    }

    fun button(label: String, main: Boolean, onTap: (View) -> Unit) = Button(ctx, null, 0).apply {
        text = label; textSize = 15.5f; gravity = Gravity.CENTER; isAllCaps = false; isClickable = true; isFocusable = true; stateListAnimator = null
        typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
        setTextColor(if (main) Color.parseColor("#242032") else INK)
        background = pressable(if (main) LILAC else Color.TRANSPARENT, 14, if (main) 0 else Color.parseColor("#40414A"))
        setOnClickListener { performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY); onTap(it) }
    }

    fun dot() = View(ctx)

    fun card(title: String, about: String, fill: LinearLayout.() -> Unit) = column {
        background = shape(PANEL, 18); setPadding(dp(18), dp(16), dp(18), dp(16))
        addView(text(title, 16.5f, INK, true)); addView(text(about, 14.5f, SOFT), lp(-1, -2, top = 4)); fill()
    }

    fun item(title: String, last: String, glide: Boolean, onTap: () -> Unit, onHold: () -> Unit) = LinearLayout(ctx).apply {
        gravity = Gravity.CENTER_VERTICAL; setPadding(dp(22), dp(10), dp(18), dp(10)); background = pressable(Color.TRANSPARENT, 0)
        if (glide) addView(mark(20), lp(20, 20, right = 12))
        addView(column {
            addView(text(title, 15.5f, INK).apply { maxLines = 1; ellipsize = android.text.TextUtils.TruncateAt.END })
            if (last.isNotBlank()) addView(text(last.replace('\n', ' '), 13.5f, DIM).apply { maxLines = 1; ellipsize = android.text.TextUtils.TruncateAt.END })
        }, LinearLayout.LayoutParams(0, -2, 1f))
        setOnClickListener { onTap() }; setOnLongClickListener { onHold(); true }
    }

    fun bubble(mine: Boolean, s: String) = text(s, 15.5f, INK).apply {
        setTextIsSelectable(true); android.text.util.Linkify.addLinks(this, android.text.util.Linkify.WEB_URLS); setLinkTextColor(LILAC)
        if (mine) { background = shape(Color.parseColor("#33304A"), 18); setPadding(dp(14), dp(9), dp(14), dp(10)) }
    }

    fun composer(hint: String, onSend: (String) -> Unit) = LinearLayout(ctx).apply {
        gravity = Gravity.CENTER_VERTICAL; background = shape(PANEL, 24, Color.parseColor("#40414A")); setPadding(dp(18), dp(4), dp(6), dp(4))
        val f = EditText(ctx).apply {
            this.hint = hint; textSize = 15.5f; setTextColor(INK); setHintTextColor(DIM); background = null; maxLines = 5
            inputType = android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_FLAG_CAP_SENTENCES or android.text.InputType.TYPE_TEXT_FLAG_MULTI_LINE
            imeOptions = EditorInfo.IME_FLAG_NO_EXTRACT_UI; setPadding(0, dp(10), dp(8), dp(10))
        }
        addView(f, LinearLayout.LayoutParams(0, -2, 1f))
        addView(SendButton(ctx).apply {
            contentDescription = "Send"
            setOnClickListener { val s = f.text.toString().trim(); if (s.isNotEmpty()) { f.setText(""); onSend(s) } }
        }, lp(38, 38))
    }

    fun icon(what: String, says: String, onTap: () -> Unit) = object : View(ctx) {
        private val p = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = SOFT; style = Paint.Style.STROKE; strokeWidth = dp(2) * 0.9f; strokeCap = Paint.Cap.ROUND; strokeJoin = Paint.Join.ROUND }
        override fun onDraw(c: Canvas) {
            val x = width / 2f; val y = height / 2f; val u = dp(1).toFloat()
            if (what == "back") { c.drawLine(x + 3 * u, y - 7 * u, x - 4 * u, y, p); c.drawLine(x - 4 * u, y, x + 3 * u, y + 7 * u, p) }
            else for (i in -1..1) {  // three sliders
                val ly = y + i * 6 * u; val k = x + (if (i == 0) 4 else -4) * u
                c.drawLine(x - 9 * u, ly, k - 2.6f * u, ly, p); c.drawLine(k + 2.6f * u, ly, x + 9 * u, ly, p); c.drawCircle(k, ly, 2.3f * u, p)
            }
        }
    }.apply { contentDescription = says; background = RippleDrawable(ColorStateList.valueOf(Color.parseColor("#33FFFFFF")), null, shape(Color.WHITE, 23)); setOnClickListener { onTap() } }

    companion object {
        private var glide: Bitmap? = null  // read once: every Glide row in History shows it
        val GROUND = Color.parseColor("#18191C"); val PANEL = Color.parseColor("#24252A"); val INK = Color.parseColor("#EDEDF0"); val SOFT = Color.parseColor("#B4B5BD")
        val DIM = Color.parseColor("#8E9099"); val LILAC = Color.parseColor("#B2A3EE"); val AMBER = Color.parseColor("#F5C26B"); val GREEN = Color.parseColor("#87C39D"); val RED = Color.parseColor("#E58A8A")
        val EASE = PathInterpolator(0.2f, 0f, 0f, 1f)
    }
}
