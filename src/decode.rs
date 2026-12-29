//! Decoders for untrusted images. Each one reads the header, checks the limits, and only then
//! allocates memory for pixels.

use std::cell::Cell;
use std::error::Error;
use std::io::{self, Cursor, Read};
use std::num::NonZeroU64;
use std::rc::Rc;
use std::time::Duration;

use image::ImageDecoder;
use image::codecs::bmp::BmpDecoder;
use image::metadata::Orientation;
use rustix::time::{ClockId, clock_gettime};
use zune_jpeg::JpegDecoder;
use zune_jpeg::errors::DecodeErrors;
use zune_jpeg::zune_core::bytestream::ZCursor;
use zune_jpeg::zune_core::colorspace::ColorSpace;
use zune_jpeg::zune_core::options::DecoderOptions;

use crate::{Options, Result, webp};

pub const MAX_SIDE: u32 = 32_768;
/// Input, decoder buffers, and pixels together, as estimated from the header. Callers run one
/// process per core, so this counts several times.
pub const MAX_MEMORY: usize = 384 << 20;
/// What a decoder may use for rows and tables.
pub const SMALL_BUFFERS: usize = 16 << 20;
/// Processor time. A JPEG can ask for a hundred passes over every pixel, and a GIF can spend its
/// time rebuilding its decoding tables.
const MAX_TIME: Duration = Duration::from_secs(10);

fn processor_time() -> Duration {
    Duration::try_from(clock_gettime(ClockId::ProcessCPUTime)).unwrap_or_default()
}

/// A reader that fails once `end` has passed, so a decoder that loops cannot run forever.
struct Timed<'a> {
    data: &'a [u8],
    at: usize,
    end: Duration,
    expired: Rc<Cell<bool>>,
}

impl Read for Timed<'_> {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        if processor_time() >= self.end {
            self.expired.set(true);
            return Err(io::Error::new(
                io::ErrorKind::TimedOut,
                "image takes too long to decode",
            ));
        }
        let count = buf.len().min(self.data.len() - self.at);
        buf[..count].copy_from_slice(&self.data[self.at..self.at + count]);
        self.at += count;
        Ok(count)
    }
}

pub struct Picture {
    pub width: u32,
    pub height: u32,
    pub pixels: Pixels,
    pub orientation: Orientation,
}

pub enum Pixels {
    Gray(Vec<u8>),
    Rgb(Vec<u8>),
    /// Planes of a lossy WebP. The two chroma planes have half the sides, rounded up.
    Yuv([Vec<u8>; 3]),
}

#[derive(Clone, Copy, PartialEq)]
pub enum Format {
    Jpeg,
    Png,
    Gif,
    Bmp,
    WebP,
}

impl Format {
    pub const SIGNATURE_BYTES: u64 = 12;

    pub fn detect(data: &[u8]) -> Result<Self> {
        Ok(match data {
            [0xff, 0xd8, ..] => Self::Jpeg,
            [0x89, b'P', b'N', b'G', ..] => Self::Png,
            [b'G', b'I', b'F', b'8', ..] => Self::Gif,
            [b'B', b'M', ..] => Self::Bmp,
            [
                b'R',
                b'I',
                b'F',
                b'F',
                _,
                _,
                _,
                _,
                b'W',
                b'E',
                b'B',
                b'P',
                ..,
            ] => Self::WebP,
            _ => return Err("not a JPEG, PNG, GIF, BMP, or WebP image".into()),
        })
    }
}

/// This may shorten the header in `input`.
pub fn decode(format: Format, input: &mut [u8], options: Options) -> Result<Picture> {
    match format {
        Format::Jpeg => jpeg(input, MAX_TIME),
        Format::Png => png(input),
        Format::Gif => gif(input, MAX_TIME),
        Format::Bmp => bmp(input),
        Format::WebP => webp::decode(input, options),
    }
}

