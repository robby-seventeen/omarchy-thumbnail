"""Make the images in tests/data and record what vipsthumbnail does with them.

Usage: python3 -I scripts/test-data.py [--seeds]
Every image shows the same small picture in another encoding or with something odd in its
container. A few files were made by hand and are not touched: see tests/data/README.md.
With --seeds, it writes the same set in a smaller size to fuzz/seeds, and copies the others there.
"""
import io, os, pathlib, shutil, struct, subprocess, sys, zlib
from PIL import Image, ImageDraw

root = pathlib.Path(__file__).resolve().parent.parent
data = root / "tests/data"
seeds = sys.argv[1:] == ["--seeds"]
W, H = (48, 36) if seeds else (200, 150)

picture = Image.new("RGB", (200, 150))
picture.putdata([(60 + x * 130 // 200, 50 + y, 170 - x * 120 // 200) for y in range(150) for x in range(200)])
draw = ImageDraw.Draw(picture)
draw.rectangle((12, 24, 70, 60), fill=(220, 40, 30))
draw.ellipse((120, 70, 185, 130), fill=(30, 60, 210))
draw.polygon([(20, 135), (60, 80), (95, 135)], fill=(240, 220, 60))
draw.line((100, 20, 190, 50), fill=(250, 250, 250), width=5)
gradient = Image.linear_gradient("L").resize((200, 150))
alpha = gradient.copy()
ImageDraw.Draw(alpha).rectangle((90, 30, 130, 110), fill=0)
picture, gradient, alpha = (image.resize((W, H)) for image in (picture, gradient, alpha))
see_through = picture.copy()
see_through.putalpha(alpha)
gray = picture.convert("L")
indexed = picture.quantize(16)


def save(directory, name, content):
    if seeds:
        directory = root / "fuzz/seeds" / name.split("-")[0]
        directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_bytes(content)


def render(name, content):
    save(data / "render", name, content)


def refuse(name, content):
    save(data / "refuse", name, content)


def encode(image, kind, **options):
    out = io.BytesIO()
    image.save(out, kind, **options)
    return out.getvalue()


def rows(image, height=H):
    raw = image.tobytes()
    size = len(raw) // height
    return [raw[y * size:][:size] for y in range(height)]


def orientation(value, kind="SHORT"):
    number, code = {"BYTE": (1, "<B3x"), "SHORT": (3, "<H2x"), "LONG": (4, "<I")}[kind]
    return b"II*\0" + struct.pack("<IHHHI", 8, 1, 0x0112, number, 1) + struct.pack(code, value) + bytes(4)


# JPEG
jpeg = encode(picture, "JPEG", quality=90)
render("jpeg-plain.jpg", jpeg)
render("jpeg-444.jpg", encode(picture, "JPEG", quality=90, subsampling=0))
render("jpeg-422.jpg", encode(picture, "JPEG", quality=90, subsampling=1))
render("jpeg-progressive.jpg", encode(picture, "JPEG", quality=90, progressive=True))
render("jpeg-restart-markers.jpg", encode(picture, "JPEG", quality=90, restart_marker_blocks=4))
render("jpeg-gray.jpg", encode(gray, "JPEG", quality=90))


def with_exif(*tags):
    segments = [b"Exif\0\0" + tag for tag in tags]
    return jpeg[:2] + b"".join(b"\xff\xe1" + struct.pack(">H", len(s) + 2) + s for s in segments) + jpeg[2:]


for kind in ("BYTE", "SHORT", "LONG"):
    render(f"jpeg-exif-{kind.lower()}.jpg", with_exif(orientation(6, kind)))
render("jpeg-exif-1-then-6.jpg", with_exif(orientation(1), orientation(6)))
render("jpeg-exif-6-then-1.jpg", with_exif(orientation(6), orientation(1)))


def segment(marker, content):
    return bytes([0xFF, marker]) + struct.pack(">H", len(content) + 2) + content


# Too short for Adobe colors, an extension of XMP, and an ICC profile, with junk in between.
bad = segment(0xEE, b"Adobe\0d") + b"junk\xff\0" + segment(0xE1, b"http://ns.adobe.com/xmp/extension/\0short")
bad += b"\xff\xff\xff" + segment(0xE2, b"ICC_PROFILE\0\x09") + segment(0xED, b"Photoshop 3.0\0008BIM")
render("jpeg-bad-metadata.jpg", jpeg[:2] + bad + jpeg[2:])
# The JFIF and Adobe segments are what tells YCbCr from RGB in these.
jfif_ids, rgb_ids = b"\1\2\3", b"RGB"


def rename_components(content, old, new):
    frame, scan = content.index(b"\xff\xc0") + 10, content.index(b"\xff\xda") + 5
    content = bytearray(content)
    for at, a, b in [*zip(range(frame, frame + 9, 3), old, new), *zip(range(scan, scan + 6, 2), old, new)]:
        assert content[at] == a
        content[at] = b
    return bytes(content)


render("jpeg-jfif-with-rgb-ids.jpg", rename_components(jpeg, jfif_ids, rgb_ids))
render("jpeg-adobe-rgb.jpg", rename_components(encode(picture, "JPEG", quality=90, keep_rgb=True), rgb_ids, jfif_ids))


# PNG
def chunk(name, content, valid=True):
    checksum = zlib.crc32(name + content) ^ (0 if valid else 0x5A5A5A5A)
    return struct.pack(">I", len(content)) + name + content + struct.pack(">I", checksum)


def png(lines, color, depth=8, interlaced=0, extra=(), valid=True):
    header = struct.pack(">IIBBBBB", W, H, depth, color, 0, 0, interlaced)
    body = zlib.compress(b"".join(b"\0" + line for line in lines), 9)
    chunks = [(b"IHDR", header), *extra, (b"IDAT", body), (b"IEND", b"")]
    return b"\x89PNG\r\n\x1a\n" + b"".join(chunk(name, content, valid) for name, content in chunks)


def adam7(image):
    size = len(image.getbands())
    lines = rows(image)
    for x0, y0, dx, dy in ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2)):
        for line in lines[y0::dy]:
            yield b"".join(line[x * size:][:size] for x in range(x0, W, dx))


palette = (b"PLTE", bytes(indexed.getpalette()[:48]))
render("png-plain.png", png(rows(picture), 2))
render("png-gray.png", png(rows(gray), 0))
render("png-gray-alpha.png", png(rows(see_through.convert("LA")), 4))
render("png-gray-clear-value.png", png(rows(gray), 0, extra=[(b"tRNS", bytes([0, gray.getpixel((W // 5, H // 4))]))]))
render("png-rgba.png", png(rows(see_through), 6))
render("png-1bit.png", png(rows(picture.convert("1")), 0, depth=1))
render("png-16bit.png", png([b"".join(bytes((v, 99)) for v in line) for line in rows(picture)], 2, depth=16))
render("png-palette.png", png(rows(indexed), 3, extra=[palette]))
render("png-palette-alpha.png", png(rows(indexed), 3, extra=[palette, (b"tRNS", bytes([0, 128, 255, 40]))]))
render("png-interlaced.png", png(adam7(picture), 2, interlaced=1))
render("png-interlaced-alpha.png", png(adam7(see_through), 6, interlaced=1))
render("png-animated.png", encode(picture, "PNG", save_all=True, append_images=[picture.rotate(180)]))
render("png-bad-checksums.png", png(rows(indexed), 3, extra=[palette], valid=False))
render("png-exif-short.png", png(rows(picture), 2, extra=[(b"eXIf", orientation(6))]))
render("png-enlarged.png", encode(picture.resize((61, 47)), "PNG"))
render("png-exif-long.png", png(rows(picture), 2, extra=[(b"eXIf", orientation(6, "LONG"))]))
bad = [(b"iCCP", b"junk"), (b"cICP", b"\1"), (b"tEXt", b""), (b"gAMA", b"\0"), (b"acTL", struct.pack(">II", 2, 0))]
bad.append((b"fcTL", struct.pack(">IIIIIHHBB", 7, 9999, 9999, 9, 9, 1, 10, 0, 0)))
render("png-bad-metadata.png", png(rows(picture), 2, extra=bad))
refuse("png-no-data.png", png([], 2)[:41])

# GIF
gif = encode(indexed, "GIF", interlace=0)
image_at = gif.index(b"\x2c\0\0\0\0" + struct.pack("<HH", W, H))
render("gif-plain.gif", gif)
render("gif-interlaced.gif", encode(indexed, "GIF", interlace=1))
render("gif-transparent.gif", encode(indexed, "GIF", transparency=2))
render("gif-animated.gif", encode(indexed, "GIF", save_all=True, append_images=[picture.rotate(180).quantize(16)]))
render("gif-unknown-extension.gif", gif[:image_at] + b"\x21\x99\x03abc\0" + gif[image_at:])
for name, size in {"0x0": (0, 0), "300x0": (300, 0), "of-a-monitor": (640, 480), "huge": (3000, 2000), "larger": (300, 220), "smaller": (100, 50)}.items():
    render(f"gif-screen-{name}.gif", gif[:6] + struct.pack("<HH", *size) + gif[10:])
refuse("gif-no-image.gif", gif[:image_at])
refuse("gif-empty-image.gif", gif[:image_at + 5] + bytes(4) + gif[image_at + 9:])
refuse("gif-garbage.gif", gif[:image_at + 11] + b"\xff" * 8 + b"\0\x3b")

# BMP
half = picture.resize((W // 2, H // 2))
half_indexed = indexed.resize(half.size)
bmp = encode(half, "BMP")
bmp_palette = encode(half_indexed, "BMP")
render("bmp-24bit.bmp", bmp)
render("bmp-32bit.bmp", encode(half.convert("RGBA"), "BMP"))
render("bmp-1bit.bmp", encode(half.convert("1"), "BMP"))
render("bmp-palette.bmp", bmp_palette)
upside_down = encode(half.transpose(Image.Transpose.FLIP_TOP_BOTTOM), "BMP")
render("bmp-top-down.bmp", upside_down[:22] + struct.pack("<i", -half.height) + upside_down[26:])
runs = b"".join(b"".join(bytes((1, value)) for value in row) + b"\0\0" for row in rows(half_indexed, half.height)[::-1])
start = struct.unpack("<I", bmp_palette[10:14])[0]
render("bmp-rle.bmp", bmp_palette[:30] + struct.pack("<II", 1, len(runs) + 2) + bmp_palette[38:start] + runs + b"\0\1")
refuse("bmp-half.bmp", bmp[:len(bmp) // 2])


# WebP
def riff(*chunks):
    body = b"WEBP" + b"".join(n + struct.pack("<I", len(c)) + c + bytes(len(c) % 2) for n, c in chunks)
    return b"RIFF" + struct.pack("<I", len(body)) + body


def webp_chunks(image, **options):
    content = encode(image, "WEBP", **options)
    at, found = 12, {}
    while at < len(content):
        name, size = struct.unpack("<4sI", content[at:at + 8])
        found[name] = (name, content[at + 8:][:size])
        at += 8 + size + size % 2
    return found


def small(*values):
    return b"".join(struct.pack("<I", value)[:3] for value in values)


def extended(flags, width=W, height=H):
    return b"VP8X", bytes([flags, 0, 0, 0]) + small(width - 1, height - 1)


def frame(x, y, width, height, *chunks):
    return b"ANMF", small(x // 2, y // 2, width - 1, height - 1, 100) + b"\0" + riff(*chunks)[12:]


ANIMATION, EXIF, ALPHA = 2, 8, 16
lossy = webp_chunks(picture, quality=90)[b"VP8 "]
lossless = webp_chunks(picture, lossless=True)[b"VP8L"]
clear_lossless = webp_chunks(see_through, lossless=True, exact=True)[b"VP8L"]
clear = webp_chunks(see_through, quality=90)
clear_lossy = (clear[b"ALPH"], clear[b"VP8 "])
exif = (b"EXIF", orientation(6))
animation = (b"ANIM", b"\0\xff\0\xff\0\0")
render("webp-lossy.webp", riff(lossy))
render("webp-lossy-odd-size.webp", encode(picture.resize((181, 131)), "WEBP", quality=90))
render("webp-lossy-near-size.webp", encode(picture.resize((111, 83)), "WEBP", quality=90))
render("webp-lossy-blocky.webp", encode(picture, "WEBP", quality=5))
render("webp-lossy-blocky-near-size.webp", encode(picture.resize((111, 83)), "WEBP", quality=5))
render("webp-lossy-enlarged.webp", encode(picture.resize((61, 47)), "WEBP", quality=90))
render("webp-lossless.webp", riff(lossless))
render("webp-lossless-alpha.webp", riff(clear_lossless))
render("webp-lossless-alpha-stale-flag.webp", riff(extended(ALPHA), lossless))
# libwebp loses color where little shows through, so this one stays above half.
half_clear = picture.copy()
half_clear.putalpha(gradient.point(lambda value: 128 + value // 2))
render("webp-lossless-alpha-unflagged.webp", riff(extended(0), webp_chunks(half_clear, lossless=True, exact=True)[b"VP8L"]))
render("webp-alpha.webp", riff(extended(ALPHA), *clear_lossy))
render("webp-alpha-stale-flag.webp", riff(extended(ALPHA), lossy))
render("webp-alpha-unflagged.webp", riff(extended(0), *clear_lossy))
render("webp-exif.webp", riff(extended(EXIF), lossy, exif))
render("webp-exif-first.webp", riff(extended(EXIF), exif, lossy))
render("webp-exif-prefix.webp", riff(extended(EXIF), lossy, (b"EXIF", b"Exif\0\0" + exif[1])))
render("webp-exif-stale-flag.webp", riff(extended(EXIF), lossy))
render("webp-exif-unflagged.webp", riff(extended(0), lossy, exif))
render("webp-exif-of-1-gb.webp", riff(extended(EXIF), lossy) + b"EXIF" + struct.pack("<I", 1 << 30))
render("webp-trailing-junk.webp", riff(lossy) + b"junk" * 50)
render("webp-animated.webp", riff(extended(ANIMATION), animation, frame(0, 0, W, H, lossy), frame(0, 0, W, H, *clear_lossy)))
render("webp-animated-lossless.webp", riff(extended(ANIMATION | ALPHA), animation, frame(0, 0, W, H, clear_lossless)))
render("webp-animated-offset.webp", riff(extended(ANIMATION, 400, 300), animation, frame(50, 24, W, H, lossy)))
render("webp-animated-offset-alpha.webp", riff(extended(ANIMATION | ALPHA, 400, 300), animation, frame(50, 24, W, H, *clear_lossy)))
render("webp-animated-alpha-unflagged.webp", riff(extended(ANIMATION, 400, 300), animation, frame(50, 24, W, H, *clear_lossy)))
render("webp-animated-wrong-frame-size.webp", riff(extended(ANIMATION | ALPHA, 400, 300), animation, frame(0, 0, 100, 50, *clear_lossy)))
render("webp-animated-exif.webp", riff(extended(ANIMATION | EXIF), animation, frame(0, 0, W, H, lossy), exif))
refuse("webp-half.webp", riff(lossy)[:600])
refuse("webp-canvas-larger.webp", riff(extended(0, 400, 300), lossy))
refuse("webp-canvas-smaller.webp", riff(extended(0, 100, 50), lossy))
refuse("webp-frame-outside-canvas.webp", riff(extended(ANIMATION, 210, 160), animation, frame(50, 24, W, H, lossy)))
refuse("webp-frame-without-anim.webp", riff(extended(ANIMATION), frame(0, 0, W, H, lossy)))
refuse("webp-frame-without-flag.webp", riff(extended(0), animation, frame(0, 0, W, H, lossy)))


def lowest_first(value):
    return format(value, "08b")[::-1]


# One pixel that uses the last of many groups of 5 codes. The longest word in this code has 10 bits, so the table for it
# has 1024 entries. The decoder has a limit of 32 MiB for all of them.
groups = 40 if seeds else 3400
code = "001010000000001101101101101100001100010010010011100100100000101001110010111001101111011111111"
green, red = ("101" + lowest_first(byte) for byte in ((groups - 1) % 256, (groups - 1) // 256))
bits = "0" * 34 + "1000" + "0" + green + red + "1000" * 3 + code * 5 * groups + "0" * 71
pixel = b"\x2f" + int(bits[::-1], 2).to_bytes(len(bits) // 8 + 1, "little")
refuse("webp-many-code-groups.webp", riff((b"VP8L", pixel)))

if seeds:
    # Not in tests/data, because vips converts CMYK in another way.
    render("jpeg-cmyk.jpg", encode(picture.convert("CMYK"), "JPEG", quality=90))
    kinds = {"jpg": "jpeg", "png": "png", "webp": "webp"}
    for name in ("render/jpeg-arithmetic.jpg", "render/webp-animated-1x1-frame.webp", "refuse/png-palette-of-4-bytes.png",
                 "refuse/too-large-jpeg-3-scans.jpg", "refuse/too-large-lossless.webp"):
        shutil.copy(data / name, root / "fuzz/seeds" / kinds[name.split(".")[1]])
    sys.exit()

refuse("empty.png", b"")
refuse("text.png", b"not an image")

for old in (data / "expected").iterdir():
    old.unlink()
for image in sorted((data / "render").iterdir()):
    target = f"{data}/expected/{image.name}.jpg[Q=82,strip]"
    subprocess.run([root / ".tools/bin/vipsthumbnail", image, "--size", "96x54", "--smartcrop=centre", "--path", target],
                   env=os.environ | {"VIPS_CONCURRENCY": "1"}, check=True)
