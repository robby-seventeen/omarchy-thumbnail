"""Files with most of their bytes in one place: how much memory do they take?

Usage: systemd-run --user --scope -p MemoryMax=3G -p MemorySwapMax=0 python3 -I review/bulk.py EXE MIB [KIND...]
"""
import os, pathlib, struct, sys, time, zlib
root = pathlib.Path(__file__).resolve().parent.parent; data = root / "tests/data/render"; w = root / "out/memory"; w.mkdir(exist_ok=True)
exe, mb = sys.argv[1], int(sys.argv[2]); N = mb << 20; f = w / "bulk"
def child(work):
    pid = os.fork()
    if not pid:
        try: work(); os._exit(0)
        except BaseException as e: print("   make failed", repr(e), flush=True); os._exit(98)
    _, s, u = os.wait4(pid, 0); return os.waitstatus_to_exitcode(s), u.ru_maxrss / 1024
def write(*parts):
    with open(f, "wb") as o:
        for p in parts:
            if isinstance(p, int): 
                left = p
                while left > 0: n = min(left, 1 << 20); o.write(noise[:n]); left -= n
            else: o.write(p)
import random
random.seed(1); noise = bytes(random.getrandbits(8) & 0x7f for _ in range(1 << 16)) * 16
le = lambda n: struct.pack("<I", n); be = lambda n: struct.pack(">I", n)
webp = lambda name: (data / name).read_bytes()
def lossy_big():
    d = webp("webp-lossy.webp"); body = d[20:]; write(b"RIFF" + le(12 + len(body) + N) + b"WEBPVP8 " + le(len(body) + N), body, N)
def lossless_big():
    d = webp("webp-lossless.webp"); n = struct.unpack("<I", d[16:20])[0]; body = d[20:20 + n]; write(b"RIFF" + le(12 + len(body) + N) + b"WEBPVP8L" + le(len(body) + N), body, N)
def alpha_big():
    d = webp("webp-alpha.webp"); at = d.index(b"ALPH"); n = struct.unpack("<I", d[at + 4:at + 8])[0]; rest = d[at + 8 + n + n % 2:]
    write(b"RIFF" + le(len(d) - 8 + N), d[8:at], b"ALPH" + le(n + N), d[at + 8:at + 8 + n], N, b"\0" * (n % 2), rest)
def alpha_lossy_big():
    d = webp("webp-alpha.webp"); at = d.index(b"VP8 "); body = d[at + 8:]; write(b"RIFF" + le(len(d) - 8 + N), d[8:at], b"VP8 " + le(len(body) + N), body, N)
def webp_exif():
    d = webp("webp-exif-stale-flag.webp"); write(b"RIFF" + le(len(d) + N), d[8:], b"EXIF" + le(N), N)
def jpeg_segments(marker, prefix, numbered=False):
    def make():
        d = webp("jpeg-plain.jpg")
        with open(f, "wb") as o:
            o.write(d[:2]); left, k = N, 0
            while left > 0:
                k += 1; p = prefix + (bytes([k % 255 + 1, 255]) if numbered else b""); n = 65533 - len(p); o.write(b"\xff" + bytes([marker]) + b"\xff\xff" + p + noise[:n]); left -= 65535
            o.write(d[2:])
    return make
def jpeg_tail(): d = webp("jpeg-plain.jpg"); write(d[:-2], N, d[-2:])
def xmp_ext():
    d = webp("jpeg-plain.jpg"); pre = b"http://ns.adobe.com/xmp/extension/\0" + b"0" * 32
    with open(f, "wb") as o:
        o.write(d[:2]); off = 0
        while off < N: p = pre + be(N) + be(off); n = 65533 - len(p); o.write(b"\xff\xe1\xff\xff" + p + noise[:n]); off += n
        o.write(d[2:])
def png_chunk(name, before=b"IDAT", prefix=b""):
    def make():
        d = webp("png-plain.png"); at = d.index(before) - 4; write(d[:at], be(N + len(prefix)) + name + prefix, N, be(0), d[at:])
    return make
def png_stored():
    # Noise that deflate can only store: a 7680 wide 16-bit RGBA picture of N bytes
    W = 4096; row = W * 8; H = N // row; head = b"\x89PNG\r\n\x1a\n" + be(13) + b"IHDR" + be(W) + be(H) + b"\x10\6\0\0\0" + be(0)
    with open(f, "wb") as o:
        o.write(head); z = zlib.compressobj(0); src = os.urandom(1 << 20)
        for y in range(H):
            a = (y * 997) % ((1 << 20) - row); c = z.compress(b"\0" + src[a:a + row])
            if c: o.write(be(len(c)) + b"IDAT" + c + be(0))
        c = z.flush(); o.write(be(len(c)) + b"IDAT" + c + be(0) + be(0) + b"IEND" + be(0))
