"""Compare our output with vipsthumbnail's, image by image.

Usage: python3 -I scripts/compare.py CORPUS_DIR
"""
import concurrent.futures, os, pathlib, subprocess, sys
import numpy as np
from PIL import Image

root = pathlib.Path(__file__).resolve().parent.parent
corpus = pathlib.Path(sys.argv[1]).resolve()
out = root / "out" / f"compare-{corpus.name}"
out.mkdir(parents=True, exist_ok=True)


def one(f):
    v, r = out / f"{f.name}.vips.jpg", out / f"{f.name}.rust.jpg"
    for p in (v, r):
        p.unlink(missing_ok=True)
    subprocess.run([root / ".tools/bin/vipsthumbnail", f, "--size", "1536x864", "--smartcrop=centre", "--path", f"{v}[Q=82,strip]"],
                   env=os.environ | {"VIPS_CONCURRENCY": "1"}, capture_output=True)
    p = subprocess.run([root / "target/release/omarchy-thumbnail", f, r, "--size", "1536x864"], capture_output=True, text=True)
    if not v.exists() or not r.exists():
        return f.name, None, f"vips={'ok' if v.exists() else 'FAILED'} rust={'ok' if r.exists() else 'FAILED ' + p.stderr.strip()}"
    a, b = Image.open(v), Image.open(r)
    note = "" if (a.size, a.mode) == (b.size, b.mode) else f"MISMATCH {a.size}{a.mode} vs {b.size}{b.mode}"
    x, y = (np.asarray(i.convert("RGB")).astype(float) for i in (a, b))
    mse = ((x - y) ** 2).mean() if x.shape == y.shape else 1e9
    psnr = 99 if mse == 0 else 10 * np.log10(255 ** 2 / mse)
    shift = "/".join(f"{d:+.1f}" for d in (y - x).mean((0, 1))) if x.shape == y.shape else "-"
    return f.name, psnr, f"mean shift {shift}  bytes {v.stat().st_size}->{r.stat().st_size}  {note}"


with concurrent.futures.ThreadPoolExecutor(4) as ex:
    rows = list(ex.map(one, sorted(corpus.iterdir())))
for name, psnr, note in sorted(rows, key=lambda r: r[1] if r[1] is not None else -1):
    print(f"{'fail' if psnr is None else f'{psnr:.1f}':>5} dB  {name:42} {note}")
