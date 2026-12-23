package app.viola.phone

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.sin

class PhrasesTest {
    private fun tone(level: Int) = ShortArray(Phrases.STEP) { (level * sin(it * 0.3)).toInt().toShort() }
    private fun Phrases.run(level: Int, pieces: Int): List<ShortArray> = (0 until pieces).mapNotNull { add(tone(level)) }

    @Test fun aPhraseComesWhole() {
        val p = Phrases()
        assertEquals(0, p.run(40, 100).size)
        assertEquals(0, p.run(4000, 50).size)
        assertTrue(p.speaking)
        val got = p.run(40, 40)
        assertEquals(1, got.size)
        assertTrue(got[0].size >= 50 * Phrases.STEP)
        assertTrue(!p.speaking)
    }

    @Test fun aClickIsNoPhrase() {
        val p = Phrases(); p.run(40, 100)
        assertEquals(0, (p.run(6000, 5) + p.run(40, 60)).size)
    }

    @Test fun aShortPauseDoesNotCutIt() {
        val p = Phrases(); p.run(40, 100)
        assertEquals(1, (p.run(4000, 25) + p.run(40, 15) + p.run(4000, 25) + p.run(40, 40)).size)
    }

    @Test fun twoCommandsAreTwoPhrases() {
        val p = Phrases(); p.run(40, 100)
        assertEquals(2, (p.run(4000, 25) + p.run(40, 40) + p.run(4000, 25) + p.run(40, 40)).size)
    }

    @Test fun aSoftVoiceInAQuietRoomIsHeard() {
        val p = Phrases(); p.run(30, 150)
        assertEquals(1, (p.run(120, 30) + p.run(30, 40)).size)  // it had to be more than three times this loud
    }

    @Test fun softWordsAtTheEndStay() {
        val p = Phrases(); p.run(30, 150)
        val got = p.run(900, 25) + p.run(85, 45) + p.run(30, 40)
        assertEquals(1, got.size)
        assertTrue(got[0].size >= 95 * Phrases.STEP)
    }

    @Test fun aLoudFanIsTheRoom() {
        val p = Phrases(); p.run(500, 1500)
        assertEquals(0, p.run(520, 500).size)
        assertEquals(1, (p.run(2600, 30) + p.run(500, 40)).size)
    }

    @Test fun endlessSoundIsCut() {
        val p = Phrases(); p.run(40, 100)
        assertTrue(p.run(4000, 1010).size == 1)
    }

    @Test fun aNoiseThatComesOnDoesNotHoldThePhrase() {
        val p = Phrases(); p.run(40, 100)
        val first = p.run(4000, 40)  // the user speaks, and then a fan or a television stays on
        val got = first + p.run(700, 150)
        assertEquals(1, got.size)
        assertTrue(got[0].size <= 200 * Phrases.STEP)
        assertEquals(0, p.run(700, 600).size)  // the same noise is no second phrase
        assertEquals(1, (p.run(4000, 30) + p.run(700, 120)).size)
    }

    @Test fun farSofterThanTheSpeakerIsSomebodyElse() {
        val p = Phrases(); p.run(20, 150)
        assertEquals(1, (p.run(6000, 40) + p.run(300, 35)).size)
    }

    @Test fun aPhraseCanBeEndedFromOutside() {
        val p = Phrases(); p.run(40, 100); p.run(4000, 40)
        assertTrue(p.speaking)
        assertNotNull(p.whole())
        assertTrue(!p.speaking)
        assertNull(p.whole())
    }

    @Test fun bytesAreLittleEndian() = assertEquals(listOf<Byte>(1, 2, -1, -1), Voice.bytes(shortArrayOf(0x0201, -1)).toList())
}
