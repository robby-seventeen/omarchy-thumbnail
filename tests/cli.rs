use std::fs::{self, File};
use std::io::Cursor;
use std::path::{Path, PathBuf};
use std::process::{Command, Output};

use image::codecs::jpeg::JpegEncoder;
use image::codecs::png::PngEncoder;
use image::metadata::Orientation;
use image::{
    DynamicImage, GenericImageView, ImageEncoder, ImageFormat, Rgb, RgbImage, Rgba, RgbaImage,
};

const EXE: &str = env!("CARGO_BIN_EXE_omarchy-thumbnail");
const DATA: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/tests/data");

struct Dir(PathBuf);

impl Dir {
    fn new(name: &str) -> Self {
        let path = Path::new(env!("CARGO_TARGET_TMPDIR")).join(name);
        let _ = fs::remove_dir_all(&path);
        fs::create_dir_all(&path).unwrap();
        Dir(path)
    }

    fn write(&self, name: &str, data: &[u8]) -> PathBuf {
        let path = self.0.join(name);
        fs::write(&path, data).unwrap();
        path
    }

    fn names(&self) -> Vec<String> {
        let mut names: Vec<_> = fs::read_dir(&self.0)
            .unwrap()
            .map(|e| e.unwrap().file_name().into_string().unwrap())
            .collect();
        names.sort();
        names
    }
}

fn run(input: &Path, output: &Path, size: &str) -> Output {
    Command::new(EXE)
        .args([input, output])
        .args(["--size", size])
        .output()
        .unwrap()
}

/// Run on `data` and decode the thumbnail.
fn thumbnail(dir: &Dir, data: &[u8], size: &str) -> DynamicImage {
    let input = dir.write("in", data);
    let output = dir.0.join("out.jpg");
    let result = run(&input, &output, size);
    assert!(result.status.success(), "{result:?}");
    image::open(&output).unwrap()
}

fn encoded(image: &DynamicImage, format: ImageFormat) -> Vec<u8> {
    let mut out = Cursor::new(Vec::new());
    image.write_to(&mut out, format).unwrap();
    out.into_inner()
}

/// Files in a directory of `tests/data`, with their names.
fn samples(directory: &str) -> Vec<(PathBuf, String)> {
    let files = fs::read_dir(Path::new(DATA).join(directory)).unwrap();
    files
        .map(|file| file.unwrap())
        .map(|file| (file.path(), file.file_name().into_string().unwrap()))
        .collect()
}

/// Left half red, right half blue.
fn halves(width: u32, height: u32) -> DynamicImage {
    RgbImage::from_fn(width, height, |x, _| {
        if x < width / 2 {
            Rgb([255, 0, 0])
        } else {
            Rgb([0, 0, 255])
        }
    })
    .into()
}

fn close(actual: Rgb<u8>, expected: [u8; 3]) -> bool {
    actual
        .0
        .iter()
        .zip(expected)
        .all(|(a, b)| a.abs_diff(b) < 12)
}

/// Mean difference per color value, from 0 to 255.
fn difference(a: &DynamicImage, b: &DynamicImage) -> f64 {
    assert_eq!(a.dimensions(), b.dimensions());
    let (a, b) = (a.to_rgb8(), b.to_rgb8());
    let sum: u64 = a
        .iter()
        .zip(b.iter())
        .map(|(a, b)| u64::from(a.abs_diff(*b)))
        .sum();
    sum as f64 / a.len() as f64
}

/// Little-endian TIFF with one tag.
fn exif(orientation: u8) -> Vec<u8> {
    let mut exif = b"II*\0\x08\0\0\0\x01\0\x12\x01\x03\0\x01\0\0\0\0\0\0\0\0\0\0\0".to_vec();
    exif[18] = orientation;
    exif
}

