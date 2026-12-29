"""Measure peak memory on images just under the size limit, one kind of file at a time.

Usage: python3 -I scripts/memory.py [EXE]
Most files are a valid header with little data behind it, which is what an attacker would send.
The estimate repeats the arithmetic in src/decode.rs and src/webp.rs. Run it in a capped scope:
systemd-run --user --scope -p MemoryMax=3G -p MemorySwapMax=0 python3 -I scripts/memory.py
"""
import io, os, pathlib, struct, subprocess, sys, time, zlib
from PIL import Image

root = pathlib.Path(__file__).resolve().parent.parent
exe = sys.argv[1] if len(sys.argv) > 1 else str(root / "target/release/omarchy-thumbnail")
data = root / "tests/data/refuse"
work = root / "out/memory"
work.mkdir(parents=True, exist_ok=True)
LIMIT = 384 << 20


def forked(work):
    """Run work in a child process and return its exit status and resource usage.

    A child inherits the peak of its parent, so this process must stay small: images are made in
    a child as well.
    """
    pid = os.fork()
    if not pid:
        try:
            work()
            os._exit(0)
        finally:
            os._exit(99)
    _, status, usage = os.wait4(pid, 0)
    return os.waitstatus_to_exitcode(status), usage


def save(mode, fmt, size=(64, 64), **options):
    out = io.BytesIO()
    Image.new(mode, size, 90 if mode == "L" else (90, 140, 200, 128)[:len(mode)]).save(out, fmt, **options)
    return out.getvalue()


def jpeg(side, data):
    data = bytearray(data)
    at = min(i for i in (data.find(bytes([0xFF, m])) for m in (0xC0, 0xC1, 0xC2)) if i > 0)
    data[at + 5:at + 9] = struct.pack(">HH", side, side)
    return bytes(data)


