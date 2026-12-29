# Review, 2026-12-27

## Outcome

The findings about this project's own files were fixed the same day. The review itself, further down, is unchanged and describes the code before the fixes. Its line and item numbers refer to that version.

| Finding | State | What happens now |
| --- | --- | --- |
| 1. Malformed images abort the process | fixed | Decoder panics are caught, and an unwritable stderr is ignored. Of the two files, one is refused with exit 1 and the other gives a thumbnail, as in vips. Both crates already know about these panics (`NOTES.md`). |
| 2. The limit does not bound memory | fixed | The header gives the memory a decoder will take, and over 384 MiB the image is refused. The four files are refused within milliseconds at 3 MiB. The highest peak at the limit is 403 MiB. |
| 3. The whole input is read first | fixed | The size and the first 12 bytes are checked before the rest is read. The limit is 256 MiB, and the decoder no longer copies the input. |
| 4. Some EXIF orientations are ignored | fixed | All ten samples come out upright. |
| 5. Valid-enough files are refused | fixed | All samples give a thumbnail. BMP with a 64-byte OS/2 header is still refused. |
| 6. Other formats are refused | open | Your call. `DECISIONS.md` lists the difference. |
| 7. `--size` has no upper bound | fixed | Sides over 4096 give exit 2. |
| 8. Upstream cannot run the swap | addressed | Package, `PKGBUILD`, recipe and migration are prepared; `patches/menu-images-test.patch` is carried in the PR description until test edits are permitted. |
| 9. Crop one pixel off | fixed | Every orientation gives the same thumbnail. |
| 10. Errors name the wrong file | fixed | Also long output names and stale temp files. |
| 11. The limits test cannot fail | fixed | 18 tests replace the 7. They were checked by breaking the code on purpose (`RESULTS.md`). |
| 12. Weak fuzzing | fixed | New harness, seeds, and limits. All five formats were run again. |
| 13. `bench.py` accepts any tool name | fixed | It prints the usage. |
| 14. Wrong statements in the docs | fixed | |
| 15. Build paths in the binary | fixed | None left. |

## Second review

After those fixes, a reviewer who had not taken part in them went over the new code with about 850 generated files. What came out of it:

| Finding | State | What happens now |
| --- | --- | --- |
| A WebP of 4 MB with a single pixel takes 632 MiB for decoding tables, and the process aborts | fixed | The tables are limited to 32 MiB. The file is refused in 0.1 seconds at 44 MiB. |
| JPEGs of 215 bytes to 24 MB keep the decoder busy for 5 to 45 seconds | fixed | A JPEG is stopped after 10 seconds of processor time. The 215 bytes still take 6, against 5 in vips. |
| Damaged metadata refuses a JPEG or PNG that vips shows | fixed | The decoders no longer see metadata. All ten samples now match vips. |
| 32-bit BMP, rare kinds of JPEG, and some damaged GIFs differ from vips | documented | See the known differences in `DECISIONS.md`. |
| A comment about EXIF in PNG files was wrong | fixed | |

Checking its findings turned up one more: a lossy WebP padded to 240 MB made the process abort, because its decoder holds three copies of the file. The limits count these copies now.

No memory-safety problem was found this time either. The files behind the first three findings are in `review/repro/second/`.

## Third review, 2026-12-29

Reviewers on other models went over the code once more: a security reviewer for limits and parsers, a standards/spec reviewer, and a test/fuzz reviewer, each finding checked by a second reviewer on a different model. What survived:

| Finding | State | What happens now |
| --- | --- | --- |
| GIF has no decode deadline, so clear codes run to `RLIMIT_CPU` and die by SIGKILL, not exit 1 | fixed | `gif()` reads through a `Timed` wrapper with the same 10-second processor-time limit as JPEG, and exits 1 with `image takes too long to decode`. `decode::tests::stops_a_slow_gif` covers it. A 67 MB GIF that took 20 s and SIGKILL now stops at 10 s with exit 1. |
| ICC and Extended XMP between JPEG scans are kept (16 MiB each) outside the 384 MiB estimate | fixed | `jpeg_set_max_metadata_size(0)`. A crafted progressive JPEG with 15 MB of inter-scan ICC peaked 50 MB before and 34 MB after; orientation is read from the header first, so it is unaffected. |
| The resizer and output add to memory beyond the 384 MiB estimate | documented | At 4096x4096 a 11328x11328 PNG peaks 552 MiB (under the 640 MiB address-space limit); `DECISIONS.md` item 6 now states this. No refusal change. |

