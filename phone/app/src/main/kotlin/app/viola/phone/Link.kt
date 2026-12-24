package app.viola.phone

import android.annotation.SuppressLint
import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.os.Build
import android.os.Handler
import android.os.Looper
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONArray
import org.json.JSONObject
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.Proxy
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.Executors
import java.util.concurrent.ScheduledFuture
import java.util.concurrent.TimeUnit
import javax.net.ssl.SSLContext
import javax.net.ssl.X509TrustManager

/** The one connection to the PC: TLS, only to the certificate from the pairing code, and both ends prove they know its secret.
 *  It stays up while the app is open or Glide's service is on, and comes back by itself. */
object Link {
    enum class State { UNPAIRED, SEARCHING, ON, REFUSED }

    @Volatile var state = State.UNPAIRED
        private set
    @Volatile var pc = ""
        private set
    /** What the PC said about itself in the hello: name, ready. */
    @Volatile var about = JSONObject()
        private set
    @Volatile private var ahead = 0.0  // the PC's clock minus this phone's, in seconds

    private lateinit var app: Context
    private val main = Handler(Looper.getMainLooper())
    private val work = Executors.newSingleThreadScheduledExecutor()  // all of the link's own state lives on this thread
    private val deliver = Executors.newSingleThreadExecutor()
    private val heard = CopyOnWriteArrayList<(String, JSONObject) -> Unit>()
    private val watching = CopyOnWriteArrayList<() -> Unit>()
    private val answers = HashMap<String, (JSONObject) -> Unit>()
    private val unsent = LinkedHashMap<String, kotlin.Pair<Long, String>>()
    private val seen = LinkedHashSet<String>()
    private val me = Wire.nonce()  // one id per app start, so the PC keeps what it couldn't deliver

    private var pair: Wire.Pair? = null
    private var http: OkHttpClient? = null
    private var ws: WebSocket? = null
    private var mine = ""  // this side's challenge
    private var ready = false
    private var host = 0
    private var wait = 0L
    private var retry: ScheduledFuture<*>? = null
    private var holders = HashSet<String>()

    /** `who` needs the link now ("app", "glide"). */
    fun hold(ctx: Context, who: String) {
        if (!::app.isInitialized) {
            app = ctx.applicationContext
            app.getSystemService(ConnectivityManager::class.java).registerDefaultNetworkCallback(object : ConnectivityManager.NetworkCallback() {
                override fun onAvailable(network: Network) = kick()
            })
        }
        work.execute {
            holders.add(who)
            if (pair == null) use(Pairing.load(app))
            if (ws == null && !ready) connect()
        }
    }

    fun release(who: String) = work.execute { holders.remove(who); if (holders.isEmpty()) drop() }

    /** Try again now: the Wi-Fi came back or the screen went on. */
    fun kick() = work.execute { if (!ready && holders.isNotEmpty()) { wait = 0; drop(); connect() } }

    /** Take the PC from a pairing code. Returns what is wrong with the text, or null. */
    fun pair(text: String): String? {
        val got = Wire.read(text) ?: return "That isn't a Viola code. On your PC open Viola and press Connect a phone."
        Pairing.save(app, got)
        work.execute { drop(); use(got); connect() }
        return null
    }

    fun unpair() {
        Pairing.forget(app)
        work.execute { drop(); use(null) }
    }

    fun listen(callback: (kind: String, msg: JSONObject) -> Unit): () -> Unit { heard.add(callback); return { heard.remove(callback) } }

    /** Called on the main thread whenever `state` or `about` changes. */
    fun watch(callback: () -> Unit): () -> Unit { watching.add(callback); return { watching.remove(callback) } }

    fun send(kind: String, fields: Map<String, Any?>) {
        val msg = JSONObject()
        fields.forEach { (k, v) -> msg.put(k, v ?: JSONObject.NULL) }
        if (!msg.has("id")) msg.put("id", Wire.nonce())
        work.execute { put(kind, msg) }
    }

