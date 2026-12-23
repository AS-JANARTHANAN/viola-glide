//! Tests: the rules of the look, and every state of the bar as one picture.
use super::*;

/// Test only: paints every state of the bar and her bubble into one PPM picture at `dest`, each on a light and a
/// dark backdrop, and checks the pointer finds the pieces.
#[cfg(test)]
pub(super) unsafe fn fixture(ui: &mut Ui, dest: &std::path::Path) {
    let back = |d: Duration| Instant::now().checked_sub(d).unwrap_or_else(Instant::now);
    ui.born = back(Duration::from_secs(3));
    let settle = |ui: &mut Ui| {
        ui.paint_bar();
        let old = Duration::from_secs(2);
        if let Some(c) = ui.chip_fade.as_mut() {
            c.at = c.at.checked_sub(old).unwrap_or(c.at);
        }
        if let Some(c) = ui.chip2.as_mut() {
            c.2 = c.2.checked_sub(old).unwrap_or(c.2);
        }
        if let Some(c) = ui.compose.as_mut() {
            c.at = c.at.checked_sub(old).unwrap_or(c.at);
        }
        ui.paint_bar();
        (ui.bar.buf.clone(), ui.bar.w, ui.bar.h)
    };
    let mut shots: Vec<(Vec<[f32; 4]>, i32, i32)> = Vec::new();
    ui.note = "Starting…".into();
    shots.push(settle(ui));
    ui.rest = Some(true);
    shots.push(settle(ui));
    ui.rest = None;
    ui.note = "Clicking Download".into();
    ui.cue = ActionCue::Clicking;
    ui.title = "Download the photo editor".into();
    shots.push(settle(ui));
    let (mx, my) = (ui.lay.mark[0] as i32, ui.lay.mark[1] as i32);
    assert_eq!(ui.hit(mx, my), Hover::Mark);
    assert_eq!(ui.hit(ui.lay.stop[0] as i32, ui.lay.stop[1] as i32), Hover::Stop);
    assert_eq!(ui.hit((ui.lay.chip[0] + 40.0) as i32, ui.lay.chip[1] as i32 + 4), Hover::Chip);
    assert_eq!(ui.hit(2, 2), Hover::None);
    ui.hover = Hover::Mark;
    shots.push(settle(ui));
    let (bx, by) = (ui.lay.badge[0] as i32, ui.lay.badge[1] as i32);
    assert_eq!(ui.hit(bx, by), Hover::MarkClose);
    ui.hover = Hover::None;
    ui.open_compose(String::new());
    if let Some(c) = ui.compose.as_mut() {
        c.focused = true;
    }
    ui.born = back(Duration::from_millis(3200)); // the caret is on
    shots.push(settle(ui));
    assert_eq!(ui.hit(ui.lay.send[0] as i32, ui.lay.send[1] as i32), Hover::Send);
    assert_eq!(ui.hit((ui.lay.head[0] + 120.0) as i32, ui.lay.mark[1] as i32), Hover::Compose);
    let told = std::rc::Rc::new(RefCell::new(Vec::new()));
    let hears = told.clone();
    ui.on_mic = Box::new(move |w| hears.borrow_mut().push(w));
    ui.mic = Mic::Ready;
    shots.push(settle(ui));
    ui.press_send(); // back to voice: the box closes, and it listens
    assert!(ui.mic == Mic::Listening && *told.borrow() == ["start"] && ui.compose.as_ref().is_none_or(|c| c.closing));
    ui.compose = None;
    ui.rest = Some(false);
    assert_eq!(ui.chip_text(), "Listening");
    ui.mic_level = 0.8;
    shots.push(settle(ui));
    ui.open_compose(String::new()); // a touch: he types, and nothing listens
    assert!(ui.mic == Mic::Ready && told.borrow().last() == Some(&"cancel"));
    assert_eq!(ui.chip_text(), "Ready");
    for how in ["clicked away", "Esc", "Enter"] {
        let before = told.borrow().len();
        match how {
            "clicked away" => ui.close_compose(false),
            "Esc" => ui.typed(0x1B),
            _ => {
                ui.typed(b'h' as u16);
                ui.typed(0x0D);
            }
        }
        ui.compose = None;
        ui.rest = Some(false);
        assert_eq!(ui.chip_text(), "Listening", "{how}"); // never left on "Ready"
        assert_eq!(told.borrow()[before..], ["start"], "{how}");
        ui.open_compose(String::new());
    }
    ui.title.clear();
    told.borrow_mut().truncate(2);
    ui.mic = Mic::Deaf;
    ui.press_send(); // nothing can listen: it asks why, and the box stays
    assert!(ui.mic == Mic::Deaf && told.borrow().len() == 3 && ui.compose.as_ref().is_some_and(|c| !c.closing));
    told.borrow_mut().truncate(1);
    ui.rest = None;
    ui.mic = Mic::Listening;
    ui.press_send();
    ui.press_send(); // a second press while it writes changes nothing
    shots.push(settle(ui));
    assert_eq!(*told.borrow(), ["start", "stop"]);
    ui.heard("yes".into(), false, false); // a question is open: the words wait in the box for his Enter
    assert!(ui.mic == Mic::Ready && ui.compose.as_ref().is_some_and(|c| !c.closing && c.text == "yes"));
    ui.typed(0x7F);
    ui.mic = Mic::Listening;
    ui.heard("open chrome".into(), true, true); // one part is on its way, and it listens on
    assert!(ui.mic == Mic::Listening && ui.compose.as_ref().is_some_and(|c| !c.closing && c.text.is_empty()) && ui.title == "open chrome");
    ui.title.clear();
    ui.typed(b'a' as u16); // typing ends the listening
    assert!(ui.mic == Mic::Ready && told.borrow().last() == Some(&"cancel"));
    ui.typed(0x08);
    let open = ui.compose.take();
    ui.heard("scroll down".into(), true, false); // the box closed while he spoke: his words still go
    assert!(ui.compose.is_none() && ui.title == "scroll down");
    ui.title.clear();
    ui.compose = open;
    ui.mic = Mic::Off;
    for ch in "Open Calculator and multiply 12 by 12".encode_utf16() {
        ui.typed(ch);
    }
    shots.push(settle(ui));
    ui.typed(0x7F);
    ui.typed(0x08);
    assert!(ui.compose.as_ref().is_some_and(|c| c.text == "Open Calculator and multiply 12 by"), "{:?}", ui.compose.as_ref().map(|c| c.text.clone()));
    if let Some(c) = ui.compose.as_mut() {
        c.text = "கால்குலேட்டரை திறந்து 12 × 12 போடு".into();
    }
    shots.push(settle(ui));
    ui.compose = None;
    ui.cue = ActionCue::WaitingApproval;
    ui.chip2 = Some(("check".into(), "Checking this step…".into(), Instant::now()));
    shots.push(settle(ui));
    ui.cue = ActionCue::Typing;
    ui.chip2 = Some(("slow".into(), "Slow connection".into(), Instant::now()));
    ui.said = Some(Caption { text: "open youtube and play some lofi music".into(), done: false, at: back(Duration::from_secs(1)) });
    shots.push(settle(ui));
    ui.chip2 = None;
    ui.title = "யூடியூபில் லோஃபி பாட்டு".into();
    ui.said = Some(Caption { text: "யூடியூப் திறந்து லோஃபி பாட்டு போடு".into(), done: false, at: back(Duration::from_secs(1)) });
    shots.push(settle(ui));
    ui.said = None;
    ui.title.clear();
    ui.cue = ActionCue::Paused;
    shots.push(settle(ui));
    ui.reduced = true;
    ui.cue = ActionCue::Success;
    ui.title = "Calculator: 12 × 12 = 144".into();
    shots.push(settle(ui));
    ui.reduced = false;
    for text in [
        "Which account should I sign in with?",
        "I filled in your name and email. The form also asks for a phone number. Should I leave it empty, or do you want to type it yourself?",
        "எந்த அக்கவுண்ட்ல லாகின் பண்ணணும்?",
    ] {
        ui.bub_shown = Some(Caption { text: text.into(), done: true, at: Instant::now() });
        ui.paint_bubble();
        shots.push((ui.bub.buf.clone(), ui.bub.w, ui.bub.h));
    }

    // a question beside a field, with its answers: only his own press answers it
    let got: std::rc::Rc<RefCell<Vec<(String, usize, String)>>> = Default::default();
    let seen = got.clone();
    ui.on_answer = Box::new(move |id, i, c| seen.borrow_mut().push((id, i, c)));
    let field = RECT { left: 300, top: 400, right: 520, bottom: 430 };
    let ask = |id: &str, choices: &[&str]| Ask {
        id: id.into(),
        choices: choices.iter().map(|c| c.to_string()).collect(),
        spots: vec![],
        buttons: vec![],
        close: [0.0; 3],
    };
    ui.bub_near = Some(field);
    ui.ask = Some(ask("q1", &["Yes", "No"]));
    ui.bub_shown = Some(Caption { text: "Shall I press Send on this mail to the team?".into(), done: true, at: Instant::now() });
    ui.paint_bubble();
    shots.push((ui.bub.buf.clone(), ui.bub.w, ui.bub.h));
    let yes = ui.ask.as_ref().map(|a| a.buttons[0]).expect("drawn");
    let (yx, yy) = (((yes[0] + yes[2]) * 0.5) as i32, ((yes[1] + yes[3]) * 0.5) as i32);
    assert_eq!(ui.bub_hit(yx, yy), Some(0));
    let close = ui.ask.as_ref().map(|a| a.close).expect("drawn");
    assert_eq!(ui.bub_hit(close[0] as i32, close[1] as i32), Some(usize::MAX));
    ui.bub_hover = Some(0);
    ui.paint_bubble();
    shots.push((ui.bub.buf.clone(), ui.bub.w, ui.bub.h));
    ui.press_bubble(Some(0), false); // Viola's own (injected) click on Yes: nothing happens
    assert!(got.borrow().is_empty() && ui.ask.is_some(), "an injected click must not answer");
    ui.press_bubble(Some(0), true);
    assert_eq!(got.borrow().as_slice(), &[("q1".to_string(), 0, "Yes".to_string())]);
    assert!(ui.ask.is_none() && ui.bub_shown.is_none());
    ui.bub_near = Some(field);
    ui.ask = Some(ask("q2", &["சரி", "வேண்டாம்"]));
    ui.bub_shown = Some(Caption { text: "இந்த மெயிலை பிரியாவுக்கு அனுப்பட்டுமா?".into(), done: true, at: Instant::now() });
    ui.paint_bubble();
    shots.push((ui.bub.buf.clone(), ui.bub.w, ui.bub.h));
    ui.bub_near = None;
    ui.ask = Some(ask("q3", &["Carry on", "Stop"]));
    ui.bub_shown = Some(Caption { text: "You started using the screen. Should I carry on?".into(), done: true, at: Instant::now() });
    ui.paint_bubble();
    shots.push((ui.bub.buf.clone(), ui.bub.w, ui.bub.h));
    ui.ask = None;
    ui.bub_shown = None;
    // the safety chip while a step waits for his yes, then a refused step
    ui.title = "Send the report to the team".into();
    ui.cue = ActionCue::WaitingApproval;
    ui.chip2 = Some(("check".into(), "Waiting for your yes".into(), Instant::now()));
    shots.push(settle(ui));
    ui.chip2 = None;
    ui.cue = ActionCue::Clicking;
    ui.stopped = Some(("\u{201c}Pay ₹499 with UPI\u{201d} was stopped: payments are never done by Viola.".into(), back(Duration::from_secs(1))));
    shots.push(settle(ui));
    assert_eq!(ui.hit(ui.lay.card_close[0] as i32, ui.lay.card_close[1] as i32), Hover::StoppedClose);

    let width = 2 * shots.iter().map(|s| s.1).max().unwrap_or(1);
    let height: i32 = shots.iter().map(|s| s.2).sum();
    let mut pixels = Vec::with_capacity((width * height * 3) as usize);
    for (buf, w, h) in &shots {
        for y in 0..*h {
            for x in 0..width {
                let half = width / 2;
                let (bg, sx) = if x < half { ([232.0f32, 236.0, 244.0], x) } else { ([24.0, 28.0, 36.0], x - half) };
                let p = if sx < *w { buf[(y * w + sx) as usize] } else { [0.0; 4] };
                for k in 0..3 {
                    pixels.push((p[k] + (1.0 - p[3] / 255.0) * bg[k]).round().clamp(0.0, 255.0) as u8);
                }
            }
        }
    }
    let mut bytes = format!("P6\n{width} {height}\n255\n").into_bytes();
    bytes.extend(pixels);
    std::fs::write(dest, bytes).expect("write the fixture picture");
}

