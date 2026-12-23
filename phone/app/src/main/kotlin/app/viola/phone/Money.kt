package app.viola.phone

import android.content.Context

/** Payment and bank apps. They refuse to pay while an app like Viola may use the screen, and rightly so: when one opens, Glide switches
 *  its own access off, for real, in Android's settings. Only the user can switch it on again. */
object Money {
    private val APPS = setOf(
        "com.google.android.apps.nbu.paisa.user", "com.google.android.apps.walletnfcrel", "com.phonepe.app", "net.one97.paytm", "in.org.npci.upiapp",
        "com.dreamplug.androidapp", "in.amazon.mShop.android.shopping.pay", "com.mobikwik_new", "com.freecharge.android",
        "com.sbi.lotusintouch", "com.sbi.upi", "com.csam.icici.bank.imobile", "com.snapwork.hdfc", "com.axis.mobile",
        "com.msf.kbank.mobile", "com.google.android.gms.wallet", "com.naviapp", "com.samsung.android.spay", "com.samsung.android.spaymini",
    )
    private val LIKE = Regex("bank|upi|\\.pay\\b|wallet", RegexOption.IGNORE_CASE)

    fun app(pkg: String) = pkg in APPS || LIKE.containsMatchIn(pkg)

    private fun file(c: Context) = c.getSharedPreferences("glide", Context.MODE_PRIVATE)

    /** Did Glide switch itself off for a payment app, and hasn't been on since? */
    fun aside(c: Context) = file(c).getBoolean("aside", false)
    fun aside(c: Context, yes: Boolean) = file(c).edit().putBoolean("aside", yes).apply()
}
