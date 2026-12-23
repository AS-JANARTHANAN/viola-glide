//! The takeover overlay of Glide, Viola's screen control (22 Dec 2026 design): Glide's floating mark
//! (two violet swooshes; her reply bubble keeps Viola's own mark) at the top of the screen, a dark
//! glass status chip under it (state, then the task) with a round stop button, a second chip for a slow page or a
//! safety check, his words as a caption, her replies in a bubble that sizes itself to the text and sits next to her
//! cursor, and an input box the mark turns into when he clicks it. Plus the details card, the edge tab and her cursor.
//! Never steals focus (`WS_EX_NOACTIVATE`), except while he types in the input box; the cursor is click-through.

use std::cell::RefCell;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::{channel, Receiver, SendError, Sender};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};
use windows::core::{w, HSTRING};
use windows::Win32::Foundation::{COLORREF, HWND, LPARAM, LRESULT, POINT, RECT, SIZE, WPARAM};
use windows::Win32::Graphics::Dwm::DwmFlush;
use windows::Win32::Graphics::Gdi::*;
use windows::Win32::System::LibraryLoader::GetModuleHandleW;
use windows::Win32::UI::HiDpi::GetDpiForSystem;
use windows::Win32::UI::Input::KeyboardAndMouse::{
    GetAsyncKeyState, ReleaseCapture, SetCapture, SetFocus, TrackMouseEvent, TME_LEAVE, TRACKMOUSEEVENT, VK_LBUTTON,
};
use windows::Win32::UI::WindowsAndMessaging::*;
use crate::{vee, win};

mod bar;
mod bubble;
mod compose;
mod cues;
mod cursor;
mod details;
mod door;
mod frame;
mod guide;
mod motion;
mod paint;
#[cfg(test)]
mod pictures;
mod place;
mod pointer;
mod surface;
mod text;

pub use cues::*;
pub use cursor::*;
pub use door::*;
pub use motion::*;
pub use place::*;
use guide::*;
use paint::*;
use surface::*;
use text::*;
use details::open_app;
#[cfg(test)]
use pictures::fixture;

// The details card stays light glass with dark text; the bar itself is dark glass (below).
const ACCENT: u32 = 0x7C5CF0;
const INK: u32 = 0x17131F;
/// Room around the pieces for their shadow.
const SHADOW: f64 = 12.0;
/// The bar window: as wide as the widest piece (the caption), as tall as what shows (at least mark + chip).
const BASE_W: f64 = 440.0 + 2.0 * SHADOW;
const BASE_H: f64 = TOP + MARK_D + GAP + CHIP_H + SHADOW;
/// Pieces of the bar, in logical pixels.
const TOP: f64 = 6.0;
const MARK_D: f64 = 46.0;
const GAP: f64 = 6.0;
const CHIP_H: f64 = 30.0;
const CHIP2_H: f64 = 26.0;
const COMPOSE_W: f64 = 380.0;
const CAPTION_W: f64 = 420.0;
const BUBBLE_W: f64 = 380.0;
/// Dark glass (ink #1E1933), its text, and Viola's violet.
const GLASS: [f32; 3] = [30.0, 25.0, 51.0];
const GLASS_A: f32 = 0.86;
const ON_GLASS: u32 = 0xF6F3FF;
const ON_GLASS_SOFT: u32 = 0xB9B1D6;
const VIOLET: [f32; 3] = [124.0, 92.0, 240.0];
const LAVENDER: [f32; 3] = [183.0, 157.0, 251.0];
/// Morph of the mark into the input box and back, and the cross-fade of the chip's text.
const MORPH_OPEN: f32 = 0.16;
const MORPH_CLOSE: f32 = 0.13;
const FADE: f32 = 0.15;
/// Room around the card: its shadow, and the wobble when it opens.
const CARD_PAD: f64 = 30.0;
const BASE_CARD_W: f64 = 420.0 + 2.0 * CARD_PAD;
const BASE_TAB_W: f64 = 16.0;
const BASE_TAB_H: f64 = 84.0;
/// The logo, 96 x 96, straight RGBA.
const MARK: &[u8] = include_bytes!("../../assets/viola_mark_96.rgba");
/// Glide's mark for dark glass, 96 x 96, straight RGBA (branding/glide/make_glide_assets.py). It is wide and low, so it
/// is drawn bigger on its disc than Viola's round mark.
const GLIDE: &[u8] = include_bytes!("../../assets/glide_on_dark_96.rgba");
const GLIDE_K: f64 = 0.8;
const WM_MOUSELEAVE: u32 = 0x02A3;

