package app.viola.phone

import java.net.URI
import java.net.URLDecoder
import java.security.MessageDigest
import java.security.SecureRandom
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec

/** The link's rules without any Android in them (agent/sync/lan.py and agent/phone_link.py are the other end). */
object Wire {
    const val MAX_BYTES = 4 * 1024 * 1024
    private val random = SecureRandom()

    /** Where the PC is, what it proves itself with, and what this phone proves itself with. */
    data class Pair(val hosts: List<String>, val port: Int, val secret: String, val print: String, val pc: String)

    fun nonce(): String = hex(ByteArray(16).also { random.nextBytes(it) })

    fun hex(bytes: ByteArray): String = bytes.joinToString("") { "%02x".format(it) }

    /** HMAC-SHA256(secret, "viola-link:<who>:<nonce>"): a phone always signs as "laptop", the PC as "server". */
    fun proof(secret: String, who: String, nonce: String): String {
        require(nonce.length == 32) { "Invalid challenge" }
        val mac = Mac.getInstance("HmacSHA256").apply { init(SecretKeySpec(secret.toByteArray(), "HmacSHA256")) }
        return hex(mac.doFinal("viola-link:$who:$nonce".toByteArray()))
    }

    fun proves(secret: String, who: String, nonce: String, got: String): Boolean =
        MessageDigest.isEqual(proof(secret, who, nonce).toByteArray(), got.toByteArray())

    /** A certificate's fingerprint as the pairing code writes it: SHA-256, base64url, no padding. */
    fun print(der: ByteArray): String =
        java.util.Base64.getUrlEncoder().withoutPadding().encodeToString(MessageDigest.getInstance("SHA-256").digest(der))

    /** The text of the code on the PC's screen, or null when it is something else. */
    fun read(text: String): Pair? {
        val uri = try { URI(text.trim()) } catch (_: Exception) { return null }
        if (uri.scheme != "viola" || uri.host != "pair") return null
        val q = (uri.rawQuery ?: "").split('&').mapNotNull {
            val i = it.indexOf('='); if (i < 1) null else it.take(i) to URLDecoder.decode(it.drop(i + 1), "UTF-8")
        }.toMap()
        val hosts = (q["h"] ?: "").split(',').filter { private(it) }
        val port = q["p"]?.toIntOrNull()?.takeIf { it in 1..65535 } ?: return null
        val secret = q["s"]?.takeIf { it.length >= 24 } ?: return null
        val print = q["c"]?.takeIf { it.length == 43 } ?: return null
        return if (hosts.isEmpty()) null else Pair(hosts.take(4), port, secret, print, q["n"]?.take(30) ?: "Your PC")
    }

    /** Only addresses of a home network or a private one like Tailscale: a code can't send this phone out on the internet. */
    fun private(host: String): Boolean {
        val p = host.split('.').map { it.toIntOrNull() ?: return false }
        if (p.size != 4 || p.any { it !in 0..255 }) return false
        return p[0] == 10 || p[0] == 192 && p[1] == 168 || p[0] == 172 && p[1] in 16..31 || p[0] == 100 && p[1] in 64..127 || p[0] == 127
    }

    fun nextWait(ms: Long): Long = (ms * 2).coerceIn(300, 15_000)
}
