//! How things move: the cursor's flight, the pop of the mark, the wobble of the details card.
use super::*;

/// Legacy constant kept for compatibility; actual flights scale with distance.
pub const FLIGHT: Duration = Duration::from_millis(115);

/// Computes distance-scaled cursor flight time (very short hops for adjacent fields, 0 under reduced motion).
pub fn flight_duration(dist_px: f64, scale: f64, reduced_motion: bool) -> Duration {
    if reduced_motion {
        return Duration::ZERO;
    }
    let logical_dist = dist_px / scale.max(1.0);
    let ms = (45.0 + logical_dist / 12.0).clamp(45.0, 175.0);
    Duration::from_millis(ms.round() as u64)
}

/// Detects whether Windows client area animations are disabled (reduced motion).
pub fn reduced_motion_enabled() -> bool {
    let mut anim: i32 = 1;
    unsafe {
        let _ = SystemParametersInfoW(
            SPI_GETCLIENTAREAANIMATION,
            0,
            Some(&mut anim as *mut i32 as *mut core::ffi::c_void),
            SYSTEM_PARAMETERS_INFO_UPDATE_FLAGS(0),
        );
    }
    anim == 0
}

pub(super) const WOBBLE_OPEN: f32 = 0.95;

pub(super) const WOBBLE_CLOSE: f32 = 0.2;

/// The jelly motion of the details card and the pill it comes out of.
#[derive(Clone, Copy)]
pub(super) struct Wobble {
    pub(super) start: Instant,
    pub(super) opening: bool,
}

impl Wobble {
    /// From 0 to 1 quickly, without overshoot (the overshoot is `swing`).
    pub(super) fn grow(t: f32) -> f32 {
        let k = 15.0 * t.max(0.0);
        1.0 - (1.0 + k) * (-k).exp()
    }

    /// A dying swing: three or four visible waves.
    pub(super) fn swing(t: f32) -> f32 {
        let t = (t - 0.11).max(0.0);
        (t * 19.0).sin() * (-5.2 * t).exp()
    }

    /// Width of the row at `v` (0 at the pill, 1 at the far edge): far rows follow later, so the sides ripple.
    pub(super) fn width(opening: bool, t: f32, v: f32) -> f32 {
        if opening {
            let t = t - 0.075 * v;
            0.70 + 0.30 * Self::grow(t) - 0.075 * Self::swing(t)
        } else {
            let k = (t / WOBBLE_CLOSE).clamp(0.0, 1.0);
            1.0 - 0.30 * k * k * (0.55 + 0.45 * v)
        }
    }

    /// Height of the column at `u` (-1 left, 1 right): the corners follow the middle, so the far edge bulges.
    pub(super) fn height(opening: bool, t: f32, u: f32, tall: f32) -> f32 {
        if opening {
            let t = t - 0.045 * u * u;
            (tall + (1.0 - tall) * Self::grow(t) + 0.07 * Self::swing(t)).max(0.02)
        } else {
            let k = (t / WOBBLE_CLOSE).clamp(0.0, 1.0);
            (1.0 - (1.0 - tall) * k * k * (1.0 - 0.12 * (1.0 - u * u))).max(0.02)
        }
    }

    pub(super) fn fade(opening: bool, t: f32) -> f32 {
        if opening {
            (t / 0.09).clamp(0.0, 1.0)
        } else {
            (1.0 - (t - WOBBLE_CLOSE * 0.55) / (WOBBLE_CLOSE * 0.45)).clamp(0.0, 1.0)
        }
    }
}

/// Pop of the mark when the bar appears: from 0.6 past 1 and back, settled by about 0.35 s.
pub(super) fn pop(t: f32) -> f32 {
    if t <= 0.0 {
        return 0.6;
    }
    1.0 - 0.4 * (-12.0 * t).exp() * (18.0 * t).cos()
}

/// Ease-out cubic on 0..1.
pub(super) fn out3(k: f32) -> f32 {
    1.0 - (1.0 - k.clamp(0.0, 1.0)).powi(3)
}

/// Fast-out, gentle-settle cubic ease.
pub(super) fn ease(a: f64, b: f64, k: f64) -> f64 {
    let k = 1.0 - (1.0 - k.clamp(0.0, 1.0)).powi(3);
    a + (b - a) * k
}
