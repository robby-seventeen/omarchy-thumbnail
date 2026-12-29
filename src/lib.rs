#![forbid(unsafe_code)]
//! Decode one still image, crop it to fill a box, and encode it as JPEG.

mod decode;
mod webp;

use std::error::Error;
use std::ffi::OsStr;
use std::fs::{self, File};
use std::io::{ErrorKind, Read, Write};
use std::os::unix::ffi::OsStrExt;
use std::path::{Path, PathBuf};

use fast_image_resize::images::{Image, ImageRef};
use fast_image_resize::{FilterType, PixelType, ResizeAlg, ResizeOptions, Resizer};
use image::metadata::Orientation;
use image::{DynamicImage, GrayImage, RgbImage};
use jpeg_encoder::{ChromaSubsamplingMethod, ColorType, Encoder, SamplingFactor};

use decode::{Format, Picture, Pixels};

pub type Result<T> = std::result::Result<T, Box<dyn Error>>;

pub const MAX_INPUT_BYTES: u64 = 256 << 20;
pub const MAX_OUTPUT_SIDE: u16 = 4096;

#[derive(Clone, Copy, Debug)]
pub struct Options {
    pub width: u16,
    pub height: u16,
    pub quality: u8,
}

/// Turn encoded image bytes into encoded JPEG bytes.
pub fn thumbnail(mut input: Vec<u8>, options: Options) -> Result<Vec<u8>> {
    let format = Format::detect(&input)?;
    let picture = decode::decode(format, &mut input, options)?;
    drop(input);
    let small = fill(picture, format == Format::WebP, options)?;
    encode(&small, options.quality)
}

/// Read `input`, then write its thumbnail to `output` with a rename, so
/// `output` is either untouched or complete.
pub fn thumbnail_file(input: &Path, output: &Path, options: Options) -> Result<()> {
    let jpeg = read_input(input)
        .and_then(|data| thumbnail(data, options))
        .map_err(|error| format!("{input:?}: {error}"))?;
    write_atomic(output, &jpeg).map_err(|error| format!("{output:?}: {error}"))?;
    Ok(())
}

fn read_input(path: &Path) -> Result<Vec<u8>> {
    // Checked before opening, because opening a FIFO blocks.
    let metadata = fs::metadata(path)?;
    if !metadata.is_file() {
        return Err("not a regular file".into());
    }
    let too_large = "file is too large";
    if metadata.len() > MAX_INPUT_BYTES {
        return Err(too_large.into());
    }
    let mut data = Vec::with_capacity(metadata.len() as usize);
    let mut file = File::open(path)?.take(Format::SIGNATURE_BYTES);
    file.read_to_end(&mut data)?;
    Format::detect(&data)?;
    file.set_limit(MAX_INPUT_BYTES + 1 - data.len() as u64);
    file.read_to_end(&mut data)?;
    if data.len() as u64 > MAX_INPUT_BYTES {
        return Err(too_large.into());
    }
    Ok(data)
}

/// The output box in the coordinates of a picture that is not upright yet, and the scale at
/// which the picture covers it.
struct Cover {
    width: u32,
    height: u32,
    scale: f64,
}

fn cover(width: u32, height: u32, orientation: Orientation, options: Options) -> Cover {
    let (across, down) = (u32::from(options.width), u32::from(options.height));
    let (across, down) = match orientation {
        Orientation::Rotate90
        | Orientation::Rotate270
        | Orientation::Rotate90FlipH
        | Orientation::Rotate270FlipH => (down, across),
        _ => (across, down),
    };
    let scale = f64::from(across) / f64::from(width);
    Cover {
        width: across,
        height: down,
        scale: scale.max(f64::from(down) / f64::from(height)),
    }
}

