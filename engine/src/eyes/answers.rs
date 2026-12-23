//! What is asked about a window: did it change, is it at rest, a picture of it.
use super::*;

impl Eyes {
    /// Desktop pixels to fractions of the watched window, and back.
    pub(super) fn part(hwnd: HWND, v: &Value) -> Option<[f64; 4]> {
        let a: Vec<f64> = v.as_array()?.iter().filter_map(Value::as_f64).collect();
        let r = Self::bounds(hwnd);
        let (w, h) = ((r.right - r.left).max(1) as f64, (r.bottom - r.top).max(1) as f64);
        (a.len() == 4).then(|| {
            [
                (a[0] - r.left as f64) / w,
                (a[1] - r.top as f64) / h,
                (a[2] - r.left as f64) / w,
                (a[3] - r.top as f64) / h,
            ]
        })
    }

    pub(super) fn desktop(hwnd: HWND, f: Option<[f64; 4]>) -> Value {
        let r = Self::bounds(hwnd);
        let (w, h) = ((r.right - r.left) as f64, (r.bottom - r.top) as f64);
        match f {
            None => Value::Null,
            Some(f) => json!([
                (r.left as f64 + f[0] * w).floor(),
                (r.top as f64 + f[1] * h).floor(),
                (r.left as f64 + f[2] * w).ceil(),
                (r.top as f64 + f[3] * h).ceil()
            ]),
        }
    }

    /// Remember how the window looks now.
    pub(super) fn mark(&mut self, hwnd: HWND) -> Result<u64, String> {
        self.follow(hwnd)?;
        self.refresh()?;
        let grid = self.watch.as_ref().map(|w| w.grid.clone()).unwrap_or_default();
        let id = self.next;
        self.next += 1;
        self.marks.push_back(Mark { id, hwnd: hwnd.0 as isize, grid });
        while self.marks.len() > MARKS {
            self.marks.pop_front();
        }
        Ok(id)
    }

    /// What changed between two marks (b = 0: now). Marks of two windows, or forgotten ones, differ entirely.
    pub(super) fn diff(&mut self, a: u64, b: u64, skip: &Value) -> Result<Value, String> {
        let find = |m: &VecDeque<Mark>, id: u64| m.iter().find(|m| m.id == id).map(|m| (m.hwnd, m.grid.clone()));
        let Some((hwnd, old)) = find(&self.marks, a) else {
            return Ok(json!({"known": false, "share": 1.0}));
        };
        let hwnd_ = HWND(hwnd as *mut _);
        let new = if b == 0 {
            self.follow(hwnd_)?;
            self.refresh()?;
            self.watch.as_ref().map(|w| (hwnd, w.grid.clone()))
        } else {
            find(&self.marks, b)
        };
        let Some((_, new)) = new.filter(|n| n.0 == hwnd) else {
            return Ok(json!({"known": false, "share": 1.0}));
        };
        let (part, share) = differs(&old, &new, Self::part(hwnd_, skip));
        Ok(json!({"known": true, "box": Self::desktop(hwnd_, part), "share": share}))
    }

