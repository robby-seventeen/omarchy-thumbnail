# omarchy-thumbnail

Make a JPEG thumbnail from one still image (JPEG, PNG, GIF, BMP, or WebP).

    omarchy-thumbnail IN OUT --size WxH [--quality 82]

The image is scaled to fill the box, cropped at the center, turned upright from EXIF, and written without metadata. `OUT` is replaced only on success. Exit codes: 0 done, 1 failed, 2 bad arguments.

It is made for untrusted images. All decoders are written in Rust, and an image that would take more than 384 MiB of memory is refused before it is decoded. An 8K image normally fits. A JPEG or GIF that keeps the decoder busy for 10 seconds is refused too. `DECISIONS.md` has the exact limits. `WxH` can be up to 4096x4096.

## Work on it

    source env.sh                  # project-local toolchain in .tools/
    cargo build --release
    cargo test
    cargo clippy --all-targets -- -D warnings
    cargo audit
    scripts/check-vendor.sh        # vendor/image-webp is the published crate plus our patch
    scripts/fuzz.sh 600            # seconds per format

    python3 -I scripts/test-data.py [--seeds]    # rebuild tests/data or fuzz/seeds
    python3 -I scripts/make-corpus.py upstream corpus
    python3 -I scripts/bench.py corpus/bench out/bench.json 3 vips vips-nomod rust
    python3 -I scripts/compare.py corpus/bench
    systemd-run --user --scope -p MemoryMax=3G -p MemorySwapMax=0 python3 -I scripts/memory.py

See `BASELINE.md` for what it replaces, `RESULTS.md` for measurements, `REVIEW.md` for the security review, and `DECISIONS.md` for choices and known differences.

## License

MIT. See `LICENSE`.
