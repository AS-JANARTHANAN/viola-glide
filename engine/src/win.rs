//! Win32 helpers: which windows exist, which one is in front, bringing one forward, starting things.

use std::time::Duration;

use windows::core::{BOOL, HSTRING, PCWSTR};
use windows::Win32::Foundation::{CloseHandle, HWND, LPARAM, RECT, WPARAM};
use windows::Win32::Graphics::Dwm::{DwmGetWindowAttribute, DWMWA_CLOAKED};
use windows::Win32::System::Threading::{
    AttachThreadInput, GetCurrentThreadId, OpenProcess, QueryFullProcessImageNameW,
    PROCESS_NAME_WIN32, PROCESS_QUERY_LIMITED_INFORMATION,
};
use windows::Win32::UI::HiDpi::{
    SetProcessDpiAwarenessContext, DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2,
};
use windows::Win32::UI::Input::KeyboardAndMouse::{
    keybd_event, SendInput, INPUT, INPUT_0, INPUT_MOUSE, KEYBD_EVENT_FLAGS, KEYEVENTF_KEYUP,
    MOUSEEVENTF_WHEEL, MOUSEINPUT,
};
use windows::Win32::UI::Shell::ShellExecuteW;
use windows::Win32::UI::WindowsAndMessaging::{
    BringWindowToTop, EnumChildWindows, EnumWindows, GetClassNameW, GetCursorPos,
    GetForegroundWindow, GetWindowLongW, GetWindowRect, GetWindowTextLengthW, GetWindowTextW,
    GetWindowThreadProcessId, IsIconic, IsWindow, IsWindowVisible, SendMessageTimeoutW,
    SetCursorPos, SetForegroundWindow, ShowWindow, GWL_EXSTYLE, OBJID_CLIENT, SMTO_ABORTIFHUNG,
    SW_MAXIMIZE, SW_MINIMIZE, SW_RESTORE, SW_SHOW, SW_SHOWNORMAL, WHEEL_DELTA, WM_GETOBJECT,
    WS_EX_TOOLWINDOW,
};

use crate::gates;

/// Taskbar, desktop, Start and other shell surfaces: never a place to work.
const SHELL_CLASSES: &[&str] = &[
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "Progman",
    "WorkerW",
    "Windows.UI.Core.CoreWindow",
    "NotifyIconOverflowWindow",
    "TopLevelWindowForOverflowXamlIsland",
    "XamlExplorerHostIslandWindow",
];

/// Use real pixels, not scaled ones, so clicks land where elements are.
pub fn init_dpi() {
    unsafe {
        let _ = SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    }
}

pub fn foreground() -> HWND {
    unsafe { GetForegroundWindow() }
}

pub fn is_window(h: HWND) -> bool {
    !h.is_invalid() && unsafe { IsWindow(Some(h)) }.as_bool()
}

pub fn is_minimized(h: HWND) -> bool {
    unsafe { IsIconic(h) }.as_bool()
}

/// Lower-case exe name of the process owning the window ("" if unknown).
pub fn exe_of(h: HWND) -> String {
    let mut pid = 0u32;
    unsafe { GetWindowThreadProcessId(h, Some(&mut pid)) };
    if pid == 0 {
        return String::new();
    }
    unsafe {
        let Ok(proc) = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid) else {
            return String::new();
        };
        let mut buf = [0u16; 520];
        let mut size = buf.len() as u32;
        let ok = QueryFullProcessImageNameW(
            proc,
            PROCESS_NAME_WIN32,
            windows::core::PWSTR(buf.as_mut_ptr()),
            &mut size,
        );
        let _ = CloseHandle(proc);
        if ok.is_err() {
            return String::new();
        }
        let full = String::from_utf16_lossy(&buf[..size as usize]);
        full.rsplit(['\\', '/'])
            .next()
            .unwrap_or("")
            .to_ascii_lowercase()
    }
}

pub fn title_of(h: HWND) -> String {
    unsafe {
        let n = GetWindowTextLengthW(h);
        if n <= 0 {
            return String::new();
        }
        let mut buf = vec![0u16; n as usize + 1];
        let got = GetWindowTextW(h, &mut buf);
        String::from_utf16_lossy(&buf[..got as usize])
    }
}