#[test]
fn every_format_fills_the_box_whatever_the_extension() {
    let dir = Dir::new("formats");
    let formats = [
        ImageFormat::Jpeg,
        ImageFormat::Png,
        ImageFormat::Gif,
        ImageFormat::Bmp,
        ImageFormat::WebP,
    ];
    for format in formats {
        for (width, height) in [(400, 300), (40, 90)] {
            let input = dir.write("misnamed.txt", &encoded(&halves(width, height), format));
            let output = dir.0.join("out.jpg");
            let result = run(&input, &output, "160x90");
            assert!(result.status.success(), "{format:?}: {result:?}");
            let bytes = fs::read(&output).unwrap();
            assert_eq!(image::guess_format(&bytes).unwrap(), ImageFormat::Jpeg);
            let image = image::load_from_memory(&bytes).unwrap().into_rgb8();
            assert_eq!(image.dimensions(), (160, 90), "{format:?}");
            assert!(close(*image.get_pixel(5, 45), [255, 0, 0]), "{format:?}");
            assert!(close(*image.get_pixel(154, 45), [0, 0, 255]), "{format:?}");
        }
    }
}

/// `expected` holds what vipsthumbnail made of each file. See tests/data/README.md.
#[test]
fn matches_vips() {
    let dir = Dir::new("vips");
    let output = dir.0.join("out.jpg");
    for (input, name) in samples("render") {
        let result = run(&input, &output, "96x54");
        assert!(result.status.success(), "{result:?}");
        let ours = image::open(&output).unwrap();
        let vips = image::open(format!("{DATA}/expected/{name}.jpg")).unwrap();
        assert_eq!(ours.color(), vips.color(), "{name}");
        // vips puts enlarged images half a pixel too far to the right and down.
        let limit = if name.contains("enlarged") { 6.0 } else { 2.5 };
        let difference = difference(&ours, &vips);
        assert!(difference < limit, "{name} differs by {difference}");
    }
}

#[test]
fn refuses_bad_files_without_crashing() {
    let dir = Dir::new("refuse");
    for (input, name) in samples("refuse") {
        let result = run(&input, &dir.0.join("out.jpg"), "1536x864");
        // A crash has no exit code.
        assert_eq!(result.status.code(), Some(1), "{name}: {result:?}");
        let message = String::from_utf8(result.stderr).unwrap();
        assert!(message.contains(&name), "{message}");
        assert!(!message.contains("panicked"), "{message}");
        let too_large = name.starts_with("too-large");
        assert_eq!(message.contains("too large"), too_large, "{message}");
        assert!(dir.names().is_empty(), "{name}");
    }
}

#[test]
fn keeps_what_a_truncated_file_still_holds() {
    let dir = Dir::new("truncated");
    for name in ["png-plain.png", "gif-plain.gif", "jpeg-plain.jpg"] {
        let data = fs::read(format!("{DATA}/render/{name}")).unwrap();
        let whole = thumbnail(&dir, &data, "96x54");
        let half = thumbnail(&dir, &data[..data.len() / 2], "96x54");
        let top = |image: &DynamicImage| image.crop_imm(0, 0, 96, 12);
        assert!(difference(&top(&whole), &top(&half)) < 2.0, "{name}");
        assert!(difference(&whole, &half) > 2.0, "{name}");
    }
}

#[test]
fn crops_the_center() {
    let dir = Dir::new("crop");
    let bands = |along: fn(u32, u32) -> u32| {
        move |x, y| {
            if (100..200).contains(&along(x, y)) {
                Rgb([0, 255, 0])
            } else {
                Rgb([255, 0, 0])
            }
        }
    };
    let tall = RgbImage::from_fn(100, 300, bands(|_, y| y));
    let wide = RgbImage::from_fn(300, 100, bands(|x, _| x));
    for picture in [tall, wide] {
        let data = encoded(&picture.into(), ImageFormat::Png);
        let image = thumbnail(&dir, &data, "100x100").into_rgb8();
        for i in [4, 50, 95] {
            assert!(close(*image.get_pixel(50, i), [0, 255, 0]), "row {i}");
            assert!(close(*image.get_pixel(i, 50), [0, 255, 0]), "column {i}");
        }
    }
}