/// `per_pixel` and `extra` are the bytes that decoding takes on top of the input.
pub fn check_limits(
    input: &[u8],
    width: u32,
    height: u32,
    per_pixel: usize,
    extra: usize,
) -> Result<()> {
    if width == 0 || height == 0 {
        return Err("image is empty".into());
    }
    if width <= MAX_SIDE && height <= MAX_SIDE {
        let memory = area(width, height) * per_pixel + extra + input.len();
        if memory <= MAX_MEMORY {
            return Ok(());
        }
    }
    Err(format!("image is too large: {width}x{height}").into())
}

pub fn area(width: u32, height: u32) -> usize {
    width as usize * height as usize
}

fn over_black(value: u8, alpha: u8) -> u8 {
    ((u16::from(value) * u16::from(alpha) + 127) / 255) as u8
}

/// Read the orientation from EXIF data. Writers disagree on the `Exif` prefix and on the type of
/// the tag, so this takes any.
pub fn orientation(exif: &[u8]) -> Orientation {
    orientation_tag(exif)
        .and_then(Orientation::from_exif)
        .unwrap_or(Orientation::NoTransforms)
}

fn orientation_tag(exif: &[u8]) -> Option<u8> {
    let tiff = exif.strip_prefix(b"Exif\0\0").unwrap_or(exif);
    let little_endian = match tiff.get(..4)? {
        b"II*\0" => true,
        b"MM\0*" => false,
        _ => return None,
    };
    let number = |at: usize, size: usize| {
        let bytes = tiff.get(at..at.checked_add(size)?)?;
        let join = |value: u32, byte: &u8| (value << 8) | u32::from(*byte);
        Some(if little_endian {
            bytes.iter().rev().fold(0, join)
        } else {
            bytes.iter().fold(0, join)
        })
    };
    let directory = number(4, 4)? as usize;
    let entries = number(directory, 2)? as usize;
    let tag = (0..entries)
        .map(|i| directory + 2 + i * 12)
        .find(|&at| number(at, 2) == Some(0x0112))?;
    let size = match number(tag + 2, 2)? {
        1 => 1,
        3 => 2,
        4 => 4,
        _ => return None,
    };
    number(tag + 8, size)?.try_into().ok()
}

/// A piece of a JPEG or PNG header.
enum Part<'a> {
    /// The pixels depend on this.
    Needed,
    Exif(&'a [u8]),
    Other,
    /// The header ends here.
    Pixels,
}

/// Cut everything out of a header that the pixels do not depend on, because the decoders refuse
/// a picture for damage in its metadata. `next` finds the next part and its length. Returns where
/// the file starts now, and the orientation from the first EXIF data.
fn shorten_header(
    input: &mut [u8],
    signature: usize,
    next: fn(&[u8]) -> Option<(Part, usize)>,
) -> Option<(usize, Orientation)> {
    let mut orientation = None;
    let (mut at, mut kept) = (signature, signature);
    loop {
        let (part, length) = next(input.get(at..)?)?;
        match part {
            Part::Needed => {
                input.copy_within(at..at + length, kept);
                kept += length;
            }
            Part::Exif(data) if orientation.is_none() => {
                orientation = Some(self::orientation(data));
            }
            Part::Exif(_) | Part::Other => {}
            Part::Pixels => break,
        }
        at += length;
    }
    let start = at - kept;
    input.copy_within(..kept, start);
    Some((start, orientation.unwrap_or(Orientation::NoTransforms)))
}

fn jpeg_part(rest: &[u8]) -> Option<(Part<'_>, usize)> {
    // Like libjpeg, skip anything between the segments.
    let junk = rest
        .windows(2)
        .position(|pair| pair[0] == 0xff && pair[1] != 0xff)?;
    if junk > 0 {
        return Some((Part::Other, junk));
    }
    let marker = rest[1];
    let length = match marker {
        // These have no length and no data.
        0x00 | 0x01 | 0xd0..=0xd8 => return Some((Part::Other, 2)),
        0xd9 => return None,
        0xda => return Some((Part::Pixels, 0)),
        _ => u16::from_be_bytes(*rest.get(2..)?.first_chunk()?),
    };
    let length = 2 + usize::from(length.max(2));
    let data = rest.get(4..length)?;
    let part = match marker {
        0xe1 if data.starts_with(b"Exif\0\0") => Part::Exif(data),
        // How the colors are stored, by JFIF and by Adobe. libjpeg skips the latter if it is short.
        0xe0 => Part::Needed,
        0xee if data.len() >= 12 => Part::Needed,
        // Applications and comments
        0xe1..=0xef | 0xfe => Part::Other,
        _ => Part::Needed,
    };
    Some((part, length))
}

