use image::ImageFormat;
use libfuzzer_sys::Corpus;
use omarchy_thumbnail::{Options, thumbnail};

/// The seeds are 48x36, so these shrink a lot, shrink a little, enlarge, and crop the other way.
/// Lossy WebP is decoded and scaled differently for each of the first three.
const SIZES: [(u16, u16); 4] = [(16, 9), (44, 25), (64, 36), (9, 64)];

/// Run the whole pipeline on data that starts with `signature`, and check what comes out.
pub fn check(data: &[u8], signature: &[u8]) -> Corpus {
    if !data.starts_with(signature) {
        return Corpus::Reject;
    }
    let (width, height) = SIZES[data.len() % SIZES.len()];
    let options = Options {
        width,
        height,
        quality: 82,
    };
    if let Ok(jpeg) = thumbnail(data.to_vec(), options) {
        let image = image::load_from_memory_with_format(&jpeg, ImageFormat::Jpeg).unwrap();
        assert_eq!(
            (image.width(), image.height()),
            (width.into(), height.into())
        );
    }
    Corpus::Keep
}
