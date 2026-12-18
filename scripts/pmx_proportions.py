"""PMX 骨链比例提取（不依赖 Blender）。

MMD 骨架没有"骨长"概念，骨是点。解剖学上有意义的长度用"到下游子骨的距离"定义：
    shoulder(肩) -> upper_arm(腕) -> forearm(ひじ) -> hand(手首) -> 中指１
    head(頭)     -> neck(首)
输出 hand/forearm、forearm/upper_arm、shoulder/upper_arm、hand/head 四组比值。

用法: python3 pmx_proportions.py <a.pmx> [b.pmx ...]
"""
from pathlib import Path
import struct, sys, os, json, math

HAND = ["手首", "左手首", "右手首", "hand", "Hand"]
FORE = ["ひじ", "肘", "左ひじ", "右ひじ", "forearm"]
UARM = ["腕", "左腕", "右腕", "upper_arm"]
SHLD = ["肩", "左肩", "右肩", "shoulder"]
MID1 = ["中指１", "中指1", "左中指１", "右中指１"]
HEAD = ["頭", "head"]
NECK = ["首", "neck"]


class R:
    def __init__(self, b):
        self.b, self.p = b, 0

    def take(self, n):
        v = self.b[self.p:self.p + n]
        self.p += n
        return v

    def u1(self):
        return self.take(1)[0]

    def i32(self):
        return struct.unpack("<i", self.take(4))[0]

    def f(self):
        return struct.unpack("<f", self.take(4))[0]

    def fs(self, n):
        return struct.unpack("<%df" % n, self.take(4 * n))

    def s(self, enc):
        n = self.i32()
        raw = self.take(n)
        return raw.decode("utf-16-le" if enc == 0 else "utf-8", "replace")

    def idx(self, size, signed=True):
        v = int.from_bytes(self.take(size), "little")
        if signed:
            bits = size * 8
            if v >= 1 << (bits - 1):
                v -= 1 << bits
        return v


def parse(path):
    b = Path(path).read_bytes()
    r = R(b)
    if r.take(4) != b"PMX ":
        raise ValueError("not pmx")
    ver = r.f()
    gc = r.u1()
    g = [r.u1() for _ in range(gc)]
    enc, addUV, vsz, tsz, msz, bsz, mosz, rbsz = g[0], g[1], g[2], g[3], g[4], g[5], g[6], g[7]
    r.s(enc); r.s(enc); r.s(enc); r.s(enc)
    nv = r.i32()
    for _ in range(nv):
        r.fs(3); r.fs(3); r.fs(2)
        if addUV:
            r.fs(4 * addUV)
        wt = r.u1()
        if wt == 0:
            r.idx(bsz)
        elif wt == 1:
            r.idx(bsz); r.idx(bsz); r.f()
        elif wt == 2:
            for _ in range(4): r.idx(bsz)
            r.fs(4)
        elif wt == 3:
            r.idx(bsz); r.idx(bsz); r.f(); r.fs(9)
        elif wt == 4:
            for _ in range(4): r.idx(bsz)
            r.fs(4)
        else:
            raise ValueError("weight type %d" % wt)
        r.f()
    nf = r.i32()
    r.take(nf * vsz)
    nt = r.i32()
    for _ in range(nt):
        r.s(enc)
    nm = r.i32()
    for _ in range(nm):
        r.s(enc); r.s(enc)
        r.fs(4); r.fs(3); r.f(); r.fs(3)
        r.u1(); r.fs(4); r.f()
        r.idx(tsz); r.idx(tsz); r.u1()
        toon = r.u1()
        if toon == 0:
            r.idx(tsz)
        else:
            r.u1()
        r.s(enc)
        r.i32()
    nb = r.i32()
    bones = []
    for _ in range(nb):
        name = r.s(enc); name_e = r.s(enc)
        pos = r.fs(3); parent = r.idx(bsz); layer = r.i32(); flags = struct.unpack("<H", r.take(2))[0]
        tail = None
        if flags & 0x0001:
            tail = ("bone", r.idx(bsz))
        else:
            tail = ("offset", r.fs(3))
        if flags & 0x0100 or flags & 0x0200:
            r.idx(bsz); r.f()
        if flags & 0x0400:
            r.fs(3)
        if flags & 0x0800:
            r.fs(3); r.fs(3)
        if flags & 0x2000:
            r.i32()
        if flags & 0x0020:
            r.idx(bsz); r.i32(); r.f()
            nl = r.i32()
            for _ in range(nl):
                r.idx(bsz)
                if r.u1():
                    r.fs(3); r.fs(3)
        bones.append(dict(name=name, name_e=name_e, pos=pos, parent=parent, tail=tail, flags=flags))
    return dict(version=ver, bones=bones)


def find(bones, cands, side=None):
    for c in cands:
        for i, b in enumerate(bones):
            n = b["name"]
            if side == "L" and not (n.startswith("左") or n.endswith(".L")):
                continue
            if side == "R" and not (n.startswith("右") or n.endswith(".R")):
                continue
            if n == c or n == c.replace("１", "1"):
                return i
    return None


def dist(bones, i, j):
    if i is None or j is None:
        return None
    a, b = bones[i]["pos"], bones[j]["pos"]
    return math.dist(a, b) * 1000.0


def chain(bones, side="L"):
    h = find(bones, HAND, side) if side else find(bones, HAND)
    f = find(bones, FORE, side) if side else find(bones, FORE)
    u = find(bones, UARM, side) if side else find(bones, UARM)
    s = find(bones, SHLD, side) if side else find(bones, SHLD)
    m = find(bones, MID1, side) if side else find(bones, MID1)
    hd = find(bones, HEAD)
    nk = find(bones, NECK)
    out = dict(hand=dist(bones, h, m) or dist(bones, h, f),
               forearm=dist(bones, f, h), upper_arm=dist(bones, u, f),
               shoulder=dist(bones, s, u), head=dist(bones, nk, hd))
    return out


def ratios(c):
    def r(a, b):
        return round(c[a] / c[b], 3) if c.get(a) and c.get(b) else None
    return dict(**{k: (round(v, 1) if v else None) for k, v in c.items()},
                **{"hand/fore": r("hand", "forearm"), "fore/uarm": r("forearm", "upper_arm"),
                   "sh/uarm": r("shoulder", "upper_arm"), "hand/head": r("hand", "head"),
                   "fore/head": r("forearm", "head")})


for p in sys.argv[1:]:
    try:
        d = parse(p)
        L, Rr = chain(d["bones"], "L"), chain(d["bones"], "R")
        print("PMX %-28s bones=%-4d %s" % (os.path.basename(p)[:28], len(d["bones"]),
              json.dumps(dict(L=ratios(L), R=ratios(Rr)), ensure_ascii=False)))
    except Exception as e:
        print("PMX %-28s FAIL %s: %s" % (os.path.basename(p)[:28], type(e).__name__, e))