fn png_part(rest: &[u8]) -> Option<(Part<'_>, usize)> {
    let (length, rest) = rest.split_first_chunk()?;
    let (name, rest) = rest.split_first_chunk()?;
    if name == b"IDAT" {
        return Some((Part::Pixels, 0));
    }
    let length = u32::from_be_bytes(*length) as usize;
    // A checksum of 4 bytes follows the data.
    let data = &rest.get(..length + 4)?[..length];
    let part = match name {
        b"eXIf" => Part::Exif(data),
        b"tRNS" => Part::Needed,
        // An uppercase letter marks what every decoder has to know.
        [first, ..] if first.is_ascii_uppercase() => Part::Needed,
        _ => Part::Other,
    };
    Some((part, length + 12))
}

fn jpeg(input: &mut [u8], max_time: Duration) -> Result<Picture> {
    let (start, orientation) =
        shorten_header(input, 2, jpeg_part).ok_or("JPEG header is damaged")?;
    let options = DecoderOptions::default()
        .set_strict_mode(false)
        .set_max_width(MAX_SIDE as usize)
        .set_max_height(MAX_SIDE as usize)
        // The header is cut to what the pixels need. Between scans, ICC and Extended XMP can
        // still hold 16 MiB each, so keep none of it.
        .jpeg_set_max_metadata_size(0);
    let mut decoder = JpegDecoder::new_with_options(ZCursor::new(&input[start..]), options);
    let end = processor_time() + max_time;
    decoder.set_cancel(move || processor_time() >= end);
    let explain = |error| match error {
        DecodeErrors::Cancelled => "image takes too long to decode".into(),
        error => Box::<dyn Error>::from(error),
    };
    decoder.decode_headers().map_err(explain)?;
    let (width, height) = decoder.dimensions().ok_or("no JPEG header")?;
    let (width, height) = (width as u32, height as u32);

    let gray = decoder.input_colorspace() == Some(ColorSpace::Luma);
    let channels = if gray { 1 } else { 3 };
    if gray {
        decoder.set_options(options.jpeg_set_out_colorspace(ColorSpace::Luma));
    }

    // Progressive and multi-scan files keep every coefficient until the last scan. The decoder
    // stores them in 17 bits (progressive) or 32 bits each.
    let mut coefficients = 0;
    if decoder.buffers_all_coefficients() != Some(false) {
        let progressive = decoder.decoded_scans().is_some();
        let planes = decoder.raw_output().layout().ok_or("bad JPEG layout")?;
        let count: usize = planes.iter().map(|plane| plane.byte_size).sum();
        coefficients = if progressive {
            count * 9 / 4
        } else {
            count * 4
        };
    }
    check_limits(input, width, height, channels, coefficients + SMALL_BUFFERS)?;

    let mut pixels = vec![0; area(width, height) * channels];
    decoder.decode_into(&mut pixels).map_err(explain)?;
    Ok(Picture {
        width,
        height,
        pixels: if gray {
            Pixels::Gray(pixels)
        } else {
            Pixels::Rgb(pixels)
        },
        orientation,
    })
}

