# Results

Measured on 2026-12-27 on two machines:

- **Build machine**: VM on an AMD Ryzen 7 6800H, 8 cores, Ubuntu 26.04, vipsthumbnail 8.18.0.
- **Omarchy machine**: Omarchy 4, 4 cores, with its own vipsthumbnail 8.18.7. Nothing was installed there.

The GIF deadline, the JPEG metadata cap and their tests were added on 2026-12-29 after the third review; the measurements below are from 2026-12-27. The Omarchy machine run was repeated on 2026-12-29 with the same results (102 images, 78 samples, 19 refusals, no crash records).

## Speed

One process at a time, mean over the images. Cells are wall ms / CPU ms / peak MiB.

62 mixed images on the build machine, median of 3 runs (`scripts/bench.py`):

| Format | Images | vips | vips, plug-ins off | omarchy-thumbnail |
| --- | --- | --- | --- | --- |
| BMP | 6 | 185 / 187 / 137 | fails | 56 / 56 / 51 |
| GIF | 6 | 88 / 90 / 88 | 78 / 80 / 80 | 48 / 48 / 41 |
| JPEG | 14 | 111 / 114 / 142 | 104 / 106 / 132 | 87 / 87 / 148 |
| PNG | 19 | 78 / 80 / 53 | 69 / 71 / 46 | 43 / 43 / 41 |
| WebP | 17 | 83 / 94 / 57 | 73 / 85 / 50 | 65 / 65 / 37 |
| All | 62 | 98 / 103 / 142 | 80 / 85 / 132 (6 fail) | 61 / 61 / 148 |

Omarchy installs ImageMagick, so "vips" with plug-ins is the fair comparison. The JPEG, GIF, and BMP files in this set were made from Omarchy art, most of them with grain added to come closer to photos (`scripts/make-corpus.py`).

Real theme images only, two runs each (the median on the build machine, the faster one on the Omarchy machine):

| Machine | Format | Images | vips | omarchy-thumbnail |
| --- | --- | --- | --- | --- |
| Build | JPEG | 16 | 102 / 103 / 97 | 75 / 75 / 82 |
| Build | PNG | 24 | 67 / 69 / 47 | 37 / 37 / 25 |
| Build | WebP, lossless | 33 | 111 / 113 / 111 | 91 / 91 / 129 |
| Build | WebP, lossy | 53 | 114 / 144 / 62 | 124 / 123 / 44 |
| Omarchy | JPEG | 16 | 206 / 198 / 92 | 174 / 170 / 82 |
| Omarchy | WebP | 86 | 221 / 239 / 106 | 235 / 229 / 129 |
| Omarchy | All | 102 | 219 / 233 / 106 | 225 / 220 / 129 |

The real picker script on the Omarchy machine, preparing all 102 theme backgrounds with an empty cache, took 8.5 and 8.3 seconds with vips, and 7.2 and 7.5 with this tool.

### Where it is slower

A single WebP is often slower. On the Omarchy machine 43 of the 102 images, 41 of them WebP, took longer than with vips, 25 by more than 10%.

- **Large lossy WebP**: libwebp uses a second thread, so vips is done sooner for about the same processor time. A grainy 3840x2160 picture took 154 ms against 125 on the build machine. When the picker prepares many images, all cores are busy, and this advantage is gone.
- **Large lossless WebP**: the newer libwebp on Omarchy decodes these faster than `image-webp`. The worst three needed 678 ms of processor time against 337, 417 against 267, and 701 against 476. Most of that is spent inside the crate.

No JPEG, PNG, GIF, or BMP was slower in the mixed set.

## Match

Compared with vips at 1536x864. Size and color mode are the same for every pair.

| Set | Images | Median | Lowest |
| --- | --- | --- | --- |
| Mixed set | 62 | 47.3 dB | 39.5 dB |
| Theme images, build machine | 126 | 47.6 dB | 36.1 dB |
| Theme images, Omarchy machine | 102 | 48.2 dB | 36.1 dB |
| Edge cases | 41 | 44.7 dB | 18.2 dB (CMYK) |

The lowest theme images are full of fine dots and lines, and look the same by eye. The lowest edge cases apart from CMYK are pictures that get enlarged. The thumbnails of the first two sets have 0.965 to 1.020 times the file size. `DECISIONS.md` lists the known differences.

## Memory and time limits

- 16 kinds of file just under the size limit: at most 403 MiB and 0.6 seconds (`scripts/memory.py`).
- 33 kinds of file with up to 240 MiB in one place, such as metadata or image data: at most 363 MiB, and no crash (`review/bulk.py`).
- Hostile JPEGs stop after 10 seconds. vips needed 15 seconds for one of them, and more than 60 for another.
- The limits set by the kernel were checked on a running process, and by making an allocation fail and the time run out. Neither left a file or a crash record.

## Checks

- `cargo test`: 18 pass. `clippy -D warnings` and `cargo fmt --check`: clean. `cargo audit`: no advisories, for the tool (45 crates) and the fuzzers (52).
- 58 deliberate defects were put into the code, one at a time (`review/mutate.py`). The tests noticed all but three. Those three choose a slightly different resampling filter, which only the comparison above shows.
- Omarchy machine: all 78 sample files that must give a thumbnail did, and all 19 that must be refused were. The number of crash records there did not change.
- Upstream `image-picker-test.sh`: passes.
- Upstream `menu-images-test.sh`: fails, unmodified, with `not ok - image menu recovers thumbnails from stranded locks`. Its fakes are named `vipsthumbnail`, so the new command is never faked. With `patches/menu-images-test.patch` applied in a throwaway copy, all 17 checks pass.

## Fuzzing

AddressSanitizer build, one target per format, whole pipeline. It also decodes each thumbnail and checks its size.

| Format | Time | Runs | Result |
| --- | --- | --- | --- |
| JPEG | 602 s | 106,786 | clean |
| PNG | 601 s | 138,517 | clean |
| GIF | 601 s | 67,809 | clean |
| BMP | 602 s | 49,452 | clean |
| WebP | 601 s | 347,975 | clean |

No input took as long as a second.