    /** Ask Viola on the PC something. The answer comes on the main thread; {"error": ...} when there is none. */
    fun ask(op: String, vararg fields: kotlin.Pair<String, Any?>, reply: (JSONObject) -> Unit = {}) {
        val id = Wire.nonce()
        val msg = JSONObject().put("id", id).put("device", "brain").put("channel", "app").put("op", op).put("reply_to", me)
        fields.forEach { (k, v) -> msg.put(k, v ?: JSONObject.NULL) }
        work.execute {
            if (!ready) {
                main.post { reply(JSONObject().put("error", if (pair == null) "Connect this phone to your PC first." else "Your PC isn't connected. Is Viola open there, on the same Wi-Fi?")) }
                return@execute
            }
            answers[id] = reply
            put("cmd", msg)
            work.schedule({ answers.remove(id)?.let { r -> main.post { r(JSONObject().put("error", "Your PC didn't answer. Please try again.")) } } }, 12, TimeUnit.SECONDS)
        }
    }

    /** Who this phone is, and whether Viola may use its screen. Sent on joining and whenever that changes. */
    fun hello() {
        val name = (if (Build.MODEL.startsWith(Build.MANUFACTURER, true)) Build.MODEL else "${Build.MANUFACTURER} ${Build.MODEL}").replaceFirstChar { it.uppercase() }
        ask("hello", "name" to name, "control" to (GlideService.instance != null), "asks" to 1) { about = it; tell() }
    }

    // --- Everything below runs on `work` ---------------------------------------------------------------------------

    private fun tell() = main.post { watching.forEach { it() } }

    private fun become(s: State) { if (state != s) { state = s; tell() } }

    private fun use(p: Wire.Pair?) {
        pair = p; pc = p?.pc ?: ""; host = 0; wait = 0
        unsent.clear(); seen.clear(); about = JSONObject()
        http?.dispatcher?.executorService?.shutdown()
        http = p?.let { client(it) }
        become(if (p == null) State.UNPAIRED else State.SEARCHING)
    }

    /** Trusts exactly one certificate: the PC's own, whose fingerprint was in the code. Names and issuers don't matter then. */
    private fun client(p: Wire.Pair): OkHttpClient {
        @SuppressLint("CustomX509TrustManager")
        val only = object : X509TrustManager {
            @SuppressLint("TrustAllX509TrustManager")
            override fun checkClientTrusted(chain: Array<X509Certificate>, type: String) = throw CertificateException("not used")
            override fun checkServerTrusted(chain: Array<X509Certificate>, type: String) {
                if (chain.isEmpty() || Wire.print(chain[0].encoded) != p.print) throw CertificateException("another PC")
            }
            override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
        }
        val tls = SSLContext.getInstance("TLS").apply { init(null, arrayOf(only), null) }
        return OkHttpClient.Builder().sslSocketFactory(tls.socketFactory, only)
            .hostnameVerifier { _, s -> try { Wire.print(s.peerCertificates[0].encoded) == p.print } catch (_: Exception) { false } }
            .proxy(Proxy.NO_PROXY).connectTimeout(4, TimeUnit.SECONDS).readTimeout(0, TimeUnit.SECONDS).pingInterval(20, TimeUnit.SECONDS).build()
    }

    private fun drop() {
        retry?.cancel(false); retry = null
        val old = ws
        ws = null; ready = false
        old?.cancel()
        if (pair != null && state == State.ON) become(State.SEARCHING)
    }