fn png(input: &mut [u8]) -> Result<Picture> {
    let (start, orientation) = shorten_header(input, 8, png_part).ok_or("PNG header is damaged")?;
    let limits = png::Limits {
        bytes: SMALL_BUFFERS,
    };
    let mut decoder = png::Decoder::new_with_limits(Cursor::new(&input[start..]), limits);
    decoder.set_transformations(png::Transformations::normalize_to_color8());
    decoder.ignore_checksums(true);
    let mut reader = decoder.read_info()?;

    let info = reader.info();
    let (width, height) = info.size();
    let palette = info.palette.as_deref().unwrap_or_default();
    if palette.len() % 3 != 0 || palette.len() > 768 {
        // The decoder panics on these.
        return Err("bad PNG palette".into());
    }
    let from = reader.output_color_type().0.samples();
    let to = if from < 3 { 1 } else { 3 };
    check_limits(input, width, height, to, SMALL_BUFFERS)?;

    let stride = width as usize * to;
    let mut pixels = vec![0; stride * height as usize];
    let mut flat = vec![0; stride];
    let mut rows = 0;
    let damage = loop {
        let row = match reader.next_interlaced_row() {
            Ok(Some(row)) => row,
            Ok(None) => break None,
            Err(error) => break Some(error),
        };
        let data = row.data();
        match row.interlace() {
            png::InterlaceInfo::Null(_) => {
                let line = pixels.chunks_exact_mut(stride).nth(rows);
                flatten(data, from, line.ok_or("too many PNG rows")?);
            }
            png::InterlaceInfo::Adam7(pass) => {
                flatten(data, from, &mut flat);
                let flat = &flat[..data.len() / from * to];
                png::expand_interlaced_row(&mut pixels, stride, flat, pass, to as u8 * 8);
            }
        }
        rows += 1;
    };
    // Like vips, keep the rows before the damage.
    if let (0, Some(error)) = (rows, damage) {
        return Err(error.into());
    }
    Ok(Picture {
        width,
        height,
        pixels: if to == 1 {
            Pixels::Gray(pixels)
        } else {
            Pixels::Rgb(pixels)
        },
        orientation,
    })
}

/// Copy gray, gray and alpha, RGB, or RGBA pixels, with transparency over black.
fn flatten(from: &[u8], channels: usize, to: &mut [u8]) {
    match channels {
        2 => {
            for ([value, alpha], to) in from.as_chunks().0.iter().zip(to) {
                *to = over_black(*value, *alpha);
            }
        }
        4 => {
            let pixels = from.as_chunks::<4>().0.iter();
            for ([color @ .., alpha], to) in pixels.zip(to.as_chunks_mut::<3>().0) {
                *to = color.map(|value| over_black(value, *alpha));
            }
        }
        _ => to[..from.len()].copy_from_slice(from),
    }
}

/// Turn RGBA into RGB without a second large buffer, over black or ignoring transparency.
pub fn flatten_in_place(mut pixels: Vec<u8>, opaque: bool) -> Vec<u8> {
    let count = pixels.len() / 4;
    for i in 0..count {
        let mut rgba = [0; 4];
        rgba.copy_from_slice(&pixels[i * 4..][..4]);
        let alpha = rgba[3];
        if !opaque && alpha != 255 {
            rgba = rgba.map(|value| over_black(value, alpha));
        }
        pixels[i * 3..][..3].copy_from_slice(&rgba[..3]);
    }
    pixels.truncate(count * 3);
    pixels
}