#[cfg(test)]
mod cursor_tests {
    use super::*;

    #[test]
    fn master_is_strictly_premultiplied_once() {
        assert_eq!(CURSOR_MASTER.len(), MASTER_N * MASTER_N * 4);
        for chunk in CURSOR_MASTER.chunks_exact(4) {
            let (r, g, b, a) = (chunk[0], chunk[1], chunk[2], chunk[3]);
            assert!(r <= a && g <= a && b <= a, "invalid premult: {chunk:?}");
        }
    }

    #[test]
    fn the_crystal_is_violet_with_its_tip_on_the_spot_and_clear_far_away() {
        for s in [1.0, 1.25, 1.5, 2.0, 2.25] {
            let sp = Sprite::for_scale(s);
            assert!(sp.off_x >= 0 && sp.off_y >= 0);
            assert!(sp.off_x as usize + sp.n <= SIDE as usize, "fits X at {s}");
            assert!(sp.off_y as usize + sp.n <= SIDE as usize, "fits Y at {s}");

            let tip_px = cursor_pixel(&sp, s, TIP as i32, TIP as i32, None);
            assert!(
                tip_px[3] > 60.0,
                "tip hotspot missed cursor at {s}: {tip_px:?}"
            );

            let body = cursor_pixel(
                &sp,
                s,
                TIP as i32 + (4.0 * s) as i32,
                TIP as i32 + (10.0 * s) as i32,
                None,
            );
            assert!(body[3] > 200.0, "opaque at {s}: {body:?}");
            assert!(
                body[2] > body[1] && body[0] > body[1],
                "violet-lavender at {s}: {body:?}"
            );

            assert_eq!(
                cursor_pixel(&sp, s, TIP as i32 - 6, TIP as i32 - 6, None)[3],
                0.0
            );
            assert_eq!(cursor_pixel(&sp, s, SIDE - 1, 0, None)[3], 0.0);
        }
        let sp = Sprite::for_scale(1.25);
        let ring = cursor_pixel(&sp, 1.25, TIP as i32 - 15, TIP as i32, Some((15.0, 0.8)));
        assert!(ring[3] > 150.0, "{ring:?}");
    }