pub fn class_of(h: HWND) -> String {
    let mut buf = [0u16; 256];
    let n = unsafe { GetClassNameW(h, &mut buf) };
    String::from_utf16_lossy(&buf[..n.max(0) as usize])
}

pub fn is_shell(h: HWND) -> bool {
    SHELL_CLASSES.contains(&class_of(h).as_str())
}

/// Not a tool/overlay window and not cloaked (suspended Store apps look visible but aren't).
fn really_shown(h: HWND) -> bool {
    unsafe {
        if (GetWindowLongW(h, GWL_EXSTYLE) as u32) & WS_EX_TOOLWINDOW.0 != 0 {
            return false;
        }
        let mut cloaked = 0u32;
        let _ = DwmGetWindowAttribute(
            h,
            DWMWA_CLOAKED,
            &mut cloaked as *mut u32 as *mut _,
            std::mem::size_of::<u32>() as u32,
        );
        cloaked == 0
    }
}

unsafe extern "system" fn collect(h: HWND, lparam: LPARAM) -> BOOL {
    let list = &mut *(lparam.0 as *mut Vec<HWND>);
    list.push(h);
    BOOL(1)
}

/// Every top-level window, top to bottom.
fn all_windows() -> Vec<HWND> {
    let mut list: Vec<HWND> = Vec::new();
    unsafe {
        let _ = EnumWindows(Some(collect), LPARAM(&mut list as *mut Vec<HWND> as isize));
    }
    list
}

/// Visible app windows with a title, top first, without shell surfaces, overlays and this agent's own console.
pub fn real_windows() -> Vec<HWND> {
    all_windows()
        .into_iter()
        .filter(|&h| unsafe { IsWindowVisible(h) }.as_bool())
        .filter(|&h| !is_minimized(h) && !is_shell(h))
        .filter(|&h| !title_of(h).trim().is_empty())
        .filter(|&h| {
            let exe = exe_of(h);
            !exe.is_empty() && exe != "nvidia overlay.exe" && exe != "textinputhost.exe"
        })
        .filter(|&h| really_shown(h))
        .collect()
}

/// Visible windows (minimized ones too) whose exe or title contains `name`, top first.
pub fn windows_of(name: &str) -> Vec<HWND> {
    let name = name.to_ascii_lowercase().replace(".exe", "");
    let name = match name.trim() {
        "file explorer" | "files" => "explorer".to_string(),
        "edge" => "msedge".to_string(),
        "calculator" => "calculator".to_string(),
        "paint" => "mspaint".to_string(),
        other => other.to_string(),
    };
    if name.is_empty() {
        return Vec::new();
    }
    all_windows()
        .into_iter()
        .filter(|&h| unsafe { IsWindowVisible(h) }.as_bool() && !is_shell(h))
        .filter(|&h| is_minimized(h) || really_shown(h))
        .filter(|&h| {
            let title = title_of(h);
            !title.is_empty()
                && title != "PopupHost"
                && (exe_of(h).contains(&name) || title.to_ascii_lowercase().contains(&name))
        })
        .collect()
}

/// Friendly app name for a window.
pub fn app_name(h: HWND) -> String {
    let exe = exe_of(h);
    let friendly = match exe.as_str() {
        "chrome.exe" => "Google Chrome",
        "msedge.exe" => "Microsoft Edge",
        "firefox.exe" => "Firefox",
        "claude.exe" => "Claude app",
        "explorer.exe" => "File Explorer",
        "notepad.exe" => "Notepad",
        "winword.exe" => "Word",
        "excel.exe" => "Excel",
        "powerpnt.exe" => "PowerPoint",
        "code.exe" => "VS Code",
        "spotify.exe" => "Spotify",
        "vlc.exe" => "VLC",
        "whatsapp.exe" => "WhatsApp",
        "applicationframehost.exe" => {
            let t = title_of(h);
            return if t.is_empty() {
                "App".into()
            } else {
                t.chars().take(30).collect()
            };
        }
        _ => "",
    };
    if friendly.is_empty() {
        exe.trim_end_matches(".exe").to_string()
    } else {
        friendly.to_string()
    }
}