Packaging is in place: `packaging/PKGBUILD` builds `omarchy-thumbnail` from tag `v0.1.0` of `robby-seventeen/omarchy-thumbnail` under MIT, `omarchy-pkgs` carries the recipe and conditional depends for `omarchy` and `omarchy-dev`, and upstream adds the package to `install/omarchy-base.packages`, removes `libvips`, and adds `migrations/1798555716.sh`. The five-format caveat goes in the PR description, and `patches/menu-images-test.patch` is carried there because test-edit permission was not given. With the swap applied and that patch, all 17 checks in `menu-images-test.sh` pass.

## The review

Scope: everything in this directory, plus the one-line change in `upstream/bin/omarchy-menu-images`.

Method: an independent multi-agent code review, followed by first-hand reproduction of its main findings with the release binary, and some extra checks of my own. Items marked "(review only)" were verified by the reviewers but not re-run by me. No code, test, script, or upstream file was changed.

## Verdict

Not ready for untrusted images yet. No memory-safety bug was found: every crash is a Rust panic or a failed allocation, not memory corruption. But two problems can be triggered at will by a hostile image (findings 1 and 2), and several images that vipsthumbnail handled now fail or come out sideways (findings 4 to 6).

## Fix before using on untrusted images

### 1. Malformed images abort the process

A decoder panic kills the tool with SIGABRT and a core dump, where it should exit 1. `Cargo.toml` sets `panic = "abort"` and nothing catches the panic.

- `review/repro/crash/plte4.png` (85 bytes, palette chunk of 4 bytes): panic in `png` 0.18.1, `palette.rs:74`. vipsthumbnail fails cleanly with exit 255.
- `review/repro/crash/anmf-alph-vp8-1x1.webp` (532 bytes): panic in `image-webp` 0.2.5, `lossy/yuv.rs:93`. vipsthumbnail renders it.
- `omarchy-thumbnail missing.png o.jpg --size 10x10 2>/dev/full`: `eprintln!` panics when stderr cannot be written.
- A failed allocation aborts the same way (see finding 7).

No partial output file is left in any of these cases. The harm is the crash itself. Omarchy's `omarchy-crash-watch` turns core dumps into desktop notifications (at most one per program per 60 seconds), and stills get no failure marker, so the crash repeats on every picker open.

Both panics are bugs in the upstream crates. Ten minutes of fuzzing per format did not find them (see finding 12).

Fix: build with unwinding, catch panics around the pipeline and exit 1, write errors with `writeln!` and ignore a failed write, and keep both files as tests. Report the two panics to the crates.

### 2. The 256 MiB limit does not bound memory

`MAX_DECODED_BYTES` limits only the final pixel buffer. Decoders allocate much more while working, so the comment in `src/lib.rs` and item 6 in `DECISIONS.md` promise a bound that does not exist. All four files below pass the check.

| File | Size | Peak, omarchy-thumbnail | Peak, vipsthumbnail |
| --- | --- | --- | --- |
| `memory/bm4t-9459.jpg` (4 components, multi-scan) | 165 bytes | 1,627 MiB | 834 MiB |
| `memory/bm3t-9459.jpg` | 146 bytes | 1,285 MiB | 607 MiB |
| `memory/ll_rgb_9400.webp` (lossless) | 38 bytes | 593 MiB | 86 MiB |
| `memory/anim_rgba_8190.webp` (animated) | 94 bytes | 771 MiB | 77 MiB |

The picker runs one process per core, so eight such files on this machine would ask for about 13 GB at once. For context, vipsthumbnail is not well bounded either: it used over 4 GB on the 7x5000 PNG earlier today.

Fix: limit pixels by the worst measured cost per format (about 19 bytes per pixel for multi-scan JPEG, 12 for WebP), so the peak stays under a stated figure, and correct the comment and `DECISIONS.md`.

## Should fix

### 3. The whole input is read before any check

`read_input` reads up to 512 MiB into memory before looking at the size or the format, although `fs::metadata` already returned the length. The JPEG decoder then copies the buffer again.

