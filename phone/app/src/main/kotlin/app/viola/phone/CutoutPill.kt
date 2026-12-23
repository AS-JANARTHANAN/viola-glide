package app.viola.phone

import android.graphics.Rect
import android.os.Build
import android.view.View
import android.view.WindowInsets

/** Places a black camera gap between the word and controls, or at either end for side holes. */
object CutoutPill {
    enum class HoleSide { NONE, BETWEEN, LEFT_EDGE, RIGHT_EDGE }

    /** All widths are in pixels. Reserve the longest label so Stop never moves during a state change. */
    data class Parts(val height: Int, val word: Int, val holePad: Int) {
        val inset = height / 20
        val markBox = height
        val space = height / 10
        val dot = height * 2 / 5
        val stop = height
        val leading = inset + markBox + space
        val controls = dot + stop
        val plainWidth = leading + word + controls
    }

    data class Placement(
        val x: Int,
        val y: Int,
        val height: Int,
        val parts: Parts,
        val clearTop: Int,  // A dragged pill, bubble or card stays below the status icons and cutout.
        val holeSide: HoleSide = HoleSide.NONE,
        val holeGapPx: Int = 0,
        val hangsFromTop: Boolean = false,
        val cutoutRect: Rect? = null,
    )

    /** Returns the best top-edge camera cutout rect in display coordinates, or null. */
    fun findTopCutout(
        insets: WindowInsets?,
        screenW: Int,
        screenH: Int,
        density: Float,
    ): Rect? {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.P) return null
        val rects = insets?.displayCutout?.boundingRects ?: return null
        if (rects.isEmpty() || screenW <= 0 || screenH <= 0) return null

        val maxTop = (48f * density).toInt()
        val maxBottom = minOf((96f * density).toInt(), screenH / 5)
        val maxCutoutW = screenW / 3
        val screenCenterX = screenW / 2f

        return rects
            .filter { r ->
                !r.isEmpty &&
                    r.top <= maxTop &&
                    r.bottom <= maxBottom &&
                    r.width() <= maxCutoutW
            }
            .minWithOrNull(
                compareBy<Rect> { it.top }
                    .thenBy { kotlin.math.abs(it.exactCenterX() - screenCenterX) }
            )
            ?.let { Rect(it) }
    }

    /** Convenience wrapper reading rootWindowInsets from a full-screen edge-to-edge view. */
    fun readTopCutout(
        anchor: View?,
        screenW: Int,
        screenH: Int,
        density: Float,
    ): Rect? {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.P) return null
        return findTopCutout(anchor?.rootWindowInsets, screenW, screenH, density)
    }

    /**
     * The lens itself. Some phones report a round hole's bounding rect from the screen's top edge down to the hole's
     * bottom; a small round hole is as tall as it is wide, so keep the square at the bottom of such a rect.
     */
    fun lens(r: Rect, density: Float): Rect {
        val smallHole = r.width() <= (40f * density).toInt()
        return if (smallHole && r.height() > r.width() * 5 / 4) Rect(r.left, r.bottom - r.width(), r.right, r.bottom)
        else Rect(r)
    }

    /** Prefer a split around the lens. Keep the clock and battery clear on the reference display. */
    fun compute(
        screenW: Int,
        screenH: Int,
        density: Float,
        cutout: Rect?,
        statusBarH: Int,
        cutoutSafeTop: Int,
        parts: Parts,
    ): Placement {
        fun dp(v: Int) = kotlin.math.ceil(v * density).toInt()
        val left = dp(46)
        val right = screenW - dp(61)
        val pad = parts.holePad
        val safeTop = maxOf(cutoutSafeTop, cutout?.bottom ?: 0)
        val plain = Placement(
            x = (screenW - parts.plainWidth) / 2,
            y = if (safeTop > 0) safeTop + pad else maxOf(dp(2), (statusBarH - parts.height) / 2),
            height = parts.height,
            parts = parts,
            clearTop = maxOf(statusBarH, safeTop) + pad,
            cutoutRect = cutout,
        )
        if (cutout == null || cutout.isEmpty || screenW <= 0 || screenH <= 0 ||
            cutout.width() > parts.height || cutout.height() > parts.height) return plain

        val height = maxOf(parts.height, cutout.height() + 2 * pad)
        val top = cutout.centerY() - height / 2
        val hangs = top < dp(2)
        val h = if (hangs) maxOf(height, cutout.bottom + pad) else height
        val gapLeft = maxOf(0, cutout.left - pad)
        val gapRight = minOf(screenW, cutout.right + pad)
        val gap = gapRight - gapLeft
        val wrapped = plain.copy(y = if (hangs) 0 else top, height = h, hangsFromTop = hangs)

        // Start the gap after the label. On narrow displays compress only the label's reserved space.
        val room = gapLeft - left - parts.leading
        if (room >= parts.height * 5 / 4 && gapRight + parts.controls <= right) {
            val fitted = parts.copy(word = minOf(parts.word, room))
            return wrapped.copy(x = gapLeft - fitted.leading - fitted.word, parts = fitted,
                holeSide = HoleSide.BETWEEN, holeGapPx = gap)
        }

        // Edge cameras have the whole row on the inward side. Centre the lens in the round end.
        val radius = maxOf(h / 2, (gap + 1) / 2)
        if (gapRight + parts.plainWidth <= right) {
            val x = maxOf(0, cutout.centerX() - radius)
            return wrapped.copy(x = x, holeSide = HoleSide.LEFT_EDGE, holeGapPx = gapRight - x)
        }
        if (gapLeft - parts.plainWidth >= left) {
            val end = minOf(screenW, cutout.centerX() + radius)
            return wrapped.copy(x = gapLeft - parts.plainWidth, holeSide = HoleSide.RIGHT_EDGE,
                holeGapPx = end - gapLeft)
        }
        return plain
    }
}
