# Notes

Ideas that are out of scope for this project.

- A still image that fails gets no failure marker in `omarchy-menu-images`, so it is retried every time the picker opens. Videos get one.
- Image conversions in `omarchy-menu-images` have no script timeout, while video conversions do. The tool stops a JPEG or GIF after 10 seconds of processor time and the kernel stops any other decoder after 20.
- Converting ICC profiles to sRGB would show wide-gamut wallpapers correctly. vipsthumbnail does not do it either as called today.
- `image-webp` could offer planes at a reduced size and a switch for the loop filter. The copy in `vendor/` could then go. Its main branch also has a faster loop filter that is not released yet. `vendor/image-webp.patch` is ready to offer upstream.

The problems found in the decoder crates are all known to their projects, checked on 2026-12-27:

- `png` 0.18.1 panics on a palette whose length is not a multiple of 3. Fixed on the main branch, not released (image-png issue 721).
- `image-webp` 0.2.5 panics when an animation frame is larger than announced (image-webp issue 215, open).
- `image-webp` 0.2.5 sets no limit on the code tables of a lossless image, so 4 MB for one pixel took 630 MiB (image-webp issue 197, pull requests 211 and 213, open). The copy in `vendor/` has a limit.
- `image` 0.25.10 allocates whatever a WebP EXIF chunk claims, up to 4 GiB (image pull request 3135, open).