- A 600 MiB sparse file named `.png`: refused, but only after a 515 MiB peak.
- A JPEG padded with zeros to 100 MiB: 215 MiB peak, against 25 MiB unpadded.

Fix: reject on `metadata.len()` first, lower `MAX_INPUT_BYTES` to what a real wallpaper needs, and sniff the format from the first bytes before reading the rest.

### 4. Some EXIF orientations are ignored

The picture comes out sideways with exit 0. Ten samples in `review/repro/orientation/` hold the same picture with orientation 6. Three are right and seven are wrong:

- Right: SHORT-typed tag in JPEG and PNG, and a WebP whose EXIF chunk starts with the TIFF header.
- Wrong: a WebP whose EXIF chunk starts with `Exif\0\0`. libvips writes WebP this way (`w_vips_from_jpeg.webp`).
- Wrong: LONG-typed and BYTE-typed tags in JPEG and PNG.
- Wrong: a JPEG with two EXIF segments. vipsthumbnail uses the first, we use the last.

Fix: strip a leading `Exif\0\0`, read tag 0x0112 with a small parser that accepts SHORT, LONG and BYTE, use the first segment, and add WebP and PNG orientation tests.

### 5. Valid-enough files in the five formats are refused

The Rust decoders are stricter than the C ones. vipsthumbnail renders each of these (samples in `review/repro/strict/`); we exit 1:

- Arithmetic-coded JPEG (`a-own-arith.jpg`).
- PNG with one wrong chunk checksum (`b-idat-crc.png`).
- GIF with a 0x0 logical screen (`c-screen0.gif`), or with an unknown extension block (`d-unknown-ext.gif`).
- WebP whose header flags EXIF or alpha without that chunk (`a_exif_stale.webp`, `c_alpha_stale.webp`).
- BMP with a 64-byte OS/2 header (review only).

In an eager picker these images silently disappear. None of this is in `DECISIONS.md` under known differences.

Fix: turn on arithmetic decoding in `zune-jpeg`, handle the cheap cases, and document the rest.

### 6. Other formats behind a picker extension are refused

vipsthumbnail detects the format from content, so a TIFF named `.jpg` or an SVG named `.png` got a thumbnail (both confirmed: vips exit 0, ours exit 1). The same holds for AVIF, JPEG XL, ICO and others where vips has the loader (review only). The README scopes this tool to five formats, so this is by design, but it is a regression for such files and `DECISIONS.md` does not list it.

Fix: your call. Either enable the cheap extra decoders in `image` (TIFF, ICO, PNM, TGA, QOI) or document the difference.

### 7. `--size` has no upper bound

- `--size 30000x30000` under a memory cap: `memory allocation of 2700000000 bytes failed`, SIGABRT.
- `--size 65535x65535` asks for 12.9 GB.
- `--size 65501x1`: exit 0, but libjpeg-based readers reject the file. Pillow reports a broken data stream.

The script always passes 1536x864, so this needs a caller mistake, not a hostile image.

Fix: reject sides over 65500 and outputs over a pixel budget, with exit 2.

### 8. Upstream cannot run the swap as it stands

Nothing upstream provides `omarchy-thumbnail`: no package entry and no migration. Without the binary every still conversion exits 127 with stderr discarded, and eager pickers drop the rows. `menu-images-test.sh` also still fails until `patches/menu-images-test.patch` is applied. Both were already known and are noted in `NOTES.md` and `RESULTS.md`.

## Minor

9. **Crop is one pixel off for some orientations.** The crop offset is rounded before the image is turned upright; vips rounds after. With an odd number of excess rows and an orientation that reverses that axis, the thumbnail sits one pixel off: 18.1 dB against vips for a 2400x1601 JPEG with orientation 3, against 39.7 dB for orientation 1 (review only).
10. **Errors name the wrong file.** An output failure is reported with the input path: `omarchy-thumbnail: a.png: No such file or directory` when the output directory is missing (confirmed). Output names over about 243 bytes fail because of the temp suffix (review only). A stale temp file from a killed run with the same PID would block a write until removed.
11. **The limits test cannot fail.** `rejects_oversized_headers_without_decoding` asserts only exit 1. The same 8x8 BMP patched to 9x8 or 2000x2000 also exits 1 (truncated data), so removing the limits would likely leave it green. No test passes a valid `--quality`, and none covers WebP or PNG orientation, grayscale, or a horizontal crop.
12. **Fuzzing was weaker than `RESULTS.md` suggests.**
    - The harness treats any error as fine and checks only the JPEG start and end markers.
    - `scripts/fuzz-seeds.py` re-saves every colour JPEG as 4:2:0, so the 4:4:4 and 4:2:2 paths were barely fuzzed.
    - No WebP seed has an alpha chunk, which is how the WebP abort was missed.
    - `scripts/fuzz.sh` re-executes `"$0"` after a `cd`, so it only works from the project root or by absolute path.