// --- Per-pixel ARGB layered surface & jelly-glass primitives -----------------------------------------------

/// Where the bar's pieces were drawn last, in the bar window's pixels (for the pointer).
#[derive(Clone, Copy, Default)]
struct Lay {
    /// The mark's square, or the input box.
    head: [f32; 4],
    /// The mark: middle and radius.
    mark: [f32; 3],
    /// The close badge (radius 0 while hidden), the input box's send button, the stop button.
    badge: [f32; 3],
    send: [f32; 3],
    chip: [f32; 4],
    stop: [f32; 3],
    /// The stopped card's close badge (radius 0 while there is no card).
    card_close: [f32; 3],
    /// The bottom of what shows.
    used: f32,
}

// --- State of the overlay ------------------------------------------------------------------------------------

#[derive(Clone, Copy, PartialEq, Eq)]
enum Side {
    Left,
    Right,
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum Hover {
    None,
    /// The mark: a click opens the input box, a drag moves the bar.
    Mark,
    /// The small close badge on the mark (shown while the pointer is on it): stop and hide.
    MarkClose,
    /// The status chip: a click opens the details card.
    Chip,
    Stop,
    /// The input box, its close badge and its send button.
    Compose,
    ComposeClose,
    Send,
    /// The close badge of the stopped card.
    StoppedClose,
}

/// What the chip says, and when it last changed (its text and width ease from the old to the new).
#[derive(Clone)]
struct Fading {
    old: String,
    now: String,
    at: Instant,
    w_from: f32,
    w_to: f32,
}

/// His words under the chips, or her reply in the bubble.
#[derive(Clone)]
struct Caption {
    text: String,
    done: bool,
    at: Instant,
}

/// The input box: what he typed, when it opened (or began to close), where the keyboard was before.
struct Compose {
    text: String,
    at: Instant,
    closing: bool,
    focused: bool,
    before: HWND,
    surrogate: u16,
}

/// A question in her bubble with answer buttons, and where they were drawn (bubble window pixels).
struct Ask {
    id: String,
    choices: Vec<String>,
    spots: Vec<Option<RECT>>,
    buttons: Vec<[f32; 4]>,
    close: [f32; 3],
}

enum Then {
    Nothing,
    /// Out of sight once it has faded.
    Hidden(HWND),
    Docked(Side),
    Gone,
}

struct Anim {
    hwnd: HWND,
    from: (f64, f64, f64),
    to: (f64, f64, f64),
    start: Instant,
    ms: f64,
    then: Then,
}

struct Fonts {
    title: HFONT,
    note: HFONT,
    goal: HFONT,
    small_bold: HFONT,
    dot: HFONT,
    row: HFONT,
    button: HFONT,
    /// The bar's own text, each with a twin for Tamil and other Indian scripts (Nirmala UI shapes them).
    chip: HFONT,
    chip_in: HFONT,
    caption: HFONT,
    caption_in: HFONT,
    input: HFONT,
    input_in: HFONT,
}

struct Ui {
    rx: Receiver<Msg>,
    on_stop: Box<dyn Fn()>,
    on_typed: Box<dyn Fn(String)>,
    hot: Arc<Mutex<Vec<RECT>>>,
    /// Her reply bubble: its own window, next to her cursor or what she asks about.
    bub: LayerSurface,
    guide: LayerSurface,
    guide_until: Option<Instant>,
    guide_on: Option<(isize, String)>, // the window and page the guide box belongs to
    guide_look: Instant,
    bub_shown: Option<Caption>,
    bub_near: Option<RECT>,
    /// The task title for the chip (explicit, or what he just typed), the chip's text as it fades, the second chip.
    title: String,
    chip_fade: Option<Fading>,
    chip2: Option<(String, String, Instant)>,
    /// His words under the chips.
    said: Option<Caption>,
    compose: Option<Compose>,
    mic: Mic,
    mic_level: f32,
    /// He was speaking to it before he typed: when the box closes, it listens again.
    voice: bool,
    on_mic: Box<dyn Fn(&'static str)>,
    /// What was under the pointer when the button went down.
    pressed: Hover,
    /// The mark at twice its drawn size, premultiplied: rotated and scaled from this every frame. Viola's (her bubble)
    /// and Glide's (the bar's floating mark and the input box it turns into).
    mark_big: Vec<[f32; 4]>,
    glide_big: Vec<[f32; 4]>,
    /// Where the pieces were drawn last; whether the box is open (the host then leaves his keys alone).
    lay: Lay,
    typing: Arc<AtomicBool>,
    /// When her bubble goes; whether it shows the question on the board (it goes when that is answered).
    bub_until: Option<Instant>,
    bub_from_board: bool,
    on_answer: Box<dyn Fn(String, usize, String)>,
    ask: Option<Ask>,
    /// Which part of her bubble the pointer is on: an answer, or usize::MAX for its close badge.
    bub_hover: Option<usize>,
    bub_hot: Arc<Mutex<Option<RECT>>>,
    /// Where her bubble goes on the screen (worked out when it is painted).
    bub_at: (i32, i32),
    /// The stopped card's words, and when they came.
    stopped: Option<(String, Instant)>,
    stats: Arc<Mutex<PerfStats>>,
    tick_times: Vec<f64>,
    bar_paints: usize,
    cursor_renders: usize,
    scale: f64,
    reduced: bool,
    bar_w: i32,
    bar_h: i32,
    tab_w: i32,
    tab_h: i32,
    mon_work: RECT,
    fonts: Fonts,
    bar: LayerSurface,
    tab: LayerSurface,
    det: LayerSurface,
    det_w: i32,
    det_h: i32,
    det_open: bool,
    x: i32,
    y: i32,
    docked: Option<Side>,
    ox: i32,
    oy: i32,
    moved: bool,
    dragging: bool,
    hover: Hover,
    note: String,
    mood: vee::Mood,
    mood_at: Instant,
    cue: ActionCue,
    /// Live with no task: Some(listening on a call).
    rest: Option<bool>,
    wobble: Option<Wobble>,
    board: Board,
    anims: Vec<Anim>,
    born: Instant,
    last_draw: Instant,
    /// Something moves (a picture for every refresh of the screen); the bar shows at all.
    pace: (bool, bool),
    bar_dirty: bool,
    closing: bool,
    pointer: Option<Pointer>,
}

thread_local! {
    static UI: RefCell<Option<Ui>> = const { RefCell::new(None) };
}

unsafe extern "system" fn wndproc(h: HWND, msg: u32, wp: WPARAM, lp: LPARAM) -> LRESULT {
    if msg == WM_MOUSEACTIVATE {
        // the input box takes the keyboard when he clicks it; everything else leaves his window in front
        let typing = UI.with(|cell| {
            cell.try_borrow()
                .ok()
                .and_then(|ui| ui.as_ref().map(|ui| h == ui.bar.hwnd && ui.compose.as_ref().is_some_and(|c| !c.closing)))
                .unwrap_or(false)
        });
        return LRESULT(if typing { MA_ACTIVATE } else { MA_NOACTIVATE } as isize);
    }
    let handled = UI.with(|cell| match cell.try_borrow_mut() {
        Ok(mut ui) => ui.as_mut().and_then(|ui| ui.handle(h, msg, wp, lp)),
        Err(_) => None,
    });
    match handled {
        Some(r) => r,
        None => DefWindowProcW(h, msg, wp, lp),
    }
}

#[allow(clippy::too_many_arguments)]
unsafe fn ui_thread(
    rx: Receiver<Msg>,
    on_stop: Box<dyn Fn()>,
    on_typed: Box<dyn Fn(String)>,
    on_answer: Box<dyn Fn(String, usize, String)>,
    on_mic: Box<dyn Fn(&'static str)>,
    wins: Arc<Mutex<Vec<isize>>>,
    hot: Arc<Mutex<Vec<RECT>>>,
    bub_hot: Arc<Mutex<Option<RECT>>>,
    typing: Arc<AtomicBool>,
    stats: Arc<Mutex<PerfStats>>,
) {
    win::init_dpi();
    let inst = GetModuleHandleW(None)
        .ok()
        .map(|m| m.into())
        .unwrap_or_default();
    let class = WNDCLASSEXW {
        cbSize: std::mem::size_of::<WNDCLASSEXW>() as u32,
        lpfnWndProc: Some(wndproc),
        hInstance: inst,
        hCursor: LoadCursorW(None, IDC_ARROW).unwrap_or_default(),
        lpszClassName: w!("VIOLA_OVERLAY"),
        ..Default::default()
    };
    RegisterClassExW(&class);

    let dpi = GetDpiForSystem();
    let scale = dpi as f64 / 96.0;
    let reduced = reduced_motion_enabled();
    let bar_w = (BASE_W * scale).round() as i32;
    let bar_h = (BASE_H * scale).round() as i32;
    let tab_w = (BASE_TAB_W * scale).round() as i32;
    let tab_h = (BASE_TAB_H * scale).round() as i32;
    let det_w = (BASE_CARD_W * scale).round() as i32;

    let mon_work = monitor_work_at(0, 0);
    let sw = mon_work.right - mon_work.left;

    let fonts = Fonts {
        title: font(dpi, 11, "Segoe UI Semibold", 600),
        note: font(dpi, 9, "Segoe UI", 400),
        goal: font(dpi, 12, "Segoe UI Semibold", 600),
        small_bold: font(dpi, 9, "Segoe UI Semibold", 600),
        dot: font(dpi, 8, "Segoe UI", 400),
        row: font(dpi, 10, "Segoe UI", 400),
        button: font(dpi, 10, "Segoe UI Semibold", 600),
        chip: font(dpi, 9, "Segoe UI Semibold", 600),
        chip_in: font(dpi, 9, "Nirmala UI", 400),
        caption: font(dpi, 10, "Segoe UI", 400),
        caption_in: font(dpi, 10, "Nirmala UI", 400),
        input: font(dpi, 11, "Segoe UI", 400),
        input_in: font(dpi, 11, "Nirmala UI", 400),
    };

    let x = mon_work.left + (sw - bar_w) / 2;
    let y0 = mon_work.top + (2.0 * scale).round() as i32;
    let bar_hwnd = popup(WS_EX_LAYERED, x, y0, bar_w, bar_h);
    let tab_hwnd = popup(WS_EX_LAYERED, mon_work.left, y0, tab_w, tab_h);
    let det_hwnd = popup(WS_EX_LAYERED, x, y0 + bar_h, det_w, 140);
    let bub_hwnd = popup(WS_EX_LAYERED | WS_EX_TRANSPARENT, x, y0 + bar_h, 40, 40);
    let guide_hwnd = popup(WS_EX_LAYERED | WS_EX_TRANSPARENT, x, y0 + bar_h, 8, 8);

    let bar = LayerSurface::new(bar_hwnd, x, y0, bar_w, bar_h, 1.0).expect("bar layered surface");
    let tab = LayerSurface::new(tab_hwnd, mon_work.left, y0, tab_w, tab_h, 0.96)
        .expect("tab layered surface");
    let det = LayerSurface::new(det_hwnd, x, y0 + bar_h, det_w, 140, 0.0)
        .expect("det layered surface");
    let bub = LayerSurface::new(bub_hwnd, x, y0 + bar_h, 40, 40, 1.0).expect("bubble layered surface");
    let guide = LayerSurface::new(guide_hwnd, x, y0 + bar_h, 8, 8, 1.0).expect("guide layered surface");

    if let Ok(mut w) = wins.lock() {
        *w = vec![
            bar_hwnd.0 as isize,
            tab_hwnd.0 as isize,
            det_hwnd.0 as isize,
        ];
    }
    if !cfg!(test) {
        let _ = ShowWindow(bar_hwnd, SW_SHOWNOACTIVATE);
    }
    SetTimer(Some(bar_hwnd), 1, 48, None);

    let now = Instant::now();
    let mark_px = (MARK_D * 0.62 * scale * 2.0).round() as i32;
    let glide_px = (MARK_D * GLIDE_K * scale * 2.0).round() as i32;
    let mut ui = Ui {
        rx,
        on_stop,
        on_typed,
        hot,
        bub,
        guide,
        guide_until: None,
        guide_on: None,
        guide_look: Instant::now(),
        bub_shown: None,
        bub_near: None,
        title: String::new(),
        chip_fade: None,
        chip2: None,
        said: None,
        compose: None,
        mic: Mic::Off,
        mic_level: 0.0,
        voice: false,
        on_mic,
        pressed: Hover::None,
        mark_big: scaled_mark(mark_px),
        glide_big: scaled_rgba(GLIDE, glide_px),
        lay: Lay::default(),
        typing,
        bub_until: None,
        bub_from_board: false,
        on_answer,
        ask: None,
        bub_hover: None,
        bub_hot,
        bub_at: (x, y0),
        stopped: None,
        stats,
        tick_times: Vec::with_capacity(512),
        bar_paints: 0,
        cursor_renders: 0,
        scale,
        reduced,
        bar_w,
        bar_h,
        tab_w,
        tab_h,
        mon_work,
        fonts,
        bar,
        tab,
        det,
        det_w,
        det_h: 140,
        det_open: false,
        x,
        y: y0,
        docked: None,
        ox: 0,
        oy: 0,
        moved: false,
        dragging: false,
        hover: Hover::None,
        note: "Starting…".into(),
        mood: vee::Mood::Thinking,
        mood_at: now,
        cue: ActionCue::Reading,
        rest: None,
        wobble: None,
        board: Board::default(),
        anims: Vec::new(),
        born: now,
        last_draw: now,
        pace: (true, true),
        bar_dirty: true,
        closing: false,
        pointer: Pointer::new(dpi, x + bar_w / 2, y0 + bar_h + 30, reduced),
    };
    #[cfg(test)]
    if let Some(dest) = std::env::var_os("VIOLA_TEST_DRAWER") {
        fixture(&mut ui, std::path::Path::new(&dest));
        ui.free();
        return;
    }
    ui.paint_bar();
    ui.paint_tab();
    UI.with(|c| *c.borrow_mut() = Some(ui));

    // While something moves, one picture for every refresh of the screen: Windows' timer comes every 16 or 31 ms, as it
    // likes, and that showed as 30 pictures a second. At rest the timer is enough.
    let mut msg = MSG::default();
    let mut last = Instant::now();
    'on: loop {
        let moves = UI.with(|c| c.try_borrow().is_ok_and(|ui| ui.as_ref().is_some_and(|ui| ui.pace.0)));
        if !moves {
            if !GetMessageW(&mut msg, None, 0, 0).as_bool() {
                break;
            }
            let _ = TranslateMessage(&msg);
            DispatchMessageW(&msg);
            continue;
        }
        while PeekMessageW(&mut msg, None, 0, 0, PM_REMOVE).as_bool() {
            if msg.message == WM_QUIT {
                break 'on;
            }
            let _ = TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
        UI.with(|c| {
            if let Ok(mut ui) = c.try_borrow_mut() {
                if let Some(ui) = ui.as_mut() {
                    ui.tick();
                }
            }
        });
        next_frame(&mut last);
    }
    if let Ok(mut w) = wins.lock() {
        w.clear();
    }
    if let Some(ui) = UI.with(|c| c.borrow_mut().take()) {
        ui.free();
    }
}

/// Waits for the screen's next refresh. Where Windows can't tell (the screen is off), about 60 times a second.
unsafe fn next_frame(last: &mut Instant) {
    let told = DwmFlush().is_ok();
    let since = last.elapsed();
    if !told || since < Duration::from_millis(3) {
        std::thread::sleep(Duration::from_millis(16).saturating_sub(since));
    }
    *last = Instant::now();
}

impl Ui {
    fn sx(&self, logical: f64) -> i32 {
        (logical * self.scale).round() as i32
    }

    fn sxf(&self, logical: f64) -> f32 {
        (logical * self.scale) as f32
    }

    fn surface_mut(&mut self, h: HWND) -> Option<&mut LayerSurface> {
        if h == self.bar.hwnd {
            Some(&mut self.bar)
        } else if h == self.det.hwnd {
            Some(&mut self.det)
        } else if h == self.tab.hwnd {
            Some(&mut self.tab)
        } else if h == self.bub.hwnd {
            Some(&mut self.bub)
        } else if h == self.guide.hwnd {
            Some(&mut self.guide)
        } else {
            None
        }
    }

    fn record_stats(&self) {
        if let Ok(mut s) = self.stats.lock() {
            s.tick_samples = self.tick_times.len();
            s.bar_paints = self.bar_paints;
            s.cursor_renders = self.cursor_renders;
            if !self.tick_times.is_empty() {
                let mut sorted = self.tick_times.clone();
                sorted.sort_by(|a, b| a.total_cmp(b));
                let idx = ((sorted.len() as f64) * 0.95).floor() as usize;
                s.p95_tick_ms = sorted[idx.min(sorted.len() - 1)];
                s.max_tick_ms = *sorted.last().unwrap_or(&0.0);
                s.dropped_frames = sorted.iter().filter(|&&t| t > 18.0).count();
            }
        }
    }

    unsafe fn free(self) {
        self.record_stats();
        self.bar.free();
        self.tab.free();
        self.det.free();
        self.bub.free();
        self.guide.free();
        if let Some(p) = &self.pointer {
            let _ = DeleteDC(p.dc);
            let _ = DeleteObject(p.bmp.into());
        }
        let f = &self.fonts;
        for h in [
            f.title,
            f.note,
            f.goal,
            f.small_bold,
            f.dot,
            f.row,
            f.button,
            f.chip,
            f.chip_in,
            f.caption,
            f.caption_in,
            f.input,
            f.input_in,
        ] {
            let _ = DeleteObject(h.into());
        }
    }

    // --- The input box ----------------------------------------------------------------------------------------

    // --- Her reply bubble ------------------------------------------------------------------------------------

    // --- What the chip says -----------------------------------------------------------------------------------

    // --- Curvy frosted jelly-glass painting ----------------------------------------------------------------

    // --- The details card ---------------------------------------------------------
}

// --- Viola's own cursor ------------------------------------------------------------------------------------