/// "Other open windows" for the model: which apps are open, private titles hidden.
pub fn others_line(skip: HWND) -> String {
    let parts: Vec<String> = real_windows()
        .into_iter()
        .filter(|&h| h != skip)
        .take(10)
        .map(|h| {
            let name = app_name(h);
            match gates::verdict(&exe_of(h), &title_of(h)) {
                gates::Verdict::Blocked(_) => format!("{name} (frame only)"),
                gates::Verdict::Sensitive => "(private window)".into(),
                gates::Verdict::Allowed => {
                    format!(
                        "{name}: {}",
                        title_of(h).chars().take(50).collect::<String>()
                    )
                }
            }
        })
        .collect();
    format!(
        "Other open windows (top first; switch with window front, move away with minimize): {}",
        if parts.is_empty() {
            "none".to_string()
        } else {
            parts.join(" | ")
        }
    )
}

/// Really bring a window to the front. Windows refuses SetForegroundWindow from a background process unless
/// input is attached to the thread in front and an Alt tap unlocks it.
/// An unassigned virtual key: pressing it does nothing anywhere.
const MASK_KEY: u8 = 0xE8;

pub fn force_front(h: HWND) -> bool {
    if !is_window(h) {
        return false;
    }
    unsafe {
        if is_minimized(h) {
            let _ = ShowWindow(h, SW_RESTORE);
        }
        let fg = GetForegroundWindow();
        let me = GetCurrentThreadId();
        let other = if fg.is_invalid() {
            0
        } else {
            GetWindowThreadProcessId(fg, None)
        };
        let attached = other != 0 && other != me && AttachThreadInput(me, other, true).as_bool();
        let _ = ShowWindow(h, SW_SHOW);
        let _ = BringWindowToTop(h);
        let _ = SetForegroundWindow(h);
        if GetForegroundWindow() != h {
            // Windows only lets the process that sent the last input take the front. A key that does
            // nothing (0xE8, unassigned) counts as input; Alt would, too, but apps show their menu letters.
            keybd_event(MASK_KEY, 0, KEYBD_EVENT_FLAGS(0), 0);
            keybd_event(MASK_KEY, 0, KEYEVENTF_KEYUP, 0);
            let _ = SetForegroundWindow(h);
        }
        if attached {
            let _ = AttachThreadInput(me, other, false);
        }
    }
    for _ in 0..20 {
        if foreground() == h {
            break;
        }
        std::thread::sleep(Duration::from_millis(10));
    }
    foreground() == h
}

pub fn minimize(h: HWND) {
    unsafe {
        let _ = ShowWindow(h, SW_MINIMIZE);
    }
}

pub fn maximize(h: HWND) {
    unsafe {
        let _ = ShowWindow(h, SW_MAXIMIZE);
    }
}

pub fn rect_of(h: HWND) -> RECT {
    let mut r = RECT::default();
    unsafe {
        let _ = GetWindowRect(h, &mut r);
    }
    r
}

/// Gentle scrolling over the window's centre: one wheel notch at a time with a pause.
pub fn scroll(h: HWND, down: bool, notches: u32) {
    let r = rect_of(h);
    unsafe {
        let _ = SetCursorPos((r.left + r.right) / 2, (r.top + r.bottom) / 2);
    }
    let delta = if down {
        -(WHEEL_DELTA as i32)
    } else {
        WHEEL_DELTA as i32
    };
    for _ in 0..notches {
        let input = INPUT {
            r#type: INPUT_MOUSE,
            Anonymous: INPUT_0 {
                mi: MOUSEINPUT {
                    dx: 0,
                    dy: 0,
                    mouseData: delta as u32,
                    dwFlags: MOUSEEVENTF_WHEEL,
                    time: 0,
                    dwExtraInfo: 0,
                },
            },
        };
        unsafe {
            SendInput(&[input], std::mem::size_of::<INPUT>() as i32);
        }
        std::thread::sleep(Duration::from_millis(90));
    }
}