    #[test]
    fn cursor_flight_scales_with_distance_and_respects_reduced_motion() {
        let short_hop = flight_duration(48.0, 1.0, false);
        let long_move = flight_duration(1200.0, 1.0, false);
        assert!(short_hop < long_move);
        assert!(short_hop <= Duration::from_millis(60));
        assert!(long_move <= Duration::from_millis(180));
        assert_eq!(flight_duration(1200.0, 1.0, true), Duration::ZERO);
    }

    #[test]
    fn the_guide_box_belongs_to_one_page() {
        for (a, b) in [("(3) Inbox - Mail", "(4) Inbox - Mail"), ("notes.txt - Editor", "*notes.txt - Editor"), ("Song 0:03", "Song 0:04")] {
            assert_eq!(page_name(a), page_name(b));
        }
        for (a, b) in [("Practice editor - Chrome", "Practice icons - Chrome"), ("படம் - Chrome", "பாட்டு - Chrome")] {
            assert_ne!(page_name(a), page_name(b));
        }
    }

    #[test]
    fn drawer_clamps_to_multi_monitor_and_clipped_targets() {
        let left_mon = RECT {
            left: -1920,
            top: 0,
            right: 0,
            bottom: 1040,
        };
        let screen = RECT { left: 0, top: 0, right: 1920, bottom: 1040 };
        for (at, above) in [((700, 420, 860, 460), true), ((900, 4, 1000, 30), false), ((0, 0, 1920, 1040), false), ((1900, 1020, 1920, 1040), true), ((-50, 500, 10, 520), true)] {
            let at = RECT { left: at.0, top: at.1, right: at.2, bottom: at.3 };
            let (all, ring, text) = guide_layout(at, (120, 30), 6, 8, screen);
            assert!(ring.left < ring.right && ring.top < ring.bottom, "{ring:?}");
            assert_eq!(text.bottom <= ring.top, above, "{ring:?} {text:?}");
            for r in [ring, text] {
                assert!(r.left >= 0 && r.top >= 0 && r.right <= 1920 && r.bottom <= 1040, "on the screen: {r:?}");
                assert!(r.left >= all.left && r.top >= all.top && r.right <= all.right && r.bottom <= all.bottom, "in the window: {r:?}");
            }
        }
        let (dx, dy) = clamp_drawer_rect(-2000, 12, 536, 62, 220, 8, left_mon);
        assert_eq!((dx, dy), (-1920, 82));

        let (dx2, dy2) = clamp_drawer_rect(-1200, 960, 536, 62, 220, 8, left_mon);
        assert_eq!(dx2, -1200);
        assert_eq!(dy2, 960 - 220 - 8);
    }

