//! WebP files. The container is read here, and the decoder only gets the one image it needs,
//! because it copes badly with files that contradict themselves.

use std::io::Cursor;

use image::metadata::Orientation;
use image_webp::WebPDecoder;
use image_webp::vp8::Vp8Decoder;

use crate::decode::{
    Picture, Pixels, SMALL_BUFFERS, area, check_limits, flatten_in_place, orientation,
};
use crate::{Options, Result, cover};

/// `MAX_TABLE_BYTES` in vendor/image-webp.
const MAX_TABLES: usize = 32 << 20;

pub fn decode(input: &[u8], options: Options) -> Result<Picture> {
    let file = File::parse(input).ok_or("WebP file is damaged")?;
    let (width, height) = file.canvas;
    let frame = &file.frame;
    let whole = file.canvas == (frame.width, frame.height);
    let orientation = file.exif.map_or(Orientation::NoTransforms, orientation);

    let pixels = if whole && !frame.lossless && frame.alpha.is_none() {
        // The decoder briefly holds two copies of its input.
        check_limits(
            input,
            width,
            height,
            2,
            2 * frame.data.len() + SMALL_BUFFERS,
        )?;
        // libwebp drops the loop filter too when it shrinks an image this much.
        let loop_filter = cover(width, height, orientation, options).scale >= 0.75;
        Pixels::Yuv(frame.planes(loop_filter)?)
    } else {
        // Measured: up to 7 bytes per lossless pixel and 11 per lossy pixel with transparency.
        // `to_file` makes another copy of the data.
        let (per_pixel, copies) = if frame.lossless { (8, 1) } else { (12, 3) };
        let data = frame.data.len() + frame.alpha.map_or(0, <[u8]>::len);
        let decoding = area(frame.width, frame.height) * per_pixel + data * copies + MAX_TABLES;
        let canvas = if whole { 0 } else { 3 };
        check_limits(input, width, height, canvas, decoding + SMALL_BUFFERS)?;
        let pixels = frame.rgb()?;
        Pixels::Rgb(if whole { pixels } else { file.place(&pixels) })
    };
    Ok(Picture {
        width,
        height,
        pixels,
        orientation,
    })
}

struct File<'a> {
    canvas: (u32, u32),
    /// The image, or the first one of an animation.
    frame: Frame<'a>,
    position: (u32, u32),
    exif: Option<&'a [u8]>,
}

impl<'a> File<'a> {
    fn parse(input: &'a [u8]) -> Option<Self> {
        const ANIMATION: u8 = 0x02;
        const EXIF: u8 = 0x08;
        const ALPHA: u8 = 0x10;
        let mut chunks = Chunks(input.get(12..)?);
        let Some((b"VP8X", header)) = chunks.clone().next() else {
            let frame = Frame::find(chunks)?;
            return Some(Self {
                canvas: (frame.width, frame.height),
                frame,
                position: (0, 0),
                exif: None,
            });
        };

        let &[flags, _, _, _, w0, w1, w2, h0, h1, h2] = header.first_chunk()?;
        let canvas = (number([w0, w1, w2]) + 1, number([h0, h1, h2]) + 1);
        let exif = chunks.clone().find(|(name, _)| *name == b"EXIF");
        let exif = exif.filter(|_| flags & EXIF != 0).map(|(_, data)| data);

        let mut position = (0, 0);
        let frame = if flags & ANIMATION != 0 {
            chunks.find(|(name, _)| *name == b"ANIM")?;
            let (_, data) = chunks.find(|(name, _)| *name == b"ANMF")?;
            // The size given here can be wrong. vips goes by the image itself.
            let (&[x0, x1, x2, y0, y1, y2, ..], data) = data.split_first_chunk::<16>()?;
            position = (number([x0, x1, x2]) * 2, number([y0, y1, y2]) * 2);
            Frame::find(Chunks(data))?
        } else {
            let mut frame = Frame::find(chunks)?;
            if flags & ALPHA == 0 {
                frame.alpha = None;
                frame.opaque = true;
            }
            if canvas != (frame.width, frame.height) {
                return None;
            }
            frame
        };
        let fits = position.0 + frame.width <= canvas.0 && position.1 + frame.height <= canvas.1;
        fits.then_some(Self {
            canvas,
            frame,
            position,
            exif,
        })
    }

    /// Draw the frame on a black canvas.
    fn place(&self, pixels: &[u8]) -> Vec<u8> {
        let stride = self.canvas.0 as usize * 3;
        let mut canvas = vec![0; stride * self.canvas.1 as usize];
        let (left, top) = (self.position.0 as usize * 3, self.position.1 as usize);
        let rows = pixels.chunks_exact(self.frame.width as usize * 3);
        for (line, row) in canvas.chunks_exact_mut(stride).skip(top).zip(rows) {
            line[left..][..row.len()].copy_from_slice(row);
        }
        canvas
    }
}

