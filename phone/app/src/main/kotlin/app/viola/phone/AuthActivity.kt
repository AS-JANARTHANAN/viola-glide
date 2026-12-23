package app.viola.phone

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.hardware.biometrics.BiometricManager
import android.hardware.biometrics.BiometricPrompt
import android.os.Build
import android.os.Bundle
import android.os.CancellationSignal

/** "Is this you?" before Viola goes into a private app: Android's own fingerprint prompt over whatever is on the screen. It
 *  answers once, for the one request it was opened for; closed without an answer it says no. */
class AuthActivity : Activity() {
    private var id = ""

    private fun answer(ok: Boolean, why: String?) {
        if (id.isEmpty()) return
        Link.send("state", mapOf("channel" to "device", "device" to "phone:device", "cmd_id" to id, "state" to if (ok) "done" else "failed",
            "ok" to ok, "verified" to ok, "error" to why))
        id = ""
        finish()
    }

    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        id = intent.getStringExtra("id").orEmpty()
        if (id.isEmpty()) return finish()
        if (Build.VERSION.SDK_INT < 28) return answer(false, "This phone's Android is too old for the fingerprint check.")
        if (Build.VERSION.SDK_INT >= 30 && getSystemService(BiometricManager::class.java)
                ?.canAuthenticate(BiometricManager.Authenticators.BIOMETRIC_STRONG) != BiometricManager.BIOMETRIC_SUCCESS)
            return answer(false, "No fingerprint is set up on the phone.")
        try {
            BiometricPrompt.Builder(this).setTitle("Is this you?").setSubtitle(intent.getStringExtra("why").orEmpty().take(90))
                .setNegativeButton("Cancel", mainExecutor) { _, _ -> answer(false, "The fingerprint check was cancelled.") }
                .apply { if (Build.VERSION.SDK_INT >= 30) setAllowedAuthenticators(BiometricManager.Authenticators.BIOMETRIC_STRONG) }
                .build().authenticate(CancellationSignal(), mainExecutor, object : BiometricPrompt.AuthenticationCallback() {
                    override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) = answer(true, null)
                    override fun onAuthenticationError(code: Int, msg: CharSequence) = answer(false, "Fingerprint check: $msg")
                })
        } catch (e: Exception) { answer(false, "Fingerprint check: ${e.message ?: "could not start"}") }
    }

    override fun onDestroy() { answer(false, "The fingerprint check was closed."); super.onDestroy() }

    companion object {
        fun ask(ctx: Context, id: String, why: String) = ctx.startActivity(Intent(ctx, AuthActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK).putExtra("id", id).putExtra("why", why))
    }
}