    #[test]
    fn the_pill_is_light_with_clear_corners_and_valid_colours() {
        let (w, h) = (324usize, 78usize);
        let mut buf = vec![[0.0f32; 4]; w * h];
        draw_card(&mut buf, w as i32, h as i32, 12.0, 12.0, 60.0, None);
        assert!(buf[0][3] < 5.0, "corner: {:?}", buf[0]);
        let mid = buf[(h / 2) * w + w / 2];
        assert!(mid[3] > 240.0 && mid[0] > 225.0, "light and readable: {mid:?}");
        for p in &buf {
            assert!(p[0] <= p[3] + 0.05 && p[1] <= p[3] + 0.05 && p[2] <= p[3] + 0.05, "{p:?}");
        }
        assert!(scaled_mark(32).iter().any(|p| p[3] > 200.0));
        // Glide's mark: opaque in its body, clear in the corners, and premultiplied once
        let g = scaled_rgba(GLIDE, 64);
        assert!(g.iter().any(|p| p[3] > 240.0) && g[0][3] < 1.0 && g[63][3] < 1.0);
        assert!(g.iter().all(|p| p[0] <= p[3] + 0.05 && p[1] <= p[3] + 0.05 && p[2] <= p[3] + 0.05));
    }

    #[test]
    fn the_wobble_stays_in_its_room_and_comes_to_rest() {
        let (room_w, room_h) = (1.0 + 30.0 / 210.0, 1.0 + 30.0 / 300.0);
        for n in 0..=95 {
            let t = n as f32 / 100.0;
            for k in 0..=10 {
                let v = k as f32 / 10.0;
                assert!(Wobble::width(true, t, v) < room_w, "wide at {t}");
                assert!(Wobble::height(true, t, v, 0.15) < room_h, "tall at {t}");
            }
        }
        let end = (Wobble::width(true, WOBBLE_OPEN, 1.0) - 1.0).abs();
        assert!(end < 0.004, "no jump at the end: {end}");
        assert!(Wobble::fade(false, WOBBLE_CLOSE) < 0.01);
    }

    #[test]
    fn action_cues_never_confuse_failure_with_success() {
        assert_eq!(ActionCue::from_note("Click failed"), ActionCue::Failure);
        assert_ne!(ActionCue::Failure.color(), ActionCue::Success.color());
        assert_ne!(ActionCue::Failure.label(), ActionCue::Success.label());
        assert_eq!(
            ActionCue::from_note("Waiting for you"),
            ActionCue::WaitingApproval
        );
        assert_eq!(ActionCue::from_note("Scrolling down"), ActionCue::Scrolling);
    }
}

#[test]
fn drawer_fixture() {
    assert!(std::hint::black_box(BASE_H) - 16. >= 44.);
    if std::env::var_os("VIOLA_TEST_DRAWER").is_some() {
        let (_, rx) = channel();
        unsafe {
            ui_thread(
                rx,
                Box::new(|| {}),
                Box::new(|_| {}),
                Box::new(|_, _, _| {}),
                Box::new(|_| {}),
                Arc::new(Mutex::new(vec![])),
                Arc::new(Mutex::new(vec![])),
                Arc::new(Mutex::new(None)),
                Arc::new(AtomicBool::new(false)),
                Arc::new(Mutex::new(PerfStats::default())),
            );
        }
    }
}