    /// Wait for the result of an action: until the window looks different from the mark and is quiet again.
    /// `most`: give up when nothing changes; `calm`: how long to wait at most for it to become quiet (a video never is).
    pub(super) fn settle(&mut self, v: &Value) -> Result<Value, String> {
        let ms = |k: &str, d: u64| Duration::from_millis(v.get(k).and_then(Value::as_u64).unwrap_or(d));
        let (most, calm, quiet) = (ms("most", 1200), ms("calm", 1200), ms("quiet", 50));
        let id = v.get("mark").and_then(Value::as_u64).unwrap_or(0);
        let Some((hwnd, before)) = self.marks.iter().find(|m| m.id == id).map(|m| (m.hwnd, m.grid.clone())) else {
            return Err("that mark is gone".into());
        };
        let hwnd = HWND(hwnd as *mut _);
        let skip = Self::part(hwnd, v.get("skip").unwrap_or(&Value::Null));
        let (start, stop) = (Instant::now(), self.cancel.load(Ordering::SeqCst));
        let mut moved: Option<(Instant, Instant, Grid)> = None; // first change, last change, how it looked then
        self.follow(hwnd)?;
        loop {
            if self.cancel.load(Ordering::SeqCst) != stop || unsafe { !IsWindow(Some(hwnd)).as_bool() } {
                break;
            }
            self.refresh()?;
            let now = Instant::now();
            let grid = &self.watch.as_ref().ok_or("lost the window")?.grid;
            match &mut moved {
                None => {
                    if differs(&before, grid, skip).0.is_some() {
                        moved = Some((now, now, grid.clone()));
                    } else if now - start >= most {
                        break;
                    }
                }
                Some((first, last, look)) => {
                    if differs(look, grid, None).0.is_some() {
                        (*last, *look) = (now, grid.clone());
                    }
                    if now - *last >= quiet || now - *first >= calm {
                        break;
                    }
                }
            }
            self.wait_frame(Duration::from_millis(15));
        }
        Ok(json!({"moved": moved.is_some(), "ms": start.elapsed().as_millis() as u64,
                  "first_ms": moved.map(|m| (m.0 - start).as_millis() as u64)}))
    }

    /// The picture a model gets: `from` "screen" (what he sees, pop-ups included) or "window" (hers, also when it is
    /// covered), private windows black, numbered boxes drawn, at most `width` pixels wide, as JPEG.
    pub(super) fn shot(&mut self, v: &Value) -> Result<Value, String> {
        let ints = |x: &Value| -> Vec<i64> { x.as_array().into_iter().flatten().filter_map(Value::as_i64).collect() };
        let (mut pic, left, top) = if v.get("from").and_then(Value::as_str) == Some("window") {
            let hwnd = HWND(v.get("hwnd").and_then(Value::as_i64).unwrap_or(0) as *mut _);
            self.follow(hwnd)?;
            let r = Self::bounds(hwnd);
            let pic = self
                .read(|data, pitch, w, h| {
                    let mut px = Vec::with_capacity(w * h * 4);
                    for row in data.chunks(pitch).take(h) {
                        px.extend_from_slice(&row[..w * 4]);
                    }
                    Picture { w, h, px }
                })?
                .ok_or("no picture of this window")?;
            (pic, r.left, r.top)
        } else {
            let r = ints(v.get("rect").unwrap_or(&Value::Null));
            if r.len() != 4 {
                return Err("no rect".into());
            }
            (grab(r[0] as i32, r[1] as i32, r[2] as i32, r[3] as i32)?, r[0] as i32, r[1] as i32)
        };
        if pic.is_black() {
            return Ok(json!({"black": true}));
        }
        for b in v.get("hide").and_then(Value::as_array).into_iter().flatten() {
            let b = ints(b);
            if b.len() == 4 {
                pic.fill(b[0] as i32 - left, b[1] as i32 - top, b[2] as i32 - left, b[3] as i32 - top, [0; 3]);
            }
        }
        let (full_w, full_h) = (pic.w, pic.h);
        let width = v.get("width").and_then(Value::as_u64).unwrap_or(1280) as usize;
        let scale = if pic.w > width { width as f64 / pic.w as f64 } else { 1.0 };
        if scale < 1.0 {
            pic = shrink(&pic, width);
        }
        for b in v.get("boxes").and_then(Value::as_array).into_iter().flatten() {
            let b = ints(b);
            if b.len() == 5 {
                let f = |x: i64, o: i32| (x as i32 - o) as f64 * scale;
                self.digits.mark(&mut pic, b[0].max(0) as u64, f(b[1], left), f(b[2], top), f(b[3], left), f(b[4], top));
            }
        }
        Ok(json!({"jpeg": base64(&pic.jpeg()?), "scale": scale,
                  "rect": [left, top, left + full_w as i32, top + full_h as i32]}))
    }
}
