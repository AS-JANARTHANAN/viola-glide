package app.viola.phone

import app.viola.phone.Risk.Around
import app.viola.phone.Risk.Button
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/** What asks first and what doesn't. The names are in agent/tests_risk.json: Python checks the same ones. */
class RiskTest {
    private val file = generateSequence(File("").absoluteFile) { it.parentFile }.map { File(it, "agent/tests_risk.json") }.first { it.isFile }.readText()

    /** The strings of one list in the file (Android's own JSON reader isn't there in a test). */
    private fun cases(name: String): List<String> {
        val body = file.substringAfter("\"$name\": [").substringBefore("]")
        return Regex("\"((?:[^\"\\\\]|\\\\.)*)\"").findAll(body).map { m -> m.groupValues[1].replace(Regex("\\\\u(....)")) { it.groupValues[1].toInt(16).toChar().toString() } }.toList()
    }

    private fun press(vararg names: String) = Button(names.toList(), sure = true)

    @Test fun names() {
        assertTrue(cases("ask").size > 50 && cases("free").size > 50)
        for (n in cases("ask")) assertTrue(n, Risk.final(n))
        for (n in cases("free")) assertFalse(n, Risk.final(n))
        for (n in cases("editor_free")) { assertFalse(n, Risk.final(n, soft = false)); assertTrue(n, Risk.final(n)) }
    }

    @Test fun drawingsByTheirIds() {
        for (id in cases("ids_ask")) { assertTrue(id, Risk.finalId(id)); assertTrue(id, Risk.need(Button(emptyList(), id = id), Around()) != null) }
        for (id in cases("ids_free")) { assertFalse(id, Risk.finalId(id)); assertNull(id, Risk.need(Button(emptyList(), id = id), Around())) }
        assertNull("a name that says what it does wins", Risk.need(Button(listOf("Undo"), id = "app:id/btn_send"), Around()))
        assertEquals("a sign is no name", "send", Risk.need(Button(listOf("\u27A4"), id = "app:id/send"), Around()))
    }

    @Test fun theDescriptionCountsToo() {
        assertEquals("Send", Risk.need(Button(listOf("\u27A4", "Send")), Around()))
        assertEquals("Trash", Risk.need(Button(listOf("Trash"), drawing = true), Around()))
        assertNull("the folder", Risk.need(Button(listOf("Trash")), Around()))
    }

    @Test fun aLabelInsideWhatIsPressed() {
        assertEquals("Delete", Risk.need(Button(emptyList(), inside = listOf("Delete")), Around()))
        assertEquals("Delete", Risk.need(Button(emptyList(), inside = listOf("Delete", "Removes it from this phone")), Around()))
        assertNull("a chat is opened, whatever was written in it", Risk.need(Button(emptyList(), inside = listOf("Asha", "Send me the file", "10:41")), Around()))
    }

    @Test fun choicesAndBoxes() {
        assertNull(Risk.need(Button(listOf("Delete after 30 days"), kind = "choice"), Around()))
        assertNull(Risk.need(Button(listOf("Send a message"), kind = "field"), Around()))
        assertEquals("I agree to the terms", Risk.need(Button(listOf("I agree to the terms"), kind = "choice"), Around()))
    }

    @Test fun shareAndReplyOnlyWithSomethingWritten() {
        for (n in listOf("Share", "Reply", "Comment")) {
            assertNull(n, Risk.need(press(n), Around()))
            assertEquals(n, Risk.need(press(n), Around(written = true)))
        }
        assertEquals("the last page of a post", "Share", Risk.need(press("Share"), Around(caption = true)))
        assertNull("Reply", Risk.need(press("Reply"), Around(caption = true)))
        assertEquals("Your story", Risk.need(press("Your story"), Around(buttons = listOf("Close friends", "Next"))))
        assertNull(Risk.need(press("Your story"), Around(buttons = listOf("Home"))))
    }

