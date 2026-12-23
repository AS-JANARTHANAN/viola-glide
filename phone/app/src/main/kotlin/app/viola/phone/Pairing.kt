package app.viola.phone

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import org.json.JSONArray
import org.json.JSONObject
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/** The PC this phone belongs to, encrypted with a key that never leaves Android's keystore. */
object Pairing {
    private const val STORE = "AndroidKeyStore"
    private const val ALIAS = "viola_pairing"
    private const val HOW = "AES/GCM/NoPadding"

    private fun file(ctx: Context) = ctx.getSharedPreferences("pairing", Context.MODE_PRIVATE)

    private fun key(): SecretKey {
        val ks = KeyStore.getInstance(STORE).apply { load(null) }
        (ks.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, STORE).apply {
            init(KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).setKeySize(256).build())
        }.generateKey()
    }

    fun save(ctx: Context, p: Wire.Pair) {
        val text = JSONObject().put("h", JSONArray(p.hosts)).put("p", p.port).put("s", p.secret).put("c", p.print).put("n", p.pc).toString()
        val c = Cipher.getInstance(HOW).apply { init(Cipher.ENCRYPT_MODE, key()) }
        val sealed = Base64.encodeToString(c.iv + c.doFinal(text.toByteArray()), Base64.NO_WRAP)
        file(ctx).edit().putString("pc", sealed).apply()
    }

    fun load(ctx: Context): Wire.Pair? = try {
        file(ctx).getString("pc", null)?.let { Base64.decode(it, Base64.NO_WRAP) }?.let { all ->
            val c = Cipher.getInstance(HOW).apply { init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, all, 0, 12)) }
            val o = JSONObject(String(c.doFinal(all, 12, all.size - 12)))
            val h = o.getJSONArray("h")
            Wire.Pair(List(h.length()) { h.getString(it) }, o.getInt("p"), o.getString("s"), o.getString("c"), o.getString("n"))
        }
    } catch (_: Exception) { null }

    fun forget(ctx: Context) = file(ctx).edit().clear().apply()
}
