# Current behavior

Source: `upstream/bin/omarchy-menu-images`, function `generate_thumbnail`, line 200, at commit `b5d1950127473cde12f31cb4c0465921176c7a4b` (branch `quattro`).

    env VIPS_CONCURRENCY=1 vipsthumbnail "$image" --size 1536x864 --smartcrop=centre --path "$tmp[Q=82,strip]"

## From reading the script

- Size: 1536x864, filled by a center crop.
- JPEG quality 82, metadata stripped.
- One vips worker thread per process. Parallelism comes from `xargs`: one job per core for eager runs, and 1 or 2 jobs under `nice -n 10 ionice -c 3` for lazy runs.
- The input is picked by file extension: jpg, jpeg, png, gif, bmp, webp. The script does not check that the content matches the extension.
- The output goes to `$thumbnail.$$.jpg`. The script moves it to `$thumbnail` on exit 0 and deletes it on any other exit.
- The script holds a `flock` and closes that descriptor for the converter.
- A still image that fails has no failure marker, so it is retried on the next open. Only videos get `.failed`.
- Image conversions have no timeout. Videos do.
- Videos use `ffmpegthumbnailer` and are out of scope.

## Measured with vipsthumbnail 8.18.0

- Output is always exactly 1536x864. Small sources are enlarged.
- The input format is detected from content, so a misnamed file still works.
- Transparency is flattened onto black.
- EXIF orientation is applied for JPEG, PNG, and WebP.
- Embedded ICC profiles are dropped without converting the pixels, so wide-gamut images look slightly off.
- CMYK is converted through a color profile.
- Animated GIF and WebP use the first frame.
- Grayscale input gives a grayscale JPEG. Color output uses 4:2:0 chroma, and 4:4:4 from quality 90 on.
- The scaled size is rounded to whole pixels, then cropped at a whole-pixel offset.
- Enlarged images sit half a pixel too far to the right and down.
- WebP images are shrunk by libwebp while it decodes them. Below three quarters of the original size, libwebp also skips the filter that smooths block edges.
- BMP is read through the ImageMagick plug-in. Without it, BMP fails.
- A truncated JPEG, PNG, or GIF still gives a partial thumbnail and exit 0. Truncated BMP and WebP fail.
- A 1.5 KB PNG of 7x5000 pixels makes it use over 4 GB of memory. The kernel killed it twice here.

## Upstream tests before any change

- `test/shell.d/menu-images-test.sh`: pass.
- `test/shell.d/image-picker-test.sh`: pass.

`menu-images-test.sh` does not run the real vips. It puts two fake `vipsthumbnail` scripts on `PATH` (lines 45 and 270), and both find the output path by looking for `--path`.