    @Test fun okToAQuestion() {
        val ask = Around(texts = listOf("Delete this chat?"), buttons = listOf("Cancel", "OK"))
        for (n in listOf("OK", "Yes", "Continue", "Got it")) assertNull("no question: $n", Risk.need(press(n), Around()))
        for (n in listOf("OK", "Yes", "Continue")) assertEquals(n, Risk.need(press(n), ask))
        for (n in listOf("Cancel", "No", "Keep", "Not now", "Back")) assertNull(n, Risk.need(press(n), ask))
        assertEquals("a button without a name", Risk.need(Button(emptyList()), ask))
        assertEquals("OK", Risk.need(press("OK"), Around(texts = listOf("Are you sure you want to send this to 5 people?"))))
        assertNull("a harmless question", Risk.need(press("OK"), Around(texts = listOf("Turn on dark mode?"))))
        assertNull("something else on that page", Risk.need(press("Search"), ask))
    }

    @Test fun noWayBack() {
        val gone = Around(texts = listOf("This can\u2019t be undone."), buttons = listOf("Keep", "Wipe it"))
        assertEquals("Wipe it", Risk.need(press("Wipe it"), gone))
        assertNull(Risk.need(press("Keep it"), gone))
        assertNull("a long page that only says so somewhere", Risk.need(press("Photos"), gone.copy(buttons = List(20) { "x$it" })))
    }

    @Test fun nextToWhatWasWritten() {
        assertEquals("the button beside your text", Risk.need(Button(emptyList(), beside = true), Around(written = true)))
        assertNull("it has a name", Risk.need(Button(listOf("Emoji"), beside = true), Around(written = true)))
        assertNull("its maker named it", Risk.need(Button(emptyList(), id = "app:id/attach", beside = true), Around(written = true)))
    }

    @Test fun holdingTheMicrophoneSends() {
        assertEquals("Voice message", Risk.need(Button(listOf("Voice message"), held = true), Around()))
        assertNull(Risk.need(Button(listOf("Voice message")), Around()))
    }

    @Test fun inAnEditor() {
        val editor = Around(editor = true)
        for (n in listOf("Confirm", "Apply", "Done", "Split", "Export")) assertNull(n, Risk.need(press(n), editor))
        assertEquals("a clip goes: asked as on the PC", "Delete", Risk.need(press("Delete"), editor))
    }

    @Test fun whatTheAiSeesInAPicture() {
        for (n in cases("claims_ask")) assertTrue(n, Risk.claims(n))
        for (n in cases("claims_free")) assertFalse(n, Risk.claims(n))
    }

    @Test fun enterOnlyInSearchBoxes() {
        for (n in listOf("Search", "Search or type web address", "com.android.chrome:id/url_bar", "Search messages", "Find a place", "app:id/search_src_text")) assertTrue(n, Risk.searches(listOf(n)))
        for (n in listOf("Message", "Email address", "To", "Add a comment", "Delivery address", "app:id/entry", "")) assertFalse(n, Risk.searches(listOf(n)))
        assertFalse("a message box in a find screen", Risk.searches(listOf("Type a message", "app:id/chat_search_input")))
    }

    @Test fun oneYesForOnePress() {
        val t = Risk.Ticket(1000)
        val id = t.ask("chat|Send", "Shall I?", 0)
        assertTrue(t.open(id, 999)); assertFalse("too late", t.open(id, 1000)); assertFalse(t.open("", 5)); assertFalse(t.open("x", 5))
        assertTrue(t.use(id, "chat|Send", 10))
        assertFalse("used up", t.use(id, "chat|Send", 11))
        assertFalse("another chat", t.use(t.ask("chat|Send", "", 0), "other|Send", 1))
        val old = t.ask("a", "", 0); val new = t.ask("b", "", 0)
        assertNotEquals(old, new); assertFalse("a new question ends the old one", t.use(old, "a", 1)); assertFalse("and a wrong answer the new one", t.use(new, "b", 1))
        val gone = t.ask("a", "", 0); t.clear(); assertFalse(t.use(gone, "a", 1)); assertFalse(t.any(1))
        assertFalse("nobody asked", t.use("", "", 0))
    }
}
