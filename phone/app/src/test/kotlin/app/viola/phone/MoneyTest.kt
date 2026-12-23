package app.viola.phone

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class MoneyTest {
    @Test fun paymentAndBankApps() {
        for (p in listOf("com.google.android.apps.nbu.paisa.user", "com.phonepe.app", "net.one97.paytm", "in.org.npci.upiapp", "com.sbi.upi", "com.somebank.mobile")) assertTrue(p, Money.app(p))
    }

    @Test fun everythingElseLeavesGlideOn() {
        for (p in listOf("com.instagram.basel", "com.niksoftware.snapseed", "com.whatsapp", "com.android.settings", "com.android.systemui", "app.viola.phone",
            "com.sec.android.app.launcher", "in.amazon.mShop.android.shopping", "com.lemon.lvoverseas", "com.samsung.android.honeyboard", "com.google.android.googlequicksearchbox")) assertFalse(p, Money.app(p))
    }
}
