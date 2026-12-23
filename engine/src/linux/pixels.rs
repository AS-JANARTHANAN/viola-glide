//! A picture of one window: the display server's pixels as plain RGB, with everything that covers the window
//! painted black, so nothing of another app is ever in it.

use super::windows::Rect;

/// How the display server packs a pixel.
#[derive(Debug, Clone, Copy)]
pub struct Format {
    pub bits_per_pixel: u8,
    pub red: u32,
    pub green: u32,
    pub blue: u32,
    pub little_endian: bool,
}

/// A colour's bits out of a pixel, as 0..=255.
fn channel(pixel: u32, mask: u32) -> u8 {
    if mask == 0 {
        return 0;
    }
    let max = mask >> mask.trailing_zeros();
    let v = (pixel & mask) >> mask.trailing_zeros();
    ((v as u64 * 255 + max as u64 / 2) / max as u64) as u8
}

/// Rows of `stride` bytes to RGB.
pub fn rgb(data: &[u8], width: usize, height: usize, stride: usize, f: Format) -> Result<Vec<u8>, String> {
    let bytes = match f.bits_per_pixel {
        16 => 2,
        24 => 3,
        32 => 4,
        n => return Err(format!("this screen uses {n} bits a pixel, which isn't supported")),
    };
    if width == 0 || height == 0 || stride < width * bytes || data.len() < stride * (height - 1) + width * bytes {
        return Err("the picture is incomplete".into());
    }
    let mut out = Vec::with_capacity(width * height * 3);
    for row in data.chunks(stride).take(height) {
        for px in row[..width * bytes].chunks(bytes) {
            let mut v = 0u32;
            for i in 0..bytes {
                let b = if f.little_endian { px[bytes - 1 - i] } else { px[i] };
                v = v << 8 | b as u32;
            }
            out.extend([channel(v, f.red), channel(v, f.green), channel(v, f.blue)]);
        }
    }
    Ok(out)
}

/// Bytes in one row, which the server fills up to `pad` bits.
pub fn stride(width: usize, bits_per_pixel: u8, pad: u8) -> usize {
    let pad = pad.max(8) as usize;
    (width * bits_per_pixel as usize).div_ceil(pad) * pad / 8
}

/// The part of `r` that is on a screen of this size.
pub fn on_screen(r: Rect, width: i32, height: i32) -> Option<Rect> {
    let (l, t) = (r[0].max(0), r[1].max(0));
    let (right, bottom) = (r[0].saturating_add(r[2]).min(width), r[1].saturating_add(r[3]).min(height));
    (right > l && bottom > t).then_some([l, t, right - l, bottom - t])
}

/// Paints each `cover` black in a picture that shows `area` of the screen.
pub fn blacken(rgb: &mut [u8], area: Rect, covers: &[Rect]) {
    for c in covers {
        let l = (c[0] - area[0]).clamp(0, area[2]) as usize;
        let r = (c[0].saturating_add(c[2]) - area[0]).clamp(0, area[2]) as usize;
        let t = (c[1] - area[1]).clamp(0, area[3]) as usize;
        let b = (c[1].saturating_add(c[3]) - area[1]).clamp(0, area[3]) as usize;
        if r <= l {
            continue;
        }
        for y in t..b {
            let row = y * area[2] as usize;
            rgb[(row + l) * 3..(row + r) * 3].fill(0);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const X: Format =
        Format { bits_per_pixel: 32, red: 0xff0000, green: 0xff00, blue: 0xff, little_endian: true };

    #[test]
    fn colours_come_out_right() {
        assert_eq!(rgb(&[3, 2, 1, 0, 6, 5, 4, 0], 2, 1, 8, X).unwrap(), [1, 2, 3, 4, 5, 6]);
        let big = Format { little_endian: false, ..X };
        assert_eq!(rgb(&[0, 1, 2, 3], 1, 1, 4, big).unwrap(), [1, 2, 3]);
        let small = Format { bits_per_pixel: 16, red: 0xf800, green: 0x7e0, blue: 0x1f, little_endian: true };
        assert_eq!(rgb(&[0xff, 0xff, 0, 0xf8], 2, 1, 4, small).unwrap(), [255, 255, 255, 255, 0, 0]);
        assert_eq!(rgb(&[3, 2, 1, 0, 9, 9, 9, 9, 6, 5, 4, 0], 1, 2, 8, X).unwrap(), [1, 2, 3, 4, 5, 6]);
    }

    #[test]
    fn broken_pictures_are_refused() {
        assert!(rgb(&[0; 7], 2, 1, 8, X).is_err());
        assert!(rgb(&[0; 8], 2, 1, 4, X).is_err());
        assert!(rgb(&[], 0, 0, 0, X).is_err());
        assert!(rgb(&[0; 8], 1, 1, 1, Format { bits_per_pixel: 8, ..X }).is_err());
        assert_eq!(stride(3, 24, 32), 12);
        assert_eq!(stride(4, 32, 32), 16);
    }

    #[test]
    fn covers_are_black_and_the_rest_stays() {
        let mut p = vec![9u8; 4 * 3 * 3];
        blacken(&mut p, [10, 10, 4, 3], &[[12, 11, 50, 1], [0, 0, 5, 5], [-50, 12, 61, 1]]);
        let black: Vec<usize> = p.chunks(3).enumerate().filter(|(_, c)| **c == [0, 0, 0]).map(|(i, _)| i).collect();
        assert_eq!(black, [6, 7, 8]);
    }

    #[test]
    fn only_what_is_on_the_screen() {
        assert_eq!(on_screen([-10, 5, 30, 10], 100, 100), Some([0, 5, 20, 10]));
        assert_eq!(on_screen([90, 90, 30, 30], 100, 100), Some([90, 90, 10, 10]));
        assert_eq!(on_screen([200, 0, 10, 10], 100, 100), None);
    }
}