13. **`scripts/bench.py`** runs vips without plug-ins under any unknown tool name, so a typo benchmarks the wrong tool (review only).
14. **Wrong statements in the docs.**
    - `DECISIONS.md` item 6 and the comment on `MAX_DECODED_BYTES` (see finding 2).
    - `RESULTS.md` says the 5120x2880 JPEG "was not in the final run". It was, and it was faster there (245 ms against 277 ms).
    - `DECISIONS.md` lists Pillow 13.0.0 and NumPy 2.5.5, but the documented `python3 -I` commands load 12.1.1 and 2.3.5.
15. **The binary embeds 67 absolute build paths** (`/home/robby/src/...`) in panic messages. Remap the path prefix before shipping.

## Not caused by the swap

- A still that fails gets no failure marker in `omarchy-menu-images`, so it is retried on every picker open. This matters more now, because the new tool fails on more inputs.
- Image conversions have no timeout (already in `NOTES.md`).
- Neither tool syncs the file before the rename, so a power loss can leave a truncated thumbnail that the cache keeps.

## Checked and found fine

- **Memory safety:** no memory-safety bug found. Our crate forbids `unsafe`; the ASan fuzz runs and the reviewers' targeted inputs produced panics and allocation failures only.
- **Crop arithmetic:** all 1,073,741,824 source sizes up to 32768x32768 at 1536x864, in both orientations, plus 160 other target sizes, pass the resizer's bounds check. No valid size is rejected.
- **Output handling:** the temp file is opened with `O_CREAT|O_EXCL` (a planted symlink is not followed) and renamed into place. No partial file after an abort. A write error (file size limit) gives exit 1 and removes the temp file. A full disk could not be tested, because this machine blocks unprivileged mount namespaces.
- **Format variants:** 27 extra files decode and agree with vipsthumbnail, within the known differences: interlaced and 16-bit PNG, 2-bit and 4-bit palettes, lossy WebP with alpha, interlaced and animated GIF, JPEG with restart markers, progressive grayscale, quality 10 and 100, odd sizes, and BMP top-down, 32-bit, 8-bit, RLE and 4-bit. The one exception is 16-bit BMP, where ours matches the source and vipsthumbnail comes out too bright.
- **JPEG scan bomb:** `zune-jpeg` stops at 100 progressive scans.
- **Slowest accepted input measured:** 2.5 s (the 165-byte JPEG), about the same as vipsthumbnail.
- **Dependencies:** `cargo audit` reports no advisories and no warnings. No crate links C.
- **Binary hardening:** position independent, full RELRO, non-executable stack.

## Reproducers

Everything is in `review/repro/`. `review/measure.py` runs one command and prints its exit status, time, and peak memory, with core dumps off:

    python3 -I review/measure.py plte4 target/release/omarchy-thumbnail review/repro/crash/plte4.png /tmp/o.jpg --size 1536x864

Run the files in `review/repro/memory/` only with spare memory or inside a capped scope, for example `systemd-run --user --scope -p MemoryMax=3G -p MemorySwapMax=0 ...`.

## Side effects of the review

- One reviewer probe (`--size 65535x65535`) filled swap before it was stopped. Nothing was killed by the kernel during the review.
- The abort reproductions left `/var/crash/_usr_lib_cargo_bin_coreutils_timeout.1000.crash` (1 MB). It is outside this directory, so it was left alone. It is safe to delete. The older `_usr_bin_python3.14.1000.crash` there is not from this work.
- The reviewers' scratch files under `/tmp/othumb-*` (280 MiB) were removed after the reproducers were copied here.
