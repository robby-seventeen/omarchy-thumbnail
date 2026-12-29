"""Build corpus/bench (mixed real-world sizes) and corpus/edge (behavior probes).

Everything derives from images in the upstream checkout, so it is reproducible.
Usage: python3 -I scripts/make-corpus.py UPSTREAM OUT
"""
import pathlib, shutil, sys
import numpy as np
from PIL import Image, ImageCms, ImageDraw

up, out = map(pathlib.Path, sys.argv[1:])
bench, edge = out / "bench", out / "edge"
for d in (bench, edge):
    d.mkdir(parents=True, exist_ok=True)

previews = sorted(up.glob("themes/*/preview.png"))[:14]
rgb_png = sorted(up.glob("icons/*/preview.png")) + [up / "default/plymouth/shutdown.png"]
scenes = sorted(up.glob("default/games/vibes/*/scenes/*.webp"))
shots = sorted(up.glob("manual/images/*.webp"))
shots = [s for s in shots if Image.open(s).width >= 1600][:8]

for p in previews:
    shutil.copy(p, bench / f"png-{p.parent.name}.png")
for p in rgb_png:
    shutil.copy(p, bench / f"png-{p.parent.name}-{p.stem}.png")
for p in scenes[:6] + shots:
    shutil.copy(p, bench / f"webp-{p.stem}.webp")

rng = np.random.default_rng(1)


def photo(src, size):
    """Upscaled art plus grain, so JPEG entropy is closer to a camera file."""
    im = Image.open(src).convert("RGB").resize(size, Image.LANCZOS)
    a = np.asarray(im).astype(np.int16) + rng.normal(0, 4, (size[1], size[0], 1)).astype(np.int16)
    return Image.fromarray(a.clip(0, 255).astype(np.uint8))


