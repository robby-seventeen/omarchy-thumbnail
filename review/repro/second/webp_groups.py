"""python3 -I webp_groups.py OUT [GROUPS]: 1x1 lossless WebP whose entropy image names GROUPS prefix-code groups."""
import struct, sys
groups = int(sys.argv[2]) if len(sys.argv) > 2 else 65536
acc = 0; n = 0; out = bytearray()
def put(v, bits):
    global acc, n
    acc |= v << n; n += bits
    while n >= 8:
        out.append(acc & 255); acc >>= 8; n -= 8
ORDER = [17, 18, 0, 1, 2, 3, 4, 5, 16, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15]
def canon(lengths):
    """symbol -> (reversed code, length)"""
    codes, code = {}, 0
    for l in range(1, 16):
        for s in sorted(k for k, v in lengths.items() if v == l):
            codes[s] = (int(format(code, f"0{l}b")[::-1], 2), l); code += 1
        code <<= 1
    return codes
def single(sym):  # simple code, one symbol
    put(1, 1); put(0, 1)
    if sym < 2: put(0, 1); put(sym, 1)
    else: put(1, 1); put(sym, 8)
# a code with lengths 1,2,3,...,9,10,10 : 11 symbols, primary table of 1024 entries
tree_lengths = list(range(1, 11)) + [10]
clc = {l: 0 for l in range(1, 11)}          # code lengths for the symbols 1..10 (each used once or twice)
for l, b in zip(range(1, 11), (3, 3, 3, 3, 3, 3, 4, 4, 4, 4)): clc[l] = b  # kraft 6/8+4/16 = 1
cl = canon(clc)
def deep():
    put(0, 1)
    used = max(ORDER.index(l) for l in clc) + 1
    put(used - 4, 4)
    for s in ORDER[:used]: put(clc.get(s, 0), 3)
    put(1, 1)            # max_symbol given
    put(1, 3)            # length_nbits = 2 + 2 * 1 = 4
    put(len(tree_lengths) - 2, 4)
    for l in tree_lengths: put(*cl[l])
put(0x2f, 8); put(0, 14); put(0, 14); put(0, 1); put(0, 3)  # 1x1
put(0, 1)                # no transforms
put(0, 1)                # no colour cache
put(1, 1); put(0, 3)     # meta prefix codes, 4x4 blocks
# entropy image, 1x1: no colour cache, 5 single codes; group = red << 8 | green
last = groups - 1
put(0, 1)
single(last & 255); single(last >> 8); single(0); single(0); single(0)
for _ in range(groups * 5): deep()
put(0, 7); put(0, 32); put(0, 32)
data = bytes(out)
body = b"WEBPVP8L" + struct.pack("<I", len(data)) + data + bytes(len(data) % 2)
open(sys.argv[1], "wb").write(b"RIFF" + struct.pack("<I", len(body)) + body)
print(len(body) + 8, "bytes")