fn gif(input: &[u8], max_time: Duration) -> Result<Picture> {
    let mut options = gif::DecodeOptions::new();
    options.set_color_output(gif::ColorOutput::Indexed);
    options.allow_unknown_blocks(true);
    if let Some(limit) = NonZeroU64::new(SMALL_BUFFERS as u64) {
        options.set_memory_limit(gif::MemoryLimit::Bytes(limit));
    }
    let expired = Rc::new(Cell::new(false));
    let reader = Timed {
        data: input,
        at: 0,
        end: processor_time() + max_time,
        expired: Rc::clone(&expired),
    };
    let mut decoder = options.read_info(reader)?;
    let screen = (decoder.width(), decoder.height());
    let frame = decoder.next_frame_info()?.ok_or("GIF has no image")?;
    let (left, top) = (usize::from(frame.left), usize::from(frame.top));
    let (frame_width, frame_height) = (usize::from(frame.width), usize::from(frame.height));
    let (interlaced, transparent) = (frame.interlaced, frame.transparent);

    // vips distrusts screens that are huge or look like the author's monitor, and then uses the
    // size of the frame.
    let (mut width, mut height) = (left + frame_width, top + frame_height);
    let monitor = matches!(
        screen,
        (640, 480) | (640, 512) | (800, 600) | (1024, 768) | (1280, 1024) | (1600, 1200)
    );
    if screen.0 > 0 && screen.1 > 0 && screen.0 <= 2048 && screen.1 <= 2048 && !monitor {
        width = width.max(usize::from(screen.0));
        height = height.max(usize::from(screen.1));
    }
    check_limits(input, width as u32, height as u32, 3, SMALL_BUFFERS)?;
    if frame_width == 0 || frame_height == 0 {
        return Err("GIF image is empty".into());
    }

    let mut colors = [[0; 3]; 256];
    for (color, entry) in colors.iter_mut().zip(decoder.palette()?.as_chunks().0) {
        *color = *entry;
    }
    if let Some(index) = transparent {
        colors[usize::from(index)] = [0; 3];
    }

    let passes: &[(usize, usize)] = if interlaced {
        &[(0, 8), (4, 8), (2, 4), (1, 2)]
    } else {
        &[(0, 1)]
    };
    let lines = passes
        .iter()
        .flat_map(|&(start, step)| (start..frame_height).step_by(step));
    let mut pixels = vec![0; width * height * 3];
    let mut row = vec![0; frame_width];
    let mut rows = 0;
    for line in lines {
        // Like vips, keep the rows before any damage. A deadline is not damage.
        match decoder.fill_buffer(&mut row) {
            Ok(true) => {}
            Ok(false) => break,
            Err(_) if expired.get() => return Err("image takes too long to decode".into()),
            Err(_) => break,
        }
        let start = ((top + line) * width + left) * 3;
        let out = &mut pixels[start..][..frame_width * 3];
        for (out, &index) in out.as_chunks_mut().0.iter_mut().zip(&row) {
            *out = colors[usize::from(index)];
        }
        rows += 1;
    }
    if rows == 0 {
        return Err("GIF image data is damaged".into());
    }
    Ok(Picture {
        width: width as u32,
        height: height as u32,
        pixels: Pixels::Rgb(pixels),
        orientation: Orientation::NoTransforms,
    })
}

fn bmp(input: &[u8]) -> Result<Picture> {
    let decoder = BmpDecoder::new(Cursor::new(input))?;
    let (width, height) = decoder.dimensions();
    let color = decoder.color_type();
    let channels = usize::from(color.bytes_per_pixel());
    check_limits(input, width, height, channels, SMALL_BUFFERS)?;
    let mut pixels = vec![0; area(width, height) * channels];
    decoder.read_image(&mut pixels)?;
    if color.has_alpha() {
        pixels = flatten_in_place(pixels, false);
    }
    Ok(Picture {
        width,
        height,
        pixels: Pixels::Rgb(pixels),
        orientation: Orientation::NoTransforms,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn stops_a_slow_gif() {
        // Clear codes with the largest code size rebuild the decoding tables each time. One
        // megabyte took 1.8 seconds before the deadline was added.
        let mut data = b"GIF89a\x01\x00\x01\x00\x80\x00\x00".to_vec();
        data.extend([0; 6]);
        data.extend(b",\x00\x00\x00\x00\x01\x00\x01\x00\x00\x0b");
        let block = [0xff]
            .into_iter()
            .chain([0u8, 8, 0x80].into_iter().cycle().take(255));
        for _ in 0..1000 {
            data.extend(block.clone());
        }
        data.extend(b"\x00;");
        let error = gif(&data, Duration::from_millis(5)).err().unwrap();
        assert!(error.to_string().contains("too long"), "{error}");
    }

    #[test]
    fn stops_a_slow_jpeg() {
        let mut data = include_bytes!("../tests/data/render/jpeg-progressive.jpg").to_vec();
        let size = data.windows(2).position(|w| w == [0xff, 0xc2]).unwrap() + 5;
        data[size..size + 2].copy_from_slice(&3000u16.to_be_bytes());
        data[size + 2..size + 4].copy_from_slice(&4000u16.to_be_bytes());
        let error = jpeg(&mut data, Duration::from_millis(5)).err().unwrap();
        assert!(error.to_string().contains("too long"), "{error}");
    }
}
