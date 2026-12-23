//! Where windows may be: the screen a point is on, and a card that stays inside it.
use super::*;

pub(super) unsafe fn popup(ex: WINDOW_EX_STYLE, x: i32, y: i32, w: i32, h: i32) -> HWND {
    let inst = GetModuleHandleW(None).ok().map(|m| m.into());
    CreateWindowExW(
        ex | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST,
        w!("VIOLA_OVERLAY"),
        w!(""),
        WS_POPUP,
        x,
        y,
        w,
        h,
        None,
        None,
        inst,
        None,
    )
    .unwrap_or_default()
}

pub(super) unsafe fn rect_of(h: HWND) -> RECT {
    let mut r = RECT::default();
    let _ = GetWindowRect(h, &mut r);
    r
}

pub(super) unsafe fn monitor_work_at(x: i32, y: i32) -> RECT {
    let mon = MonitorFromPoint(POINT { x, y }, MONITOR_DEFAULTTONEAREST);
    let mut info = MONITORINFO {
        cbSize: std::mem::size_of::<MONITORINFO>() as u32,
        ..Default::default()
    };
    if GetMonitorInfoW(mon, &mut info).as_bool() {
        info.rcWork
    } else {
        RECT {
            left: 0,
            top: 0,
            right: GetSystemMetrics(SM_CXSCREEN),
            bottom: GetSystemMetrics(SM_CYSCREEN),
        }
    }
}

/// Places the task drawer inside `mon`, flipping above the bar when near the bottom edge.
pub fn clamp_drawer_rect(
    bar_x: i32,
    bar_y: i32,
    bar_w: i32,
    bar_h: i32,
    det_h: i32,
    gap: i32,
    mon: RECT,
) -> (i32, i32) {
    let dx = bar_x.clamp(mon.left, (mon.right - bar_w).max(mon.left));
    let below = bar_y + bar_h + gap;
    let dy = if below + det_h > mon.bottom {
        (bar_y - det_h - gap).max(mon.top)
    } else {
        below
    };
    (dx, dy)
}