def png(side, color, depth, interlaced):
    chunk = lambda name, data: struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))
    channels = {0: 1, 2: 3, 4: 2, 6: 4}[color]
    packer = zlib.compressobj(1)
    row = bytes(1 + side * channels * depth // 8)
    body = b"".join(packer.compress(row) for _ in range(side if not interlaced else side // 8)) + packer.flush()
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", side, side, depth, color, 0, 0, interlaced)) + chunk(b"IDAT", body) + chunk(b"IEND", b"")


def gif(side):
    data = bytearray(save("L", "GIF", (side, 8)))
    at = data.index(b"\x2C\0\0\0\0" + struct.pack("<HH", side, 8))
    data[6:10] = data[at + 5:at + 9] = struct.pack("<HH", side, side)
    return bytes(data)


def bmp_rle(side):
    head = struct.pack("<IiiHHIIiiII", 40, side, side, 1, 8, 1, 0, 0, 0, 256, 0)
    pixels = bytes([255, 90]) * 64 + b"\0\1"
    offset = 14 + 40 + 1024
    return struct.pack("<2sIHHI", b"BM", offset + len(pixels), 0, 0, offset) + head + bytes(1024) + pixels


def riff(*chunks):
    body = b"WEBP" + b"".join(n + struct.pack("<I", len(d)) + d + b"\0" * (len(d) & 1) for n, d in chunks)
    return b"RIFF" + struct.pack("<I", len(body)) + body


def lossless(side):
    # One prefix-code group, all codes trivial, so every pixel costs no data at all.
    seed = (data / "too-large-lossless.webp").read_bytes()
    size = struct.unpack("<I", seed[21:25])[0]
    return seed[:21] + struct.pack("<I", size & 0xF0000000 | (side - 1) << 14 | side - 1) + seed[25:]


def animated(side):
    small = save("RGB", "WEBP", quality=50)[12:]
    three = lambda *v: b"".join(struct.pack("<I", x)[:3] for x in v)
    frame = three(0, 0, 63, 63, 100) + b"\0" + small
    return riff((b"VP8X", b"\2\0\0\0" + three(side - 1, side - 1)), (b"ANIM", bytes(6)), (b"ANMF", frame))


multi3, multi4 = ((data / f"too-large-jpeg-{n}-scans.jpg").read_bytes() for n in (3, 4))
baseline = save("RGB", "JPEG", subsampling=0)
prog444, prog420 = (save("RGB", "JPEG", progressive=True, subsampling=s) for s in (0, 2))
# WebP decoders also copy their input, and those for RGB may use 32 MiB of tables.
extra_copies = {"WebP lossy": 2, "WebP lossless": 1, "WebP lossy with alpha": 3, "WebP animated, small frame": 3, "BMP 24-bit": -1}
tables = {"WebP lossless": 32, "WebP lossy with alpha": 32, "WebP animated, small frame": 32}
# Name, bytes per pixel in the estimate, and a function from a side to a file.
kinds = [
    ("JPEG 4:4:4", 3, lambda s: jpeg(s, baseline)),
    ("JPEG progressive 4:4:4", 3 + 3 * 9 / 4, lambda s: jpeg(s, prog444)),
    ("JPEG progressive 4:2:0", 3 + 1.5 * 9 / 4, lambda s: jpeg(s, prog420)),
    ("JPEG progressive gray", 1 + 9 / 4, lambda s: jpeg(s, save("L", "JPEG", progressive=True))),
    ("JPEG progressive CMYK", 3 + 4 * 9 / 4, lambda s: jpeg(s, save("CMYK", "JPEG", progressive=True))),
    ("JPEG 3 separate scans", 3 + 3 * 4, lambda s: jpeg(s, multi3)),
    ("JPEG 4 separate scans", 3 + 4 * 4, lambda s: jpeg(s, multi4)),
    ("PNG RGB", 3, lambda s: png(s, 2, 8, 0)),
    ("PNG 16-bit RGBA interlaced", 3, lambda s: png(s, 6, 16, 1)),
    ("GIF", 3, gif),
    ("BMP RLE", 3, bmp_rle),
    ("BMP 24-bit", 6, lambda s: save("RGB", "BMP", (s, s))),
    ("WebP lossless", 8, lossless),
    ("WebP lossy", 2, lambda s: save("RGB", "WEBP", (s, s), quality=1, method=0)),
    ("WebP lossy with alpha", 12, lambda s: save("RGBA", "WEBP", (s, s), quality=1, method=0)),
    ("WebP animated, small frame", 3, animated),
]
worst = 0
print(f"{'kind':28} {'side':>6} {'MP':>5} {'file':>9} {'estimate':>9} {'peak':>5} MiB   time")
for name, per_pixel, make in kinds:
    fixed = 16 + tables.get(name, 0)
    side = int(((LIMIT - (fixed + 1 << 20)) / per_pixel) ** 0.5) // 16 * 16
    side = min(side, 13000 if name == "WebP lossy" else 11312)
    path = work / "image"
    status, _ = forked(lambda: path.write_bytes(make(side)))
    assert status == 0, name
    size = path.stat().st_size
    started = time.perf_counter()
    status, usage = forked(lambda: os.execv(exe, [exe, str(path), str(work / "o.jpg"), "--size", "1536x864"]))
    took = time.perf_counter() - started
    estimate = (side * side * per_pixel + size * (1 + extra_copies.get(name, 0))) / 2**20 + fixed
    # The resizer comes on top: at most 3 bytes * sqrt(source pixels * thumbnail pixels).
    resizer = 3 * (side * side * 1536 * 864) ** 0.5 / 2**20
    peak = usage.ru_maxrss / 1024
    worst = max(worst, peak)
    note = (f"  exit {status}" if status else "") + ("" if peak <= estimate + resizer else "  OVER THE ESTIMATE")
    print(f"{name:28} {side:6} {side * side / 1e6:5.0f} {size:9} {estimate:9.0f} {peak:5.0f}       {took:4.1f} s{note}", flush=True)
path.unlink()
print(f"highest peak {worst:.0f} MiB")
