//! The native eyes of a takeover: pictures of a window, and knowing at once when something on it changed.
//!
//! Windows pushes a frame whenever the window is drawn again (Windows.Graphics.Capture), so waiting for the result of
//! an action costs nothing until there is one, and it also works when another window covers it. A frame is only read
//! back from the graphics card when somebody asks. Nothing is stored on disk and nothing is sent anywhere from here:
//! the helper that started this process gets the answers over its pipe.
//!
//! The brightness grid that decides "changed or not" is the same as screen_eye.py's: 256 x 160 points, 8 steps.

use std::collections::VecDeque;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Condvar, Mutex};
use std::time::{Duration, Instant};
use serde_json::{json, Value};
use windows::core::{Interface, PCWSTR};
use windows::Foundation::TypedEventHandler;
use windows::Graphics::Capture::{
    Direct3D11CaptureFrame, Direct3D11CaptureFramePool, GraphicsCaptureItem, GraphicsCaptureSession,
};
use windows::Graphics::DirectX::Direct3D11::IDirect3DDevice;
use windows::Graphics::DirectX::DirectXPixelFormat;
use windows::Graphics::SizeInt32;
use windows::Win32::Foundation::{COLORREF, HMODULE, HWND, RECT};
use windows::Win32::Graphics::Direct3D::D3D_DRIVER_TYPE_HARDWARE;
use windows::Win32::Graphics::Direct3D11::{
    D3D11CreateDevice, ID3D11Device, ID3D11DeviceContext, ID3D11Texture2D, D3D11_CPU_ACCESS_READ,
    D3D11_CREATE_DEVICE_BGRA_SUPPORT, D3D11_MAPPED_SUBRESOURCE, D3D11_MAP_READ, D3D11_SDK_VERSION,
    D3D11_TEXTURE2D_DESC, D3D11_USAGE_STAGING,
};
use windows::Win32::Graphics::Dwm::{DwmGetWindowAttribute, DWMWA_EXTENDED_FRAME_BOUNDS};
use windows::Win32::Graphics::Dxgi::IDXGIDevice;
use windows::Win32::Graphics::Gdi::{
    BitBlt, CreateCompatibleDC, CreateDIBSection, CreateFontW, DeleteDC, DeleteObject, GetDC,
    GetTextExtentPoint32W, ReleaseDC, SelectObject, SetBkMode, SetTextColor, TextOutW,
    ANTIALIASED_QUALITY, BITMAPINFO, BITMAPINFOHEADER, CLIP_DEFAULT_PRECIS, DEFAULT_CHARSET,
    DIB_RGB_COLORS, HBITMAP, HDC, HGDIOBJ, OUT_DEFAULT_PRECIS, SRCCOPY, TRANSPARENT,
};
use windows::Win32::System::WinRT::Direct3D11::{
    CreateDirect3D11DeviceFromDXGIDevice, IDirect3DDxgiInterfaceAccess,
};
use windows::Win32::System::WinRT::Graphics::Capture::IGraphicsCaptureItemInterop;
use windows::Win32::UI::WindowsAndMessaging::{IsIconic, IsWindow};
use crate::win::rect_of;

mod answers;
mod digits;
mod picture;
mod stream;

pub use picture::*;
use digits::*;
use stream::*;

pub const GW: usize = 256;
pub const GH: usize = 160;
const LEVEL: i16 = 8;
/// Fewer changed points than this is a blinking text cursor, not a change.
const CARET: usize = 3;
/// Marks (grids a decision was made on) kept at most: about 1.3 MB.
const MARKS: usize = 32;

// --- Pure parts (tested without a screen) ----------------------------------------------------------------------

// --- Windows parts --------------------------------------------------------------------------------------------

struct Mark {
    id: u64,
    hwnd: isize,
    grid: Grid,
}

pub struct Eyes {
    device: ID3D11Device,
    context: ID3D11DeviceContext,
    winrt: IDirect3DDevice,
    staging: Option<(ID3D11Texture2D, u32, u32)>,
    watch: Option<Watch>,
    marks: VecDeque<Mark>,
    next: u64,
    digits: Digits,
    /// Goes up when waiting should stop (he pressed Stop).
    pub cancel: Arc<AtomicU64>,
}

impl Eyes {
    pub fn new() -> Result<Eyes, String> {
        let (mut device, mut context) = (None, None);
        unsafe {
            D3D11CreateDevice(
                None,
                D3D_DRIVER_TYPE_HARDWARE,
                HMODULE::default(),
                D3D11_CREATE_DEVICE_BGRA_SUPPORT,
                None,
                D3D11_SDK_VERSION,
                Some(&mut device),
                None,
                Some(&mut context),
            )
        }
        .map_err(|e| format!("no graphics device: {}", e.message()))?;
        let (device, context) = (device.ok_or("no device")?, context.ok_or("no context")?);
        let dxgi: IDXGIDevice = device.cast().map_err(|e| e.message())?;
        let winrt = unsafe { CreateDirect3D11DeviceFromDXGIDevice(&dxgi) }
            .and_then(|d| d.cast::<IDirect3DDevice>())
            .map_err(|e| e.message())?;
        Ok(Eyes {
            device,
            context,
            winrt,
            staging: None,
            watch: None,
            marks: VecDeque::new(),
            next: 1,
            digits: Digits::new()?,
            cancel: Arc::new(AtomicU64::new(0)),
        })
    }

