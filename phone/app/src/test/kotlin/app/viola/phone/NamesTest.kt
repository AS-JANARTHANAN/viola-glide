package app.viola.phone

import org.junit.Assert.assertEquals
import org.junit.Test

class NamesTest {
    @Test fun namesFromTheApp() {
        assertEquals("play", Names.ofId("com.app:id/play_button"))
        assertEquals("timeline undo", Names.ofId("com.app:id/timeline_undo_button"))
        assertEquals("split clip", Names.ofId("com.app:id/btnSplitClip"))
        assertEquals("place order", Names.ofId("com.shop:id/btn_place_order"))
    }

    @Test fun nothingToSay() {
        for (id in listOf(null, "", "com.app:id/button2", "com.app:id/iv_icon", "com.app:id/video_container", "com.app:id/root_layout")) assertEquals("", Names.ofId(id))
    }
}