    private fun connect() {
        val p = pair ?: return
        val c = http ?: return
        if (ws != null || holders.isEmpty()) return
        mine = ""; ready = false
        ws = c.newWebSocket(Request.Builder().url("https://${p.hosts[host % p.hosts.size]}:${p.port}/").build(), object : WebSocketListener() {
            override fun onMessage(webSocket: WebSocket, text: String) = on(webSocket) { got(webSocket, text) }
            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) { webSocket.close(code, null) }
            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) = on(webSocket) { lost(code == 1008) }
            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) = on(webSocket) { lost(false) }
        })
    }

    private fun on(from: WebSocket, what: () -> Unit) = work.execute { if (from === ws) what() }

    private fun lost(refused: Boolean) {
        ws = null
        val was = ready
        ready = false
        if (refused) { become(State.REFUSED); return }  // this phone was unpaired on the PC: only a new code helps
        become(State.SEARCHING)
        val p = pair ?: return
        if (was) wait = 0 else host += 1
        val round = !was && host % p.hosts.size == 0
        wait = if (round || was) Wire.nextWait(wait) else 50
        retry = work.schedule({ if (round) find(p); connect() }, wait, TimeUnit.MILLISECONDS)
    }

    /** The PC isn't at its old addresses: call out on this Wi-Fi. Whoever answers still has to have the right certificate. */
    private fun find(p: Wire.Pair) {
        try {
            DatagramSocket().use { s ->
                s.broadcast = true; s.soTimeout = 700
                val ask = "viola? ${p.print.take(16)}".toByteArray()
                s.send(DatagramPacket(ask, ask.size, InetAddress.getByName("255.255.255.255"), p.port))
                val got = DatagramPacket(ByteArray(64), 64)
                s.receive(got)
                val says = String(got.data, 0, got.length).split(' ')
                val at = got.address.hostAddress ?: return
                val port = says.getOrNull(2)?.toIntOrNull() ?: return
                if (says[0] != "viola!" || says[1] != p.print.take(16) || !Wire.private(at) || at == p.hosts[0] && port == p.port) return
                val moved = p.copy(hosts = (listOf(at) + p.hosts).distinct().take(4), port = port)
                Pairing.save(app, moved)
                pair = moved; host = 0
            }
        } catch (_: Exception) {}
    }

    private fun got(from: WebSocket, text: String) {
        val p = pair ?: return
        val o = try { JSONObject(text) } catch (_: Exception) { from.cancel(); return }
        if (!ready) {
            if (mine.isEmpty()) {
                mine = Wire.nonce()
                val theirs = o.optString("nonce")
                if (theirs.length != 32) { from.cancel(); return }
                from.send(JSONObject().put("t", "hello").put("client", me).put("nonce", mine).put("proof", Wire.proof(p.secret, "laptop", theirs)).toString())
            } else if (Wire.proves(p.secret, "server", mine, o.optString("proof"))) {
                ready = true; wait = 0
                ahead = if (o.has("now")) o.getDouble("now") - System.currentTimeMillis() / 1000.0 else 0.0
                val fresh = System.currentTimeMillis() - 15_000
                unsent.values.removeAll { it.first < fresh }
                unsent.values.forEach { from.send(it.second) }
                become(State.ON)
                hello()
            } else from.cancel()
            return
        }
        if (o.has("ack")) { unsent.remove(o.optString("ack")); return }
        val msg = o.optJSONObject("msg") ?: return
        val id = msg.optString("id")
        from.send(JSONObject().put("ack", id).toString())
        if (!seen.add(id)) return
        if (seen.size > 4000) seen.iterator().let { i -> repeat(1000) { i.next(); i.remove() } }
        // Sent too long ago (a gap in the Wi-Fi): the PC has moved on, and acting now would hit a screen nobody is looking at.
        if (msg.has("expires") && msg.optDouble("expires") < System.currentTimeMillis() / 1000.0 + ahead) return
        if (msg.optString("channel") == "app" && msg.has("cmd_id")) {
            val r = answers.remove(msg.optString("cmd_id")) ?: return
            main.post { r(msg.optJSONObject("data") ?: JSONObject()) }
            return
        }
        deliver.execute { heard.forEach { try { it(o.optString("kind"), msg) } catch (_: Exception) {} } }
    }

    private fun put(kind: String, msg: JSONObject) {
        val raw = JSONObject().put("kind", kind).put("msg", msg).toString()
        if (raw.length > Wire.MAX_BYTES) return
        unsent[msg.getString("id")] = System.currentTimeMillis() to raw
        if (ready) ws?.send(raw)
    }
}

/** A JSON object as a map, null for JSON's null. */
fun JSONObject.map(): Map<String, Any?> = keys().asSequence().associateWith { k -> opt(k).takeUnless { it == JSONObject.NULL } }

/** The objects of a JSON list. */
fun JSONArray?.rows(): List<JSONObject> = if (this == null) emptyList() else (0 until length()).mapNotNull { optJSONObject(it) }
