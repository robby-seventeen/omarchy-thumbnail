# Decisions

## Tools

Everything is installed in `.tools/` with `RUSTUP_HOME` and `CARGO_HOME` set there by `env.sh`. No shell profile was edited.

| Tool | Version | Used for |
| --- | --- | --- |
| rustup | 1.29.4 | toolchains |
| rustc, cargo (stable) | 1.101.0 (4fe83d837 2026-12-22) | everything except fuzzing |
| clippy | 0.1.101 (4fe83d837d 2026-12-22) | lint |
| rustfmt | 1.12.0-stable (4fe83d837d 2026-12-22) | format |
| rustc (`nightly-2026-12-27`, pinned) | 1.103.0-nightly (087137af9 2026-12-26) | fuzzing only |
| cargo-fuzz | 0.13.2 | fuzzing |
| cargo-audit | 0.23.0 | advisories |
| vipsthumbnail | 8.18.0 (Ubuntu libvips-tools 8.18.0-1build1), with libwebp 1.5.0 | baseline |
| vipsthumbnail on Omarchy | 8.18.7 (Arch libvips 8.18.7-2), with libwebp 1.6.0 | second comparison, on a real Omarchy machine |
| ImageMagick library | 7.1.2.18 (Ubuntu) | BMP support in vips |
| Python, Pillow, NumPy | 3.14.4, 12.1.1, 2.3.5 (already on the system, as `python3 -I` loads them) | scripts |

The 20 Ubuntu packages were checked with `scripts/verify-debs.py`: the Ubuntu archive keyring verifies each InRelease signature, which covers the Packages index, which covers each .deb hash. They were unpacked with `dpkg -x`, not installed. The rustup installer matched the SHA-256 published beside it.

Crate versions are pinned in `Cargo.lock`.

## Upstream

1. `upstream/` is a full clone on its default branch `quattro`. The baseline is commit `b5d1950127473cde12f31cb4c0465921176c7a4b`.
2. The swap is on local branch `omarchy-thumbnail`. It changes `bin/omarchy-menu-images` to call `omarchy-thumbnail`, updates the stale comment beside it, replaces `libvips` with `omarchy-thumbnail` in `install/omarchy-base.packages`, and adds `migrations/1798555716.sh`. The tool ships as the `omarchy-thumbnail` package: `packaging/PKGBUILD` is modeled on `omarchy-wallpaper-clean`, built from tag `v0.1.0` of `robby-seventeen/omarchy-thumbnail` under MIT, with a matching recipe and conditional depends in `omarchy-pkgs`. The migration installs the package, drops thumbnails cached by libvips, and rebuilds the pickers' rows and thumbnails. `libvips` leaves the base package list but stays on existing machines, because cloud images list it as a developer runtime.
3. Permission to edit upstream tests was granted later; the branch now updates the two fake commands in `test/shell.d/menu-images-test.sh`, and `patches/menu-images-test.patch` is the same edit.

## Design

4. Each decoder crate is called directly: `zune-jpeg`, `png`, `gif`, `image-webp`, and only the BMP decoder of `image`. The common interface of `image` hides what is needed here: the memory a decoder will use, the rows it decoded before an error, and its strictness settings. All of them are pure Rust, and no dependency links C. The binary links the system libc, libm, and libgcc, as Rust programs normally do.
5. `forbid(unsafe_code)` covers this crate. Some dependencies use `unsafe` internally, mostly for SIMD, and `rustix` for system calls.
6. Limits, all checked before pixels are decoded: 256 MiB input file, 32768 pixels per side, and 384 MiB of memory for the input, the decoder's buffers, and the pixels together. The memory is worked out from the header, with a cost per pixel that was measured for each kind of file. The largest images that fit:

   | Kind | Megapixels |
   | --- | --- |
   | JPEG, PNG, GIF, BMP | 128 (uncompressed BMP: 64) |
   | Progressive JPEG | 60, or 39 with full color resolution |
   | JPEG with one scan per color | 26, or 42 with 4:2:0 color |
   | WebP, lossy | 192 |
   | WebP, lossless | 44 |
   | WebP, lossy with transparency | 29 |

   An 8K image has 33, so it fits in all but two of these rows. The size of the file counts as well, for a WebP up to four times, because its decoder makes copies. The highest peak at 1536x864 over all kinds is 403 MiB (`scripts/memory.py`). The resizer and the output file come on top of the 384 MiB: at 4096x4096 they add up to 190 MiB, and the highest peak measured there is 552 MiB (an 11328x11328 PNG), under the 640 MiB address-space limit in item 8.