    fn bounds(hwnd: HWND) -> RECT {
        let mut r = RECT::default();
        let got = unsafe {
            DwmGetWindowAttribute(
                hwnd,
                DWMWA_EXTENDED_FRAME_BOUNDS,
                &mut r as *mut _ as *mut _,
                size_of::<RECT>() as u32,
            )
        };
        if got.is_ok() { r } else { rect_of(hwnd) }
    }

    /// One request of the helper; the answer carries the same id.
    pub fn handle(&mut self, v: &Value) -> Value {
        let hwnd = HWND(v.get("hwnd").and_then(Value::as_i64).unwrap_or(0) as *mut _);
        let num = |k: &str| v.get(k).and_then(Value::as_u64).unwrap_or(0);
        let done = match v.get("op").and_then(Value::as_str).unwrap_or("") {
            "mark" => self.mark(hwnd).map(|m| json!({"mark": m})),
            "diff" => self.diff(num("a"), num("b"), v.get("skip").unwrap_or(&Value::Null)),
            "settle" => self.settle(v),
            "shot" => self.shot(v),
            "rest" => {
                self.watch = None; // no task is running: nothing is captured
                Ok(json!({}))
            }
            other => Err(format!("unknown request {other}")),
        };
        let mut out = done.unwrap_or_else(|e| json!({"error": e}));
        out["id"] = v.get("id").cloned().unwrap_or(Value::Null);
        out
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn flat(w: usize, h: usize, v: u8) -> Picture {
        Picture { w, h, px: vec![v; w * h * 4] }
    }

    #[test]
    fn a_caret_is_no_change_and_a_button_is() {
        let mut p = flat(1280, 800, 200);
        let before = grid_of(&p.px, p.w * 4, p.w, p.h);
        p.fill(600, 400, 602, 410, [0; 3]);
        let caret = grid_of(&p.px, p.w * 4, p.w, p.h);
        assert_eq!(differs(&before, &caret, None).0, None);
        p.fill(640, 400, 800, 440, [0; 3]);
        let button = grid_of(&p.px, p.w * 4, p.w, p.h);
        let part = differs(&before, &button, None).0.unwrap();
        assert!(part[0] > 0.45 && part[2] < 0.64 && part[1] > 0.48 && part[3] < 0.57, "{part:?}");
        let own = Some([0.46, 0.49, 0.64, 0.56]);
        assert_eq!(differs(&before, &button, own).0, None, "its own outline doesn't count");
    }

    #[test]
    fn shrinking_keeps_colours_and_detail() {
        let mut p = flat(1938, 1098, 255);
        p.fill(0, 0, 969, 1098, [10, 20, 30]);
        let s = shrink(&p, 1280);
        assert_eq!((s.w, s.h), (1280, 725));
        assert_eq!(&s.px[..3], &[10, 20, 30]);
        assert_eq!(&s.px[(1279) * 4..(1279) * 4 + 3], &[255, 255, 255]);
        let end = (s.h - 1) * s.w * 4;
        assert_eq!(&s.px[end..end + 3], &[10, 20, 30], "the last row too");
    }

    #[test]
    fn black_is_noticed_and_filling_outside_is_harmless() {
        let mut p = flat(40, 30, 0);
        assert!(p.is_black());
        p.fill(-20, -20, 10, 10, [9; 3]);
        p.fill(35, 25, 400, 400, [9; 3]);
        p.fill(100, 100, 50, 50, [9; 3]);
        assert!(!p.is_black());
    }

    #[test]
    fn base64_matches_the_standard() {
        assert_eq!(base64(b""), "");
        assert_eq!(base64(b"f"), "Zg==");
        assert_eq!(base64(b"fo"), "Zm8=");
        assert_eq!(base64(b"foobar"), "Zm9vYmFy");
    }

    #[test]
    fn numbers_are_drawn_and_the_jpeg_is_one() {
        let mut p = flat(300, 200, 255);
        Digits::new().unwrap().mark(&mut p, 128, 50.0, 60.0, 120.0, 90.0);
        assert_eq!(&p.px[(60 * 300 + 80) * 4..(60 * 300 + 80) * 4 + 3], &[153, 72, 236]);
        let tag = &p.px[(50 * 300 + 50) * 4..(50 * 300 + 76) * 4];
        assert!(tag.chunks_exact(4).any(|c| c[1] > 200), "white digits on the tag");
        let j = p.jpeg().unwrap();
        assert!(j.starts_with(&[0xFF, 0xD8]) && j.ends_with(&[0xFF, 0xD9]));
    }
}
