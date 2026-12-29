# Test images

- `render/`: images that vipsthumbnail handles, so this tool must too. The names say what is odd about each.
- `expected/`: what vipsthumbnail 8.18.0 made of each of them at 96x54.
- `refuse/`: files that must end in exit code 1, without a crash and without output. Those named `too-large-*` must be stopped by the limits.

`python3 -I scripts/test-data.py` rebuilds all of it, except the files below. With `--seeds` it writes smaller versions to `fuzz/seeds` instead.

Made by hand:

- `render/jpeg-arithmetic.jpg`: arithmetic coding, which Pillow cannot write.
- `render/webp-exif-by-vips.webp`: written by vips from a rotated JPEG.
- `render/webp-animated-1x1-frame.webp`: made `image-webp` 0.2.5 panic.
- `refuse/png-palette-of-4-bytes.png`: made `png` 0.18.1 panic.
- `refuse/too-large-*`: under 200 bytes each, and up to 1.6 GB of memory before the limits counted decoder memory.
