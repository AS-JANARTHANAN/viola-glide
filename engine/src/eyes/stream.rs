//! The live stream of one window: the newest frame is always there, nothing waits for a screenshot.
use super::*;

pub(super) struct Latest {
    pub(super) frame: Option<Direct3D11CaptureFrame>,
    /// Counts the frames Windows delivered: "is there a new one" without looking at pixels.
    pub(super) count: u64,
    pub(super) closed: bool,
}

/// One window being watched.
pub(super) struct Watch {
    pub(super) hwnd: HWND,
    pub(super) pool: Direct3D11CaptureFramePool,
    pub(super) session: GraphicsCaptureSession,
    pub(super) size: SizeInt32,
    pub(super) latest: Arc<(Mutex<Latest>, Condvar)>,
    pub(super) seen: u64,
    pub(super) grid: Grid,
}

impl Drop for Watch {
    fn drop(&mut self) {
        let _ = self.session.Close();
        let _ = self.pool.Close();
    }
}

impl Eyes {
    /// Watch this window (nothing to do when it already is the one).
    pub(super) fn follow(&mut self, hwnd: HWND) -> Result<(), String> {
        if let Some(w) = &self.watch {
            let closed = w.latest.0.lock().map(|l| l.closed).unwrap_or(true);
            if w.hwnd == hwnd && !closed {
                return Ok(());
            }
        }
        self.watch = None;
        if unsafe { !IsWindow(Some(hwnd)).as_bool() || IsIconic(hwnd).as_bool() } {
            return Err("the window is closed or minimized".into());
        }
        let say = |e: windows::core::Error| format!("can't watch this window: {}", e.message());
        let interop = windows::core::factory::<GraphicsCaptureItem, IGraphicsCaptureItemInterop>().map_err(say)?;
        let item: GraphicsCaptureItem = unsafe { interop.CreateForWindow(hwnd) }.map_err(say)?;
        let size = item.Size().map_err(say)?;
        let pool = Direct3D11CaptureFramePool::CreateFreeThreaded(
            &self.winrt,
            DirectXPixelFormat::B8G8R8A8UIntNormalized,
            3,
            size,
        )
        .map_err(say)?;
        let latest = Arc::new((Mutex::new(Latest { frame: None, count: 0, closed: false }), Condvar::new()));
        let to = latest.clone();
        pool.FrameArrived(&TypedEventHandler::new(
            move |pool: windows::core::Ref<'_, Direct3D11CaptureFramePool>, _| {
                if let Some(frame) = pool.as_ref().and_then(|p| p.TryGetNextFrame().ok()) {
                    if let Ok(mut l) = to.0.lock() {
                        if let Some(old) = l.frame.replace(frame) {
                            let _ = old.Close(); // its buffer is free for the next one
                        }
                        l.count += 1;
                    }
                    to.1.notify_all();
                }
                Ok(())
            },
        ))
        .map_err(say)?;
        let gone = latest.clone();
        let _ = item.Closed(&TypedEventHandler::new(move |_, _| {
            if let Ok(mut l) = gone.0.lock() {
                l.closed = true;
            }
            gone.1.notify_all();
            Ok(())
        }));
        let session = pool.CreateCaptureSession(&item).map_err(say)?;
        let _ = session.SetIsCursorCaptureEnabled(false); // a moving mouse is not a change
        let _ = session.SetIsBorderRequired(false);
        session.StartCapture().map_err(say)?;
        self.watch = Some(Watch { hwnd, pool, session, size, latest, seen: 0, grid: Vec::new() });
        if !self.wait_frame(Duration::from_millis(400)) || !self.refresh()? {
            self.watch = None;
            return Err("Windows sends no picture of this window".into());
        }
        Ok(())
    }

    /// Wait until Windows has delivered a frame that wasn't looked at yet.
    pub(super) fn wait_frame(&self, most: Duration) -> bool {
        let Some(w) = &self.watch else { return false };
        let Ok(l) = w.latest.0.lock() else { return false };
        w.latest
            .1
            .wait_timeout_while(l, most, |l| l.count == w.seen && !l.closed)
            .is_ok_and(|(l, _)| l.count != w.seen)
    }

    /// The newest frame's pixels, given to `f` while they are mapped. None when there is no frame.
    pub(super) fn read<R>(&mut self, f: impl FnOnce(&[u8], usize, usize, usize) -> R) -> Result<Option<R>, String> {
        let Some(w) = &mut self.watch else { return Ok(None) };
        let latest = w.latest.clone();
        let guard = latest.0.lock().map_err(|_| "lost the window")?;
        let Some(frame) = &guard.frame else { return Ok(None) };
        let say = |e: windows::core::Error| e.message();
        let size = frame.ContentSize().map_err(say)?;
        let texture: ID3D11Texture2D = unsafe {
            frame
                .Surface()
                .and_then(|s| s.cast::<IDirect3DDxgiInterfaceAccess>())
                .and_then(|a| a.GetInterface())
        }
        .map_err(say)?;
        let mut desc = D3D11_TEXTURE2D_DESC::default();
        unsafe { texture.GetDesc(&mut desc) };
        if !matches!(&self.staging, Some((_, w, h)) if (*w, *h) == (desc.Width, desc.Height)) {
            let want = D3D11_TEXTURE2D_DESC {
                Usage: D3D11_USAGE_STAGING,
                BindFlags: 0,
                CPUAccessFlags: D3D11_CPU_ACCESS_READ.0 as u32,
                MiscFlags: 0,
                ..desc
            };
            let mut made = None;
            unsafe { self.device.CreateTexture2D(&want, None, Some(&mut made)) }.map_err(say)?;
            self.staging = made.map(|t| (t, desc.Width, desc.Height));
        }
        let copy = &self.staging.as_ref().ok_or("no memory for the picture")?.0;
        unsafe { self.context.CopyResource(copy, &texture) };
        w.seen = guard.count;
        drop(guard); // new frames may come in while this one is read
        let mut map = D3D11_MAPPED_SUBRESOURCE::default();
        unsafe { self.context.Map(copy, 0, D3D11_MAP_READ, 0, Some(&mut map)) }.map_err(say)?;
        let (pw, ph) = (
            (size.Width.max(1) as usize).min(desc.Width as usize),
            (size.Height.max(1) as usize).min(desc.Height as usize),
        );
        let pitch = map.RowPitch as usize;
        let data = unsafe { std::slice::from_raw_parts(map.pData as *const u8, pitch * desc.Height as usize) };
        let out = f(data, pitch, pw, ph);
        unsafe { self.context.Unmap(copy, 0) };
        if (size.Width, size.Height) != (w.size.Width, w.size.Height) && size.Width > 0 && size.Height > 0 {
            w.size = size; // he resized the window: the next frames come in the new size
            let _ = w.pool.Recreate(&self.winrt, DirectXPixelFormat::B8G8R8A8UIntNormalized, 3, size);
        }
        Ok(Some(out))
    }

    /// Bring the grid up to the newest frame. False when there never was one.
    pub(super) fn refresh(&mut self) -> Result<bool, String> {
        let Some(w) = &self.watch else { return Ok(false) };
        let count = w.latest.0.lock().map(|l| l.count).unwrap_or(0);
        if count != w.seen {
            if let Some(g) = self.read(grid_of)? {
                if let Some(w) = &mut self.watch {
                    w.grid = g;
                }
            }
        }
        Ok(self.watch.as_ref().is_some_and(|w| !w.grid.is_empty()))
    }
}
