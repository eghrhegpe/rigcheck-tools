"""glb_anim_peek.py — 不打开 Blender，直接读 GLB 里的动画通道

    python glb_anim_peek.py file.glb [--node upper_arm.R]

回答两个问题：
  1) 导出的 GLB 里，某根骨的旋转到底有多大（是不是把 blend 里的错帧一起导出了）
  2) 每段动作改了哪些节点、关键帧区间
"""
from __future__ import annotations

import argparse
import json
import math
import struct
from pathlib import Path

COMP = {5120: ("b", 1), 5121: ("B", 1), 5122: ("h", 2), 5123: ("H", 2), 5125: ("I", 4), 5126: ("f", 4)}
NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


def load(path):
    raw = Path(path).read_bytes()
    off = 12
    js = None
    bin_ = b""
    while off < len(raw):
        clen, ctype = struct.unpack_from("<II", raw, off)
        off += 8
        chunk = raw[off:off + clen]
        off += clen
        if ctype == 0x4E4F534A:
            js = json.loads(chunk)
        elif ctype == 0x004E4942:
            bin_ = chunk
    return js, bin_


def read_accessor(js, bin_, idx):
    acc = js["accessors"][idx]
    fmt, size = COMP[acc["componentType"]]
    n = NCOMP[acc["type"]]
    bv = js["bufferViews"][acc["bufferView"]]
    start = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
    stride = bv.get("byteStride") or size * n
    vals = []
    for i in range(acc["count"]):
        o = start + i * stride
        vals.append(struct.unpack_from("<" + fmt * n, bin_, o))
    return vals


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--node", default="upper_arm.R")
    ap.add_argument("--top", type=int, default=6)
    a = ap.parse_args()
    js, bin_ = load(a.path)
    nodes = js.get("nodes", [])
    print(f"NODES {len(nodes)}  ANIMS {len(js.get('animations', []))}")
    for anim in js.get("animations", []):
        names = {}
        frames = []
        for ch in anim["channels"]:
            tgt = ch["target"]
            ni = tgt.get("node")
            nm = nodes[ni].get("name", f"node{ni}") if ni is not None else "?"
            names.setdefault(nm, set()).add(tgt["path"])
            samp = anim["samplers"][ch["sampler"]]
            frames.append(read_accessor(js, bin_, samp["input"]))
        tmin = min(f[0][0] for f in frames if f)
        tmax = max(f[-1][0] for f in frames if f)
        print(f"ANIM {anim.get('name','?'):<10} t={tmin:.3f}..{tmax:.3f}s channels={len(anim['channels'])} "
              f"nodes={sorted(names)}")
        for ch in anim["channels"]:
            tgt = ch["target"]
            ni = tgt.get("node")
            if ni is None or nodes[ni].get("name") != a.node or tgt["path"] != "rotation":
                continue
            samp = anim["samplers"][ch["sampler"]]
            quats = read_accessor(js, bin_, samp["output"])
            angs = []
            for q in quats:
                w = max(-1.0, min(1.0, abs(q[3])))
                angs.append(math.degrees(2.0 * math.acos(w)))
            mx = max(angs)
            i = angs.index(mx)
            ts = read_accessor(js, bin_, samp["input"])
            print(f"  {a.node} rotation: max={mx:.1f}° at t={ts[i][0]:.3f}s  first={angs[0]:.1f}° "
                  f"frames={len(angs)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
