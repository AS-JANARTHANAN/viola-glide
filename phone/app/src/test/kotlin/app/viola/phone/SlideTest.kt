package app.viola.phone

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class SlideTest {
    @Test fun numbers() {
        for ((text, n) in listOf("+100" to 100, "-10" to -10, "\u221225" to -25, "0" to 0, "40%" to 40)) assertEquals(n, Slide.number(text))
        for (text in listOf("Brightness", "00:12", "1.5x", "", "+")) assertNull(Slide.number(text))
    }

    @Test fun oneToOneAndShifted() {
        assertEquals(25f, Slide.aim(25f, 0f, 0f, null, -100f, 100f), .01f)
        assertEquals(125f, Slide.aim(25f, 100f, 0f, null, 0f, 200f), .01f)  // the bar counts from 0, the app shows -100 to 100
        assertEquals(200f, Slide.aim(300f, 100f, 0f, null, 0f, 200f), .01f)
    }

    @Test fun anotherScaleIsLearned() {  // the bar goes from 0 to 1000, the app shows 0 to 100
        val first = Slide.aim(30f, 0f, 0f, null, 0f, 1000f)
        assertEquals(300f, Slide.aim(30f, first, first / 10, 0f to 0f, 0f, 1000f), 1f)
    }
}