sizes = [(1920, 1080), (2560, 1440), (3840, 2160), (5120, 2880), (6000, 4000), (2160, 3840), (3440, 1440)]
for i in range(14):
    w, h = sizes[i % 7]
    photo(scenes[i % len(scenes)], (w, h)).save(
        bench / f"jpeg-{i:02}-{w}x{h}.jpg", quality=[92, 85][i // 7], progressive=i % 4 == 3)
for i, (w, h) in enumerate([(1920, 1080), (2560, 1440), (3840, 2160)] * 2):
    photo(scenes[-1 - i], (w, h)).save(bench / f"bmp-{i}-{w}x{h}.bmp")
    Image.open(previews[i]).convert("RGB").resize((w, h)).quantize(256).save(bench / f"gif-{i}-{w}x{h}.gif")
for i, (w, h) in enumerate([(3840, 2160), (2560, 1440)]):
    photo(scenes[i], (w, h)).save(bench / f"webp-photo-{i}-{w}x{h}.webp", quality=85)
photo(scenes[2], (2560, 1440)).save(bench / "webp-lossless-2560x1440.webp", lossless=True, method=2)
photo(scenes[3], (3840, 2160)).save(bench / "png-photo-3840x2160.png", compress_level=6)

# Edge set. A chart with distinct corners exposes crop offset and orientation.
def chart(w, h):
    y, x = np.mgrid[0:h, 0:w]
    a = np.stack([x * 255 // max(w - 1, 1), y * 255 // max(h - 1, 1), (x // 16 + y // 16) % 2 * 200], -1)
    im = Image.fromarray(a.astype(np.uint8))
    ImageDraw.Draw(im).rectangle([0, 0, w // 5, h // 5], fill=(255, 0, 0))
    return im


for w, h in [(100, 80), (1000, 1000), (1535, 863), (1537, 865), (1536, 864), (2001, 1501), (3000, 500), (500, 3000), (1, 1)]:
    chart(w, h).save(edge / f"size-{w}x{h}.png")
# vipsthumbnail exhausts memory on this one, so it stays out of the comparison.
(out / "hostile").mkdir(exist_ok=True)
chart(7, 5000).save(out / "hostile" / "size-7x5000.png")
c = chart(2400, 1600)
for o in range(1, 9):
    ex = Image.Exif(); ex[0x0112] = o
    c.save(edge / f"exif-{o}.jpg", quality=95, exif=ex)
ex = Image.Exif(); ex[0x0112] = 6
c.save(edge / "exif-6.png", exif=ex)
c.save(edge / "exif-6.webp", exif=ex, quality=95)
rgba = c.convert("RGBA")
rgba.putalpha(Image.linear_gradient("L").resize(c.size))
rgba.save(edge / "alpha.png"); rgba.save(edge / "alpha.webp", lossless=True)
p = c.quantize(255); p.info["transparency"] = 0
p.save(edge / "alpha-palette.png", transparency=0); p.save(edge / "alpha.gif", transparency=0)
c.convert("L").save(edge / "gray.jpg", quality=95); c.convert("L").save(edge / "gray.png"); c.convert("LA").save(edge / "gray-alpha.png")
c.convert("1").save(edge / "onebit.png"); c.convert("1").save(edge / "onebit.bmp"); c.quantize(256).save(edge / "palette.bmp")
c.convert("CMYK").save(edge / "cmyk.jpg", quality=95)
Image.fromarray((np.asarray(c.convert("L")).astype(np.uint16) * 257)).save(edge / "gray16.png")
frames = [c, c.transpose(Image.ROTATE_180)]
frames[0].save(edge / "anim.gif", save_all=True, append_images=frames[1:], duration=100)
frames[0].save(edge / "anim.webp", save_all=True, append_images=frames[1:], duration=100, lossless=True)
c.save(edge / "wrong-extension.png", format="JPEG", quality=95)
for sub in (0, 1, 2):
    c.save(edge / f"subsampling-{sub}.jpg", quality=95, subsampling=sub)
c.save(edge / "progressive.jpg", quality=95, progressive=True)

# A deliberately wide-gamut profile (Adobe RGB primaries, gamma 2.2) built from raw tags.
def icc():
    import struct
    s15 = lambda v: struct.pack(">i", round(v * 65536))
    xyz = lambda *v: b"XYZ \0\0\0\0" + b"".join(map(s15, v))
    curve = b"curv\0\0\0\0" + struct.pack(">IH", 1, round(2.19921875 * 256)) + b"\0\0"
    text = b"desc\0\0\0\0" + struct.pack(">I", 5) + b"wide\0" + b"\0" * 78
    text += b"\0" * (-len(text) % 4)
    tags = [(b"desc", text), (b"cprt", b"text\0\0\0\0none\0\0\0\0"), (b"wtpt", xyz(0.9642, 1, 0.8249)),
            (b"rXYZ", xyz(0.60974, 0.31111, 0.01947)), (b"gXYZ", xyz(0.20528, 0.62567, 0.06087)),
            (b"bXYZ", xyz(0.14919, 0.06322, 0.74457)), (b"rTRC", curve), (b"gTRC", curve), (b"bTRC", curve)]
    off, table, data = 128 + 4 + 12 * len(tags), struct.pack(">I", len(tags)), b""
    for sig, d in tags:
        table += sig + struct.pack(">II", off + len(data), len(d)); data += d
    head = struct.pack(">I4sI4s4s4s", off + len(data), b"\0" * 4, 0x02100000, b"mntr", b"RGB ", b"XYZ ")
    head += b"\0" * 12 + b"acsp" + b"\0" * 28 + s15(0.9642) + s15(1) + s15(0.8249)
    return head.ljust(128, b"\0") + table + data


prof = icc()
ImageCms.getOpenProfile(__import__("io").BytesIO(prof))
c.save(edge / "icc-wide.jpg", quality=95, icc_profile=prof)
c.save(edge / "icc-wide.png", icc_profile=prof)
c.save(edge / "icc-wide.webp", icc_profile=prof, lossless=True)
print(len(list(bench.iterdir())), "bench,", len(list(edge.iterdir())), "edge")
