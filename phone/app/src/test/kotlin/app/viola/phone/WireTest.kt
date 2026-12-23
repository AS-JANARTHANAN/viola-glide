package app.viola.phone

import org.junit.Assert.*
import org.junit.Test

class WireTest {
    private val nonce = "0123456789abcdef0123456789abcdef"

    @Test fun proofsMatchThePc() {  // vectors made with agent/sync/lan.py
        assertEquals("99c8be1dcc103e74500d1c040c33cc273cf7977c4e655485bef680115321a20b", Wire.proof("test-secret-for-vectors", "laptop", nonce))
        assertTrue(Wire.proves("test-secret-for-vectors", "server", nonce, "d79e1c1ea0c28431c088d887e423c7baa521b2110b37e5a21b517f28142a9cc5"))
        assertFalse(Wire.proves("test-secret-for-vectors", "laptop", nonce, "d79e1c1ea0c28431c088d887e423c7baa521b2110b37e5a21b517f28142a9cc5"))
    }

    private fun code(h: String = "192.168.1.5,100.90.1.2", s: String = "s".repeat(32), c: String = "c".repeat(43)) = "viola://pair?h=$h&p=8791&s=$s&c=$c&n=MY%20PC"

    @Test fun readsACode() {
        val p = Wire.read(code())!!
        assertEquals(listOf("192.168.1.5", "100.90.1.2"), p.hosts)
        assertEquals("MY PC", p.pc)
        assertEquals(8791, p.port)
    }

    @Test fun refusesOtherCodes() {
        for (bad in listOf("", "https://example.com", code(h = "8.8.8.8"), code(h = "evil.example.com"), code(s = "short"), code(c = "x"), "viola://pay?h=10.0.0.1"))
            assertNull(bad, Wire.read(bad))
    }

    @Test fun waitsGrowAndStop() {
        assertEquals(300, Wire.nextWait(0)); assertEquals(600, Wire.nextWait(300)); assertEquals(15_000, Wire.nextWait(60_000))
    }
}