#[test]
fn every_orientation_gives_the_same_thumbnail() {
    let dir = Dir::new("orientations");
    // Lines that a shift of one pixel would invert.
    let upright: DynamicImage = RgbImage::from_fn(403, 227, |x, y| {
        let line = if x < 200 { x / 4 } else { y / 4 };
        Rgb([if line % 2 == 0 { 230 } else { 20 }, (x / 2) as u8, y as u8])
    })
    .into();
    let stored = |orientation: u8| {
        let turn = match orientation {
            6 => Orientation::Rotate270,
            8 => Orientation::Rotate90,
            // The others undo themselves.
            other => Orientation::from_exif(other).unwrap(),
        };
        let mut picture = upright.clone();
        picture.apply_orientation(turn);
        let mut data = Vec::new();
        let mut encoder = PngEncoder::new(&mut data);
        encoder.set_exif_metadata(exif(orientation)).unwrap();
        picture.write_with_encoder(encoder).unwrap();
        data
    };
    // Each size leaves an odd number of rows or columns to crop.
    for size in ["100x51", "50x56"] {
        let expected = thumbnail(&dir, &stored(1), size);
        for orientation in 2..=8 {
            let actual = thumbnail(&dir, &stored(orientation), size);
            let difference = difference(&expected, &actual);
            assert!(difference < 1.0, "{orientation} to {size}: {difference}");
        }
    }
}

#[test]
fn strips_exif() {
    let dir = Dir::new("exif");
    let mut data = Vec::new();
    let mut encoder = JpegEncoder::new_with_quality(&mut data, 95);
    encoder.set_exif_metadata(exif(6)).unwrap();
    halves(200, 100).write_with_encoder(encoder).unwrap();
    assert!(data.windows(4).any(|w| w == b"Exif"));

    let image = thumbnail(&dir, &data, "50x100").into_rgb8();
    assert!(
        close(*image.get_pixel(25, 5), [255, 0, 0]),
        "left edge turns to the top"
    );
    assert!(close(*image.get_pixel(25, 94), [0, 0, 255]));
    let bytes = fs::read(dir.0.join("out.jpg")).unwrap();
    assert!(!bytes.windows(4).any(|w| w == b"Exif"));
}

#[test]
fn transparency_becomes_black() {
    let dir = Dir::new("alpha");
    let clear = RgbaImage::from_pixel(64, 64, Rgba([255, 255, 255, 0]));
    for format in [ImageFormat::Png, ImageFormat::WebP, ImageFormat::Gif] {
        let data = encoded(&clear.clone().into(), format);
        let image = thumbnail(&dir, &data, "32x32").into_rgb8();
        assert!(close(*image.get_pixel(16, 16), [0, 0, 0]), "{format:?}");
    }
}

/// Only the size in the header differs between the accepted and the refused files. The decoder
/// fills in missing data, so nothing but the limits can refuse them.
#[test]
fn limits_go_by_the_header() {
    let dir = Dir::new("limits");
    let output = dir.0.join("out.jpg");
    let run = |data: &[u8]| run(&dir.write("in", data), &output, "160x90");
    let refused = |result: Output| {
        let message = String::from_utf8(result.stderr).unwrap();
        result.status.code() == Some(1) && message.contains("too large")
    };

    let mut jpeg = encoded(&halves(16, 16), ImageFormat::Jpeg);
    let size = jpeg.windows(2).position(|w| w == [0xff, 0xc0]).unwrap() + 5;
    let mut sized = |width: u16, height: u16| {
        jpeg[size..size + 2].copy_from_slice(&height.to_be_bytes());
        jpeg[size + 2..size + 4].copy_from_slice(&width.to_be_bytes());
        jpeg.clone()
    };
    assert!(run(&sized(2000, 2000)).status.success());
    assert!(refused(run(&sized(20_000, 20_000))), "memory");

    let strip = |width| encoded(&halves(width, 1), ImageFormat::Png);
    assert!(run(&strip(32_768)).status.success());
    assert!(refused(run(&strip(32_769))), "side");

    // The rest of these files is a hole, which takes no disk space.
    let run_long = |data: &[u8], length: u64| {
        let input = dir.write("in", data);
        let file = File::options().write(true).open(&input).unwrap();
        file.set_len(length).unwrap();
        self::run(&input, &output, "160x90")
    };
    assert!(refused(run_long(b"", 300 << 20)), "file");

    // The WebP decoder makes two copies of the image data.
    let mut webp = fs::read(format!("{DATA}/render/webp-lossy.webp")).unwrap();
    let mut with_data = |length: u32| {
        webp[16..20].copy_from_slice(&length.to_le_bytes());
        run_long(&webp, u64::from(length) + 20)
    };
    assert!(with_data(50 << 20).status.success());
    assert!(refused(with_data(150 << 20)), "copies");
}