def gif_comment():
    d = webp("gif-plain.gif"); at = d.index(b"\x2c\0\0\0\0"); block = b"\xff" + noise[:255]
    with open(f, "wb") as o:
        o.write(d[:at] + b"\x21\xfe"); 
        for _ in range(N >> 20): o.write(block * 4096)
        o.write(b"\0" + d[at:])
def gif_data():
    d = webp("gif-plain.gif"); block = b"\xff" + noise[:255]
    with open(f, "wb") as o:
        o.write(d[:-2]); 
        for _ in range(N >> 20): o.write(block * 4096)
        o.write(b"\0\x3b")
def many(name, start, at_marker, part):
    def make():
        d = webp(name); at = d.index(at_marker) - (4 if name.endswith("png") else 0); block = part * max(1, (1 << 20) // len(part))
        with open(f, "wb") as o:
            o.write(d[:at])
            for _ in range(N // len(block)): o.write(block)
            o.write(d[at:])
    return make
dht = b"\xff\xc4" + struct.pack(">H", 2 + 17 + 1) + b"\0" + bytes([1] + [0] * 15) + b"\0"
dht_full = b"\xff\xc4" + struct.pack(">H", 2 + 17 + 162) + b"\x10" + bytes([0] * 7 + [162] + [0] * 8) + bytes(range(162))
dqt = b"\xff\xdb" + struct.pack(">H", 2 + 65) + b"\0" + bytes([1] * 64)
app0 = b"\xff\xe0\xff\xff" + b"JFIF\0" + bytes(65528)
dri = b"\xff\xdd\0\4\0\0"
def bmp_gap():
    d = webp("bmp-24bit.bmp"); write(d[:10] + le(54 + N) + d[14:54], N, d[54:])
kinds = dict(lossy_big=lossy_big, lossless_big=lossless_big, alpha_big=alpha_big, alpha_lossy_big=alpha_lossy_big, webp_exif=webp_exif, jpeg_icc=jpeg_segments(0xE2, b"ICC_PROFILE\0", True), jpeg_exif=jpeg_segments(0xE1, b"Exif\0\0II*\0"),
    jpeg_iptc=jpeg_segments(0xED, b"Photoshop 3.0\0"), jpeg_comment=jpeg_segments(0xFE, b""), jpeg_app9=jpeg_segments(0xE9, b"x"), jpeg_xmp_ext=xmp_ext, jpeg_tail=jpeg_tail, png_exif=png_chunk(b"eXIf"), png_text=png_chunk(b"tEXt", prefix=b"k\0"), png_itxt=png_chunk(b"iTXt", prefix=b"k\0\0\0\0\0"),
    png_iccp=png_chunk(b"iCCP", prefix=b"k\0\0"), png_unknown=png_chunk(b"abCd"), png_noise=png_stored, gif_comment=gif_comment, gif_data=gif_data, bmp_gap=bmp_gap,
    jpeg_many_dht=many("jpeg-plain.jpg", 2, b"\xff\xdb", dht), jpeg_many_full_dht=many("jpeg-plain.jpg", 2, b"\xff\xdb", dht_full), jpeg_many_dqt=many("jpeg-plain.jpg", 2, b"\xff\xdb", dqt), jpeg_many_app0=many("jpeg-plain.jpg", 2, b"\xff\xdb", app0),
    jpeg_many_dri=many("jpeg-plain.jpg", 2, b"\xff\xdb", dri), jpeg_fill=many("jpeg-plain.jpg", 2, b"\xff\xdb", b"\xff"), jpeg_ff00=many("jpeg-plain.jpg", 2, b"\xff\xdb", b"\xff\0"), jpeg_junk=many("jpeg-plain.jpg", 2, b"\xff\xdb", b"\0"),
    png_many_empty=many("png-plain.png", 8, b"IDAT", be(0) + b"abCd" + be(0)), png_many_trns=many("png-palette.png", 8, b"IDAT", be(1) + b"tRNS" + b"\x40" + be(0)), png_many_plte=many("png-palette.png", 8, b"IDAT", be(768) + b"PLTE" + bytes(768) + be(0)), png_long_plte=png_chunk(b"PLTE"))
only = sys.argv[3:]
for name, make in kinds.items():
    if only and name not in only: continue
    code, _ = child(make)
    if code: print(name, "make exit", code); continue
    t = time.perf_counter()
    err = os.open(w / "err", os.O_CREAT | os.O_TRUNC | os.O_WRONLY)
    def go(): os.dup2(err, 2); os.execv(exe, [exe, str(f), str(w / "bulk.jpg"), "--size", "1536x864"])
    code, peak = child(go); os.close(err)
    print(f"{name:16} file {f.stat().st_size >> 20:4} MiB   exit {code:3}   peak {peak:5.0f} MiB  = file x {peak / (f.stat().st_size / 2**20):.2f}   {time.perf_counter() - t:4.1f} s   {(w / 'err').read_text().strip()[-90:]}", flush=True)
f.unlink()