/// Scale to cover the box, crop the center, then turn the small result upright.
fn fill(picture: Picture, webp: bool, options: Options) -> Result<DynamicImage> {
    let orientation = picture.orientation;
    let (from_right, from_bottom) = match orientation {
        Orientation::NoTransforms | Orientation::Rotate90FlipH => (false, false),
        Orientation::FlipHorizontal | Orientation::Rotate270 => (true, false),
        Orientation::FlipVertical | Orientation::Rotate90 => (false, true),
        Orientation::Rotate180 | Orientation::Rotate270FlipH => (true, true),
    };
    let Cover {
        width,
        height,
        scale,
    } = cover(picture.width, picture.height, orientation, options);
    // vips leaves it to libwebp to shrink WebP images.
    let by_libwebp = webp && scale < 1.0;
    let span = |source, target, reduced, from_end| {
        crop_span(source, target, scale, reduced, from_end, by_libwebp)
    };

    let mut resizer = Resizer::new();
    // `reduced` is 2 for a plane with half the sides of the picture.
    let mut resize = |pixels: &[u8], kind: PixelType, reduced: u32| -> Result<Vec<u8>> {
        let source = ImageRef::new(
            picture.width.div_ceil(reduced),
            picture.height.div_ceil(reduced),
            pixels,
            kind,
        )?;
        let mut target = Image::new(width, height, kind);
        let (left, crop_width) = span(picture.width, width, reduced, from_right);
        let (top, crop_height) = span(picture.height, height, reduced, from_bottom);
        let scale = scale * f64::from(reduced);
        let filter = if by_libwebp && scale < 0.75 {
            // libwebp averages areas. This comes closest to it.
            FilterType::Hamming
        } else if by_libwebp || reduced > 1 {
            FilterType::Bilinear
        } else if scale > 1.0 {
            FilterType::CatmullRom
        } else {
            FilterType::Lanczos3
        };
        let resize = ResizeOptions::new()
            .resize_alg(ResizeAlg::Convolution(filter))
            .crop(left, top, crop_width, crop_height);
        resizer.resize(&source, &mut target, &resize)?;
        Ok(target.into_vec())
    };

    let small = match &picture.pixels {
        Pixels::Gray(pixels) => {
            let pixels = resize(pixels, PixelType::U8, 1)?;
            GrayImage::from_raw(width, height, pixels).map(DynamicImage::from)
        }
        Pixels::Rgb(pixels) => {
            let pixels = resize(pixels, PixelType::U8x3, 1)?;
            RgbImage::from_raw(width, height, pixels).map(DynamicImage::from)
        }
        Pixels::Yuv([y, u, v]) => {
            let y = resize(y, PixelType::U8, 1)?;
            let u = resize(u, PixelType::U8, 2)?;
            let v = resize(v, PixelType::U8, 2)?;
            RgbImage::from_raw(width, height, yuv_to_rgb(&y, &u, &v)).map(DynamicImage::from)
        }
    };
    let mut small = small.ok_or("resized buffer has the wrong size")?;
    drop(picture);
    small.apply_orientation(orientation);
    Ok(small)
}

/// Start and length, along one axis of a plane, of the centered crop that fills `target` pixels.
///
/// vips turns the image upright, scales it to a rounded size, and then crops at a whole pixel.
/// Following that rounding avoids a shift of up to one pixel, which is visible on text.
/// `source` is the side of the whole picture. The plane has one sample for each `reduced` pixels.
/// `from_end` is for an axis that is reversed when the image is turned upright.
fn crop_span(
    source: u32,
    target: u32,
    scale: f64,
    reduced: u32,
    from_end: bool,
    by_libwebp: bool,
) -> (f64, f64) {
    let samples = f64::from(source.div_ceil(reduced));
    let (source, target) = (f64::from(source), f64::from(target));
    let scaled = source * scale;
    let scaled = if by_libwebp {
        scaled.round_ties_even()
    } else {
        scaled.round()
    }
    .max(target);
    let margin = (scaled - target) / 2.0;
    let offset = if from_end {
        margin.ceil()
    } else {
        margin.floor()
    };

    // Where the scaled picture starts, and the distance between two of its pixels.
    let (start, step) = if !by_libwebp {
        let reduced = f64::from(reduced);
        let step = 1.0 / (scale * reduced);
        ((source / reduced - scaled * step) / 2.0, step)
    } else if (2.0..scaled).contains(&samples) {
        // libwebp enlarges from the center of the first sample to the center of the last.
        let step = (samples - 1.0) / (scaled - 1.0);
        ((1.0 - step) / 2.0, step)
    } else {
        (0.0, samples / scaled)
    };
    let length = (target * step).min(samples);
    let start = (start + offset * step).clamp(0.0, samples - length);
    (start, length)
}