7. A JPEG or GIF may take 10 seconds of processor time, as long as the script gives a video. Without this, a JPEG of 12 KB kept the decoder busy for 20 seconds, because it can ask for a hundred passes over every pixel, and a GIF of repeated clear codes took 1.8 seconds per megabyte. Both stop with exit 1 and the message `image takes too long to decode`. Large grainy JPEGs at the size limit took 1 second at most.
8. The kernel enforces two more limits, for a decoder that takes more than its header suggested. Over 640 MiB of address space an allocation fails, which aborts the process. After 20 seconds of processor time it is killed. The process is marked as not dumpable, so an abort leaves no core dump and does not alert Omarchy's crash watcher. A decoder that panics is caught, and the tool exits 1.
9. The JPEG is built in memory, written to `OUT.<pid>.jpg`, then renamed. That name matches the pattern the script already sweeps, so a leftover from SIGKILL gets cleaned up. There is no fsync, because the output is a cache.
10. Transparency is flattened before scaling, which gives the same result as vips and scales three channels, not four.
11. ICC profiles are ignored, as vips does here.
12. The release profile trims build paths, so the binary does not name the directory it was built in.

## Following vips

These rules were found by comparing outputs. Breaking any of them shifts or changes the picture.

13. The scaled size is rounded, and the crop starts at a whole pixel of the upright image. Chroma is averaged as libjpeg does. From quality 90 on, the thumbnail keeps full color resolution.
14. vips lets libwebp shrink WebP images, and libwebp works differently from vips. It scales the color planes before converting to RGB, averages areas, stretches the whole image to the rounded size, and enlarges a color plane from the center of its first sample to the center of its last. Below three quarters of the original size it also skips the loop filter, the step that smooths block edges.
15. `vendor/image-webp` is the published crate 0.2.5 plus `vendor/image-webp.patch`, about 30 lines that change two things:
    - The loop filter is optional. With it always on, the 55 lossy test images that shrink enough took 202 ms of processor time instead of 123, and every thumbnail was further from vips.
    - The tables for decoding a lossless image, or the transparency of a lossy one, may take 32 MiB. Without this, a file of 4 MB for a single pixel took 630. The 36 lossless images tried here need at most 0.4.

    `scripts/check-vendor.sh` checks that the copy has no other changes. It can go once the crate offers both, and `vendor/image-webp.patch` is ready to offer upstream. Rejected: `zenwebp` (AGPL), an own VP8 decoder (too much code for one switch), and rewriting the image data so that the filter has no effect (fragile).
16. The WebP container is read here (`src/webp.rs`), and the crate only gets the one image it needs. Its own container code refuses files that vips renders, and panics on some broken animations.
17. The headers of JPEG and PNG files are read here too (`shorten_header` in `src/decode.rs`). The decoders refuse a picture for damage in its metadata, and vips does not. So they only get the parts that the pixels depend on. The JPEG decoder is also told to keep no metadata (`jpeg_set_max_metadata_size(0)`), because ICC and Extended XMP between scans can hold 16 MiB each.
18. EXIF orientation is read here as well. Files in the wild store it as BYTE, SHORT, or LONG, with or without an `Exif` prefix in WebP, and vips takes all of these. In a JPEG with two EXIF segments the first one counts.
19. A GIF with a screen of 0x0, over 2048 pixels, or the size of an old monitor is sized by its frame instead.

## Known differences from vipsthumbnail

- CMYK JPEGs come out more saturated, because there is no ink profile conversion.
- vips puts enlarged images half a pixel too far to the right and down. Ours are centered.
- A truncated PNG or GIF keeps the rows that decoded, as in vips. If not even one did, vips writes a black thumbnail and this tool exits 1. If a PNG is damaged in the middle, vips goes on after the damage and this tool stops there.
- Some damaged files give a thumbnail here but not in vips, for example a WebP with a broken chunk after the image, or a GIF with junk between its blocks.
- Some damaged GIFs give a thumbnail in vips but not here: those without any color table, with a control block of the wrong length, or with an unknown version number.
- A few rare kinds of JPEG are refused: with two color components, with the same ID for several components, or with color at a third of the resolution.
- 16-bit BMP matches the source here. vips makes it too bright.
- In a 32-bit BMP with the basic header, the fourth byte of a pixel is ignored, as browsers do. vips takes it for transparency.
- BMP files with a 64-byte OS/2 header are refused.
- A PNG whose EXIF data starts with `Exif`, which the PNG standard does not allow, is turned upright here but not in vips.
- Images over the limits in items 6 and 7 are refused.
- Other formats are refused. vips goes by content, so a TIFF or SVG named `.jpg` or `.png` used to work.
