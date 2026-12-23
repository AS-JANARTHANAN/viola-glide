//! Fonts, and how much room words need.
use super::*;

pub(super) fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16().collect()
}

pub(super) fn chars(s: &str, n: usize) -> String {
    s.chars().take(n).collect()
}

/// Tamil, Hindi and the other Indian scripts need Nirmala UI; Segoe UI has none of their letters.
pub(super) fn indic(s: &str) -> bool {
    s.chars().any(|c| ('\u{0900}'..='\u{0DFF}').contains(&c))
}

/// Uses `ANTIALIASED_QUALITY` (grayscale AA) so text composites cleanly over translucent ARGB layers.
pub(super) unsafe fn font(dpi: u32, pt: i32, face: &str, weight: i32) -> HFONT {
    let px = (pt as f64 * dpi as f64 / 72.0).round() as i32;
    CreateFontW(
        -px,
        0,
        0,
        0,
        weight,
        0,
        0,
        0,
        DEFAULT_CHARSET,
        OUT_DEFAULT_PRECIS,
        CLIP_DEFAULT_PRECIS,
        ANTIALIASED_QUALITY,
        0,
        &HSTRING::from(face),
    )
}

pub(super) unsafe fn line_h(dc: HDC, f: HFONT) -> i32 {
    let old = SelectObject(dc, f.into());
    let mut tm = TEXTMETRICW::default();
    let _ = GetTextMetricsW(dc, &mut tm);
    SelectObject(dc, old);
    tm.tmHeight
}

pub(super) unsafe fn text_w(dc: HDC, f: HFONT, s: &str) -> i32 {
    let old = SelectObject(dc, f.into());
    let mut size = SIZE::default();
    let _ = GetTextExtentPoint32W(dc, &wide(s), &mut size);
    SelectObject(dc, old);
    size.cx
}

pub(super) unsafe fn wrapped_h(dc: HDC, f: HFONT, s: &str, width: i32) -> i32 {
    let old = SelectObject(dc, f.into());
    let mut r = RECT {
        left: 0,
        top: 0,
        right: width,
        bottom: 0,
    };
    let mut buf = wide(s);
    DrawTextW(
        dc,
        &mut buf,
        &mut r,
        DT_CALCRECT | DT_WORDBREAK | DT_NOPREFIX | DT_LEFT,
    );
    SelectObject(dc, old);
    r.bottom - r.top
}

pub(super) unsafe fn button_size(dc: HDC, f: HFONT, scale: f64) -> (i32, i32) {
    (
        text_w(dc, f, "Open in Viola app  ↗") + (28.0 * scale).round() as i32,
        line_h(dc, f) + (24.0 * scale).round() as i32,
    )
}
