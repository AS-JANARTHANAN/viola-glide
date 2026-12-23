package app.viola.phone

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class FastTest {
    @Test fun wholeWords() {
        for ((said, word) in listOf("Stop" to "stop", "playit" to "play", "Play it." to "play", "undo that" to "undo", "Pause the video" to "stop")) assertEquals(word, Fast.whole(said))
        for (said in listOf("stop when he says typing", "play the second clip", "And let's just see if you can type", "", "select the clip")) assertEquals("", Fast.whole(said))
    }

    @Test fun inAFilmOnlyTheNewestWordsCount() {
        assertEquals("stop", Fast.last("scroll down stop"))
        assertEquals("stop", Fast.last("and then pause the video"))
        assertEquals("glide", Fast.last("fast and win the game Glide"))
        for (said in listOf("And let's just see if you can type", "stop and go to typeracer", "open Chrome", "delete this clip", "split it here", "")) assertEquals("", Fast.last(said))
    }

    @Test fun aNamedButton() {
        val shown = listOf("Crop", "Selective", "Export", "Tune image", "Next", "Text")
        for ((said, name) in listOf("crop" to "Crop", "tap selective" to "Selective", "Tune image" to "Tune image", "tuneimage" to "Tune image")) assertEquals(name, Fast.button(said, shown))
        for (said in listOf("export", "next", "crop this photo", "text here please", "drop", "")) assertEquals("", Fast.button(said, shown))
        assertEquals("", Fast.button("crop", listOf("Crop", "Crop")))
    }

    @Test fun stopWhenHeSays() {
        assertTrue(Fast.says("so let me type fast and win", "type fast"))
        assertTrue(Fast.says("go to typewriter and win the game", "go to typeracer"))
        assertFalse(Fast.says("and let us see if you can", "type fast"))
        assertFalse(Fast.says("anything at all", ""))
    }
}
