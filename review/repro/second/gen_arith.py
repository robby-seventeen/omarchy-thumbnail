"""python3 -I gen_arith.py OUT WIDTH HEIGHT SCANS [seq|prog] [TRAIN]
Arithmetic-coded JPEG. Each scan holds a few blocks in which all 63 coefficients are 1, which trains the
decoder's statistics. After that comes the next marker, and the decoder supplies zeros for the rest of the
picture, which it reads as more of the same blocks."""
import re, struct, sys, pathlib
out, W, H, scans, kind = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]), sys.argv[5]
train = int(sys.argv[6]) if len(sys.argv) > 6 else 6
src = next(pathlib.Path("/home/robby/src/omarchy-thumbnail/.tools/cargo/registry/src").glob("*/zune-jpeg-0.5.19/src/bitstream_arith.rs")).read_text()
table = [tuple(int(v, 0) for v in m) for m in re.findall(r"\((0x[0-9A-Fa-f]+), (\d+), (\d+), ([01])\)", src)]
assert len(table) == 113, len(table)
class Enc:
    def __init__(s): s.c, s.a, s.sc, s.zc, s.ct, s.buf, s.out = 0, 0x10000, 0, 0, 11, -1, bytearray(); s.ctx = {}
    def emit(s, b): s.out.append(b)
    def byte(s):
        t = s.c >> 19
        if t > 0xFF:
            if s.buf >= 0:
                while s.zc: s.emit(0); s.zc -= 1
                s.emit(s.buf + 1)
                if s.buf + 1 == 0xFF: s.emit(0)
            s.zc += s.sc; s.sc = 0; s.buf = t & 0xFF
        elif t == 0xFF: s.sc += 1
        else:
            if s.buf == 0: s.zc += 1
            elif s.buf >= 0:
                while s.zc: s.emit(0); s.zc -= 1
                s.emit(s.buf)
            if s.sc:
                while s.zc: s.emit(0); s.zc -= 1
                while s.sc: s.emit(0xFF); s.emit(0); s.sc -= 1
            s.buf = t & 0xFF
        s.c &= 0x7FFFF; s.ct += 8
    def encode(s, key, val):
        idx, mps = (0, 0) if key is None else s.ctx.get(key, (0, 0))
        qe, nl, nm, sw = table[idx]
        s.a -= qe
        if val != mps:
            if s.a >= qe: s.c += s.a; s.a = qe
            new = (nl, mps ^ sw)
        else:
            if s.a >= 0x8000: return
            if s.a < qe: s.c += s.a; s.a = qe
            new = (nm, mps)
        if key is not None: s.ctx[key] = new
        while True:
            s.a <<= 1; s.c <<= 1; s.ct -= 1
            if s.ct == 0: s.byte()
            if s.a >= 0x8000: break
    def flush(s):  # write the base of the interval exactly, so that zeros after it always mean the likely symbol
        for _ in range(40):
            s.c <<= 1; s.ct -= 1
            if s.ct == 0: s.byte()
        while s.out and s.out[-1] == 0 and not (len(s.out) > 1 and s.out[-2] == 0xFF): s.out.pop()
        return bytes(s.out)
def seg(m, p): return bytes([0xFF, m]) + struct.pack(">H", len(p) + 2) + p
def ac(e, blocks, dc=False):
    for b in range(blocks):
        if dc: e.encode(("dc", 2), 0)
        for k in range(1, 64):
            e.encode(("se", k), 0); e.encode(("s0", k), 1); e.encode(None, 0); e.encode(("x", k), 0)
data = b"\xff\xd8" + seg(0xDB, b"\0" + b"\1" * 64)
if kind == "prog":
    data += seg(0xCA, struct.pack(">BHHB", 8, H, W, 1) + bytes([1, 0x11, 0]))
    data += seg(0xDA, bytes([1, 1, 0, 0, 0, 0]))
    e = Enc(); ac(e, train); body = e.flush()
    data += (seg(0xDA, bytes([1, 1, 0, 1, 63, 0])) + body) * (scans - 1)
else:
    n = 3
    data += seg(0xC9, struct.pack(">BHHB", 8, H, W, n) + b"".join(bytes([i + 1, 0x11, 0]) for i in range(n)))
    e = Enc(); ac(e, train, True); body = e.flush()
    data += seg(0xDA, bytes([n]) + b"".join(bytes([i + 1, 0]) for i in range(n)) + bytes([0, 63, 0])) + body
data += b"\xff\xd9"
open(out, "wb").write(data); print(out, len(data), "bytes; one scan", len(body))