/// The top-level window at a screen point (what a real click there would hit).
pub fn top_window_at(x: i32, y: i32) -> HWND {
    use windows::Win32::UI::WindowsAndMessaging::{GetAncestor, WindowFromPoint, GA_ROOT};
    unsafe {
        let h = WindowFromPoint(windows::Win32::Foundation::POINT { x, y });
        GetAncestor(h, GA_ROOT)
    }
}

/// Whether a real click at a screen point lands in this window (same process), not something covering it.
pub fn click_lands_in(h: HWND, x: i32, y: i32) -> bool {
    let at = top_window_at(x, y);
    if at.is_invalid() {
        return false;
    }
    let pid = |w: HWND| {
        let mut p = 0u32;
        unsafe {
            GetWindowThreadProcessId(w, Some(&mut p));
        }
        p
    };
    at == h || pid(at) == pid(h)
}

/// Where the user's real mouse pointer is.
pub fn cursor_pos() -> (i32, i32) {
    let mut p = windows::Win32::Foundation::POINT::default();
    unsafe {
        let _ = GetCursorPos(&mut p);
    }
    (p.x, p.y)
}

/// Put the user's real mouse pointer back where it was.
pub fn set_cursor_pos((x, y): (i32, i32)) {
    unsafe {
        let _ = SetCursorPos(x, y);
    }
}

/// The middle of a window, in screen pixels.
pub fn center_of(h: HWND) -> (i32, i32) {
    let r = rect_of(h);
    ((r.left + r.right) / 2, (r.top + r.bottom) / 2)
}

/// Open a link, folder, document or registered app through the shell (what double-clicking does).
pub fn shell_open(target: &str) -> Result<(), String> {
    let target_w = HSTRING::from(target);
    let verb = HSTRING::from("open");
    let code = unsafe {
        ShellExecuteW(
            None,
            &verb,
            &target_w,
            PCWSTR::null(),
            PCWSTR::null(),
            SW_SHOWNORMAL,
        )
    };
    if code.0 as isize > 32 {
        Ok(())
    } else {
        Err(format!(
            "Windows couldn't open it (code {})",
            code.0 as isize
        ))
    }
}

unsafe extern "system" fn collect_child(h: HWND, lparam: LPARAM) -> BOOL {
    let list = &mut *(lparam.0 as *mut Vec<HWND>);
    list.push(h);
    BOOL(1)
}

/// Chromium (Chrome, Edge, Brave, and Electron apps like Slack or VS Code) builds its web-content
/// accessibility tree only after an accessibility client asks its page window for it. Ask, the way a screen
/// reader does. Returns true when the window has a Chromium page widget.
pub fn wake_accessibility(h: HWND) -> bool {
    let mut kids: Vec<HWND> = Vec::new();
    unsafe {
        let _ = EnumChildWindows(
            Some(h),
            Some(collect_child),
            LPARAM(&mut kids as *mut Vec<HWND> as isize),
        );
    }
    let mut chromium = false;
    for k in kids {
        if class_of(k) == "Chrome_RenderWidgetHostHWND" {
            chromium = true;
            let mut result = 0usize;
            unsafe {
                let _ = SendMessageTimeoutW(
                    k,
                    WM_GETOBJECT,
                    WPARAM(0),
                    LPARAM(OBJID_CLIENT.0 as isize),
                    SMTO_ABORTIFHUNG,
                    500,
                    Some(&mut result),
                );
            }
        }
    }
    chromium
}

/// Wait up to `ms` for a window of a browser to come to the front, then return it.
pub fn wait_for_browser(ms: u64) -> Option<HWND> {
    let start = std::time::Instant::now();
    while start.elapsed() < Duration::from_millis(ms) {
        let h = foreground();
        if gates::is_browser(&exe_of(h)) {
            return Some(h);
        }
        std::thread::sleep(Duration::from_millis(250));
    }
    real_windows()
        .into_iter()
        .find(|&h| gates::is_browser(&exe_of(h)))
}