#[test]
fn failure_keeps_the_old_output_and_leaves_no_temp_file() {
    let dir = Dir::new("failure");
    let output = dir.write("out.jpg", b"previous");
    let png = encoded(&halves(300, 300), ImageFormat::Png);
    let bmp = encoded(&halves(300, 300), ImageFormat::Bmp);
    for bad in [&b""[..], b"not an image", &png[..60], &bmp[..bmp.len() / 2]] {
        let input = dir.write("in.png", bad);
        assert_eq!(run(&input, &output, "160x90").status.code(), Some(1));
        assert_eq!(fs::read(&output).unwrap(), b"previous");
        assert_eq!(dir.names(), ["in.png", "out.jpg"]);
    }

    // A directory cannot be replaced, so this fails at the rename.
    let input = dir.write("in.png", &png);
    fs::create_dir(dir.0.join("taken")).unwrap();
    assert_eq!(
        run(&input, &dir.0.join("taken"), "160x90").status.code(),
        Some(1)
    );
    assert_eq!(dir.names(), ["in.png", "out.jpg", "taken"]);
}

#[test]
fn errors_name_the_file_at_fault() {
    let dir = Dir::new("errors");
    let input = dir.write("in.png", &encoded(&halves(30, 30), ImageFormat::Png));
    let missing = dir.0.join("missing.png");
    let nowhere = dir.0.join("nowhere/out.jpg");
    for (input, output, fault) in [(&missing, &input, &missing), (&input, &nowhere, &nowhere)] {
        let result = run(input, output, "10x10");
        assert_eq!(result.status.code(), Some(1));
        let message = String::from_utf8(result.stderr).unwrap();
        assert!(message.contains(&format!("{fault:?}")), "{message}");
    }
}

#[test]
fn survives_stderr_that_cannot_be_written() {
    for (args, code) in [(&["a", "b", "--size", "9x9"][..], 1), (&[], 2)] {
        let full = File::options().write(true).open("/dev/full").unwrap();
        let status = Command::new(EXE).args(args).stderr(full).status().unwrap();
        assert_eq!(status.code(), Some(code));
    }
}

#[test]
fn writes_awkward_output_names() {
    let dir = Dir::new("names");
    let input = dir.write("in.png", &encoded(&halves(30, 30), ImageFormat::Png));
    // The longest name Linux allows leaves no room for a suffix.
    let long = dir.0.join("x".repeat(255));
    assert!(run(&input, &long, "10x10").status.success());
    assert_eq!(dir.names(), ["in.png", &"x".repeat(255)]);

    // A killed process can leave a temp file, and process IDs come around again. `exec` keeps
    // the ID, so the name is known here.
    let script = r#"touch "$2.$$.jpg" && exec "$0" "$1" "$2" --size 10x10"#;
    let output = dir.0.join("out.jpg");
    let status = Command::new("sh")
        .args(["-c", script, EXE])
        .args([&input, &output])
        .status()
        .unwrap();
    assert!(status.success());
    assert_eq!(dir.names(), ["in.png", "out.jpg", &"x".repeat(255)]);
}

#[test]
fn quality_changes_the_file_size() {
    let dir = Dir::new("quality");
    let input = Path::new(DATA).join("render/jpeg-plain.jpg");
    let size = |quality: &str| {
        let output = dir.0.join("out.jpg");
        let mut command = Command::new(EXE);
        command.args([&input, &output]).args(["--size", "160x90"]);
        if !quality.is_empty() {
            command.args(["--quality", quality]);
        }
        assert!(command.status().unwrap().success());
        fs::metadata(output).unwrap().len()
    };
    assert_eq!(size(""), size("82"));
    assert!(size("1") < size("82") && size("82") < size("100"));
}

#[test]
fn rejects_bad_arguments() {
    let cases: [&[&str]; 9] = [
        &[],
        &["in", "out"],
        &["in", "--size", "10x10"],
        &["in", "out", "--size", "0x10"],
        &["in", "out", "--size", "10x4097"],
        &["in", "out", "--size", "10"],
        &["in", "out", "--size", "10x10", "--quality", "0"],
        &["in", "out", "--size", "10x10", "--quality", "101"],
        &["in", "out", "--size", "10x10", "--unknown"],
    ];
    for args in cases {
        let status = Command::new(EXE).args(args).output().unwrap().status;
        assert_eq!(status.code(), Some(2), "{args:?}");
    }
}