fn number([a, b, c]: [u8; 3]) -> u32 {
    u32::from_le_bytes([a, b, c, 0])
}

/// Names and contents of RIFF chunks, up to the first incomplete one.
#[derive(Clone)]
struct Chunks<'a>(&'a [u8]);

impl<'a> Iterator for Chunks<'a> {
    type Item = (&'a [u8; 4], &'a [u8]);

    fn next(&mut self) -> Option<Self::Item> {
        let (name, rest) = self.0.split_first_chunk()?;
        let (length, rest) = rest.split_first_chunk()?;
        let length = u32::from_le_bytes(*length) as usize;
        let data = rest.get(..length)?;
        self.0 = rest.get(length + length % 2..).unwrap_or_default();
        Some((name, data))
    }
}

struct Frame<'a> {
    data: &'a [u8],
    lossless: bool,
    width: u32,
    height: u32,
    /// Transparency of a lossy image. A lossless one has it in `data`.
    alpha: Option<&'a [u8]>,
    /// Ignore any transparency.
    opaque: bool,
}

impl<'a> Frame<'a> {
    fn find(chunks: Chunks<'a>) -> Option<Self> {
        let mut alpha = None;
        for (name, data) in chunks {
            let (lossless, width, height) = match name {
                b"ALPH" => {
                    alpha = Some(data);
                    continue;
                }
                b"VP8 " => {
                    let &[_, _, _, 0x9d, 0x01, 0x2a, w0, w1, h0, h1] = data.first_chunk()? else {
                        return None;
                    };
                    let side = |bytes| u32::from(u16::from_le_bytes(bytes) & 0x3fff);
                    (false, side([w0, w1]), side([h0, h1]))
                }
                b"VP8L" => {
                    let &[0x2f, a, b, c, d] = data.first_chunk()? else {
                        return None;
                    };
                    let sides = u32::from_le_bytes([a, b, c, d]);
                    (true, (sides & 0x3fff) + 1, ((sides >> 14) & 0x3fff) + 1)
                }
                _ => continue,
            };
            return (width > 0 && height > 0).then_some(Self {
                data,
                lossless,
                width,
                height,
                alpha,
                opaque: false,
            });
        }
        None
    }

    /// Decode a lossy image without converting it to RGB.
    fn planes(&self, loop_filter: bool) -> Result<[Vec<u8>; 3]> {
        let frame = if loop_filter {
            Vp8Decoder::decode_frame(self.data)?
        } else {
            Vp8Decoder::decode_frame_unfiltered(self.data)?
        };
        let (width, height) = (self.width as usize, self.height as usize);
        let stride = width.next_multiple_of(16);
        let chroma = |plane| unpad(plane, stride / 2, width.div_ceil(2), height.div_ceil(2));
        Ok([
            unpad(frame.ybuf, stride, width, height),
            chroma(frame.ubuf),
            chroma(frame.vbuf),
        ])
    }

    /// Decode any image, with transparency over black.
    fn rgb(&self) -> Result<Vec<u8>> {
        let mut decoder = WebPDecoder::new(Cursor::new(self.to_file()))?;
        let size = decoder.output_buffer_size().ok_or("bad WebP size")?;
        let mut pixels = vec![0; size];
        decoder.read_image(&mut pixels)?;
        if decoder.has_alpha() {
            pixels = flatten_in_place(pixels, self.opaque);
        }
        Ok(pixels)
    }

    /// Wrap the image in a new still file.
    fn to_file(&self) -> Vec<u8> {
        let mut file = b"RIFF\0\0\0\0WEBP".to_vec();
        let mut push = |name: &[u8; 4], data: &[u8]| {
            file.extend(name);
            file.extend((data.len() as u32).to_le_bytes());
            file.extend(data);
            file.extend(&[0][..data.len() % 2]);
        };
        if let Some(alpha) = self.alpha {
            let [w0, w1, w2, _] = (self.width - 1).to_le_bytes();
            let [h0, h1, h2, _] = (self.height - 1).to_le_bytes();
            push(b"VP8X", &[0x10, 0, 0, 0, w0, w1, w2, h0, h1, h2]);
            push(b"ALPH", alpha);
        }
        push(if self.lossless { b"VP8L" } else { b"VP8 " }, self.data);
        let length = (file.len() - 8) as u32;
        file[4..8].copy_from_slice(&length.to_le_bytes());
        file
    }
}

/// Rows are padded to whole macroblocks, and so is the height.
fn unpad(mut plane: Vec<u8>, stride: usize, width: usize, height: usize) -> Vec<u8> {
    if width < stride {
        for row in 1..height {
            plane.copy_within(row * stride..row * stride + width, row * width);
        }
    }
    plane.truncate(width * height);
    plane
}
