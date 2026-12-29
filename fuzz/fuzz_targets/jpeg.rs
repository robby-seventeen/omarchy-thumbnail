#![no_main]

use libfuzzer_sys::{Corpus, fuzz_target};

fuzz_target!(|data: &[u8]| -> Corpus { omarchy_thumbnail_fuzz::check(data, b"\xff\xd8") });
