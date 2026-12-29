"""Break the code in one place at a time and list the tests that notice.

Usage: source env.sh; python3 -I review/mutate.py [WORD...]
Works on copies in out/mutate, about 5 GB. With words, only the defects whose name has one of them.
"""
import concurrent.futures, os, pathlib, re, shutil, subprocess, sys
root = pathlib.Path(__file__).resolve().parent.parent; base = root / "out/mutate"
M = [
 ("crop ignores reversed axes", "src/lib.rs", "    let offset = if from_end {", "    let offset = if from_end && false {"),
 ("crop may pass the edge", "src/lib.rs", "let length = (target * step).min(samples);", "let length = target * step;"),
 ("no memory limit", "src/decode.rs", "if memory <= MAX_MEMORY {", "if memory <= MAX_MEMORY || true {"),
 ("no side limit", "src/decode.rs", "if width <= MAX_SIDE && height <= MAX_SIDE {", "if true {"),
 ("coefficients not counted", "src/decode.rs", "count * 4\n", "0\n"),
 ("no file size limit", "src/lib.rs", "if metadata.len() > MAX_INPUT_BYTES {", "if false {"),
 ("last EXIF segment wins", "src/decode.rs", "Part::Exif(data) if orientation.is_none() => {", "Part::Exif(data) => {"),
 ("JPEG metadata kept", "src/decode.rs", "0xe1..=0xef | 0xfe => Part::Other,", "0xe1..=0xef | 0xfe => Part::Needed,"),
 ("short Adobe segment kept", "src/decode.rs", "0xee if data.len() >= 12 => Part::Needed,", "0xee => Part::Needed,"),
 ("Adobe segment dropped", "src/decode.rs", "0xee if data.len() >= 12 => Part::Needed,", "0xee if data.len() >= 12 => Part::Other,"),
 ("JFIF segment dropped", "src/decode.rs", "0xe0 => Part::Needed,", "0xe0 => Part::Other,"),
 ("JPEG junk not skipped", "src/decode.rs", "    if junk > 0 {", "    if junk > 0 { return None; } else if false {"),
 ("FF 00 between segments not skipped", "src/decode.rs", "0x00 | 0x01 | 0xd0..=0xd8 =>", "0x01 | 0xd0..=0xd8 =>"),
 ("PNG metadata kept", "src/decode.rs", "        _ => Part::Other,\n    };\n    Some((part, length + 12))", "        _ => Part::Needed,\n    };\n    Some((part, length + 12))"),
 ("PNG transparency dropped", "src/decode.rs", 'b"tRNS" => Part::Needed,', 'b"tRNS" => Part::Other,'),
 ("PNG EXIF ignored", "src/decode.rs", 'b"eXIf" => Part::Exif(data),', ""),
 ("truncated PNG data refused", "src/decode.rs", "    if name == b\"IDAT\" {\n", "    if name == b\"IDAT\" {\n        rest.get(..u32::from_be_bytes(*length) as usize)?;\n"),
 ("no JPEG time limit", "src/decode.rs", "decoder.set_cancel(move || time() >= end);", "let _ = move || time() >= end;"),
 ("cancel not explained", "src/decode.rs", '"image takes too long to decode".into()', "Box::<dyn Error>::from(DecodeErrors::Cancelled)"),
 ("copies of lossy WebP data not counted", "src/webp.rs", "2 * frame.data.len() + SMALL_BUFFERS", "SMALL_BUFFERS"),
 ("no cap on WebP code tables", "vendor/image-webp/src/lossless/decoder/mod.rs", "if table_bytes > MAX_TABLE_BYTES {", "if table_bytes > usize::MAX - 1 {"),
 ("Exif prefix not stripped", "src/decode.rs", 'exif.strip_prefix(b"Exif\\0\\0").unwrap_or(exif)', "exif"),
 ("BYTE orientation ignored", "src/decode.rs", "        1 => 1,\n", ""),
 ("LONG orientation ignored", "src/decode.rs", "        4 => 4,\n", ""),
 ("PNG palette not checked", "src/decode.rs", "if palette.len() % 3 != 0 || palette.len() > 768 {", "if false {"),
 ("PNG checksums enforced", "src/decode.rs", "decoder.ignore_checksums(true);", ""),
 ("PNG damage is fatal", "src/decode.rs", "if let (0, Some(error)) = (rows, damage) {", "if let (_, Some(error)) = (rows, damage) {"),
 ("GIF damage is fatal", "src/decode.rs", "    if rows == 0 {\n        return Err(\"GIF", "    if rows < frame_height {\n        return Err(\"GIF"),
 ("GIF screen trusted", "src/decode.rs", "&& !monitor {", "{"),
 ("GIF transparency ignored", "src/decode.rs", "if let Some(index) = transparent {", "if let Some(index) = transparent.filter(|_| false) {"),
 ("GIF unknown blocks refused", "src/decode.rs", "options.allow_unknown_blocks(true);", ""),
 ("GIF interlace ignored", "src/decode.rs", "= if interlaced {", "= if interlaced && false {"),
 ("WebP alpha flag ignored", "src/webp.rs", "if flags & ALPHA == 0 {", "if false {"),
 ("WebP EXIF flag ignored", "src/webp.rs", "exif.filter(|_| flags & EXIF != 0)", "exif.filter(|_| true)"),
 ("WebP frame outside allowed", "src/webp.rs", "fits.then_some(Self {", "(fits || true).then_some(Self {"),
 ("WebP frame position ignored", "src/webp.rs", "canvas.chunks_exact_mut(stride).skip(top)", "canvas.chunks_exact_mut(stride).skip(top * 0)"),
 ("WebP padding kept", "src/webp.rs", "if width < stride {", "if false {"),
 ("WebP sizes not compared", "src/webp.rs", "if canvas != (frame.width, frame.height) {", "if false {"),
 ("WebP Lanczos", "src/lib.rs", "let by_libwebp = webp && scale < 1.0;", "let by_libwebp = false;"),
 ("chroma planes swapped", "src/lib.rs", "yuv_to_rgb(&y, &u, &v)", "yuv_to_rgb(&y, &v, &u)"),
 ("alpha not applied", "src/decode.rs", "((u16::from(value) * u16::from(alpha) + 127) / 255) as u8", "{ let _ = alpha; value }"),
 ("no arithmetic coding", "Cargo.toml", 'zune-jpeg = { version = "0.5.19", features = ["arith"] }', 'zune-jpeg = "0.5.19"'),
 ("panics on bad stderr", "src/main.rs", 'let _ = writeln!(std::io::stderr(), "{message}");', 'eprintln!("{message}");'),
 ("output errors blame input", "src/lib.rs", '.map_err(|error| format!("{output:?}: {error}"))', '.map_err(|error| format!("{input:?}: {error}"))'),
 ("stale temp file blocks", "src/lib.rs", "if error.kind() == ErrorKind::AlreadyExists", "if error.kind() == ErrorKind::Other"),
 ("long names not cut", "src/lib.rs", "&name[..name.len().min(255 - suffix.len())]", "name"),
 ("temp file left behind", "src/lib.rs", "let _ = fs::remove_file(&temp);", ""),
 ("quality ignored", "src/lib.rs", "Encoder::new(&mut out, quality)", "Encoder::new(&mut out, 82)"),
 ("output side not limited", "src/main.rs", "let sides = 1..=MAX_OUTPUT_SIDE;", "let sides = 1..=65535; let _ = MAX_OUTPUT_SIDE;"),
 ("color planes not halved", "src/lib.rs", "let step = 1.0 / (scale * reduced);", "let step = 1.0 / scale;"),
 ("color planes centered, not corner to corner", "src/lib.rs", "if (2.0..scaled).contains(&samples) {", "if false {"),
 ("one color sample gives an empty crop", "src/lib.rs", "(2.0..scaled).contains(&samples)", "(1.0..scaled).contains(&samples)"),
 ("color planes enlarged with a cubic", "src/lib.rs", "} else if by_libwebp || reduced > 1 {", "} else if by_libwebp {"),
 ("libwebp size rounded like vips", "src/lib.rs", "scaled.round_ties_even()", "scaled.floor()"),
 ("no Hamming", "src/lib.rs", "if by_libwebp && scale < 0.75 {", "if false {"),
 ("loop filter always off", "src/webp.rs", "options).scale >= 0.75;", "options).scale >= 7.5;"),
 ("loop filter always on", "src/webp.rs", "options).scale >= 0.75;", "options).scale >= 0.0;"),
 ("enlarged with Lanczos", "src/lib.rs", "} else if scale > 1.0 {", "} else if scale > 100.0 {"),
]
only = sys.argv[1:]
def worker(k):
    d = base / f"w{k}"; shutil.rmtree(d, ignore_errors=True); d.mkdir(parents=True)
    for n in ("src", "tests"): shutil.copytree(root / n, d / n)
    for n in ("Cargo.toml", "Cargo.lock"): shutil.copy(root / n, d / n)
    shutil.copytree(root / "vendor", d / "vendor")
    with open(d / "Cargo.toml", "a") as f: f.write('\n[workspace]\nexclude = ["vendor"]\n')
    return d
def run(d, name, file, old, new):
    text = (root / file).read_text(); f = d / file
    if text.count(old) != 1: return name, f"PATTERN FOUND {text.count(old)} TIMES"
    keep = f.read_text(); f.write_text(keep.replace(old, new))
    p = subprocess.run(["cargo", "test", "--offline", "--no-fail-fast"], cwd=d, capture_output=True, text=True, env=os.environ | {"CARGO_TARGET_DIR": str(base / f"t-{d.name}")})
    f.write_text(keep)
    failed = re.findall(r"^test (\S+) \.\.\. FAILED", p.stdout, re.M)
    if "error" in p.stderr and "could not compile" in p.stderr: return name, "DID NOT COMPILE " + p.stderr[-600:]
    return name, ", ".join(x.replace("tests::", "") for x in failed) or "*** NOT NOTICED ***"
dirs = [worker(k) for k in range(4)]
todo = [m for m in M if not only or any(o in m[0] for o in only)]
def lane(k): return [run(dirs[k], *m) for m in todo[k::4]]
with concurrent.futures.ThreadPoolExecutor(4) as ex:
    for rows in ex.map(lane, range(4)):
        for name, result in rows: print(f"{name:30} {result}", flush=True)