/// BT.601 with limited range, in the fixed-point arithmetic of libwebp.
fn yuv_to_rgb(y: &[u8], u: &[u8], v: &[u8]) -> Vec<u8> {
    let part = |value: u8, factor: i32| (i32::from(value) * factor) >> 8;
    let clip = |value: i32| (value >> 6).clamp(0, 255) as u8;
    let pixel = |((&y, &u), &v)| {
        let y = part(y, 19077);
        [
            clip(y + part(v, 26149) - 14234),
            clip(y - part(u, 6419) - part(v, 13320) + 8708),
            clip(y + part(u, 33050) - 17685),
        ]
    };
    let rgb: Vec<_> = y.iter().zip(u).zip(v).map(pixel).collect();
    rgb.into_flattened()
}

fn encode(image: &DynamicImage, quality: u8) -> Result<Vec<u8>> {
    let mut out = Vec::new();
    let mut encoder = Encoder::new(&mut out, quality);
    // vips keeps the full color resolution from quality 90 on.
    encoder.set_sampling_factor(if quality < 90 {
        SamplingFactor::F_2_2
    } else {
        SamplingFactor::F_1_1
    });
    encoder.set_chroma_subsampling_method(ChromaSubsamplingMethod::Average);
    let color = if image.color().has_color() {
        ColorType::Rgb
    } else {
        ColorType::Luma
    };
    let (width, height) = (image.width().try_into()?, image.height().try_into()?);
    encoder.encode(image.as_bytes(), width, height, color)?;
    Ok(out)
}

fn write_atomic(output: &Path, data: &[u8]) -> Result<()> {
    let temp = temp_path(output).ok_or("not a file name")?;
    let mut file = match File::create_new(&temp) {
        // Left behind by a killed process that had the same ID.
        Err(error) if error.kind() == ErrorKind::AlreadyExists => {
            fs::remove_file(&temp)?;
            File::create_new(&temp)?
        }
        file => file?,
    };
    let written = file
        .write_all(data)
        .and_then(|()| fs::rename(&temp, output));
    if written.is_err() {
        let _ = fs::remove_file(&temp);
    }
    Ok(written?)
}

/// `OUT.<pid>.jpg`, cut to the longest name Linux allows. omarchy-menu-images sweeps
/// "$thumbnail".*.jpg, so a file orphaned by SIGKILL gets cleaned up there.
fn temp_path(output: &Path) -> Option<PathBuf> {
    let suffix = format!(".{}.jpg", std::process::id());
    let name = output.file_name()?.as_bytes();
    let name = &name[..name.len().min(255 - suffix.len())];
    Some(output.with_file_name(OsStr::from_bytes(&[name, suffix.as_bytes()].concat())))
}

#[cfg(test)]
mod tests {
    use super::crop_span;
    use super::decode::MAX_SIDE;

    /// The resizer refuses a crop that passes the edge by even a rounding error.
    #[test]
    fn crops_stay_inside_the_picture() {
        // The box side, and the least scale that the other side of the picture asks for.
        let cases = [
            (1536, 0.0),
            (864, 0.0),
            (864, 0.3),
            (1536, 0.9187),
            (4096, 0.7),
            (1, 0.01),
        ];
        for source in 1..=MAX_SIDE {
            for (target, other) in cases {
                let scale = (f64::from(target) / f64::from(source)).max(other);
                for flags in 0..8 {
                    let (from_end, by_libwebp) = (flags & 1 != 0, flags & 2 != 0);
                    let reduced = if flags & 4 != 0 { 2 } else { 1 };
                    let (start, length) =
                        crop_span(source, target, scale, reduced, from_end, by_libwebp);
                    let samples = f64::from(source.div_ceil(reduced));
                    assert!(
                        start >= 0.0 && length > 0.0 && start + length <= samples,
                        "{source} / {reduced} to {target} at {scale}: {start} + {length}"
                    );
                }
            }
        }
    }
}
