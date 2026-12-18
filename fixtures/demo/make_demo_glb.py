# -*- coding: utf-8 -*-
"""make_demo_glb.py — 生成「一个坏得刚刚好」的公开样例（demo_bad_rig.glb）。

为什么要有它：README 顶部那个 Demo 需要一个**能公开、体积小、缺陷可复现**的模型。
真资产件 18MB 且是私有素材，不能进公开仓；这里用纯 struct 拼一个 64×64 网格，
故意埋三处外部用户最常撞上的病：

  1. 权重和 = 0.5（行没归一化）        → WEIGHT_SUM FAIL
  2. 前 8 个顶点四列权重全 0           → UNWEIGHTED_VERTS FAIL
  3. 三角 7,938 > quest 档 7,500        → 预算 WARN（不是 FAIL，故意留一档）

生成是确定性的：同一份代码重跑，字节一致（sha256 写进 manifest，demo 结果可对比）。

    python make_demo_glb.py            # 写 demo_bad_rig.glb + manifest
    python make_demo_glb.py --check    # 只校验现有件与 manifest 是否一致（CI 用）
"""
from __future__ import annotations
import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__)))))
from proc_io import read_json  # noqa: E402

import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "demo_bad_rig.glb"
MANIFEST = HERE / "demo_manifest.json"

W = H = 64                    # 顶点网格 64×64
TRI = 2 * (W - 1) * (H - 1)   # 7,938
BAD_SUM_ROWS = 32             # 前 32 行权重和 0.5
ZERO_ROWS = 8                 # 前 8 行权重全 0（与上一条重叠，故意：先全零再错和）


def build() -> bytes:
    verts = [(x / (W - 1), y / (H - 1), 0.0) for y in range(H) for x in range(W)]
    idx = []
    for y in range(H - 1):
        for x in range(W - 1):
            a = y * W + x
            b, c, d = a + 1, a + W, a + W + 1
            idx += [a, c, b, b, c, d]

    pos = b"".join(struct.pack("<3f", *v) for v in verts)
    nrm = b"".join(struct.pack("<3f", 0.0, 0.0, 1.0) for _ in verts)
    ind = b"".join(struct.pack("<I", i) for i in idx)

    joints, weights = [], []
    for i in range(len(verts)):
        if i < ZERO_ROWS:
            joints += [0, 0, 0, 0]
            weights += [0.0, 0.0, 0.0, 0.0]
        elif i < BAD_SUM_ROWS:
            joints += [0, 1, 0, 0]
            weights += [0.25, 0.25, 0.0, 0.0]      # 和 = 0.5，没归一化
        else:
            joints += [0, 1, 0, 0]
            weights += [1.0, 0.0, 0.0, 0.0]
    jbytes = bytes(joints)                          # ubyte VEC4
    wbytes = b"".join(struct.pack("<4f", *weights[i:i + 4])
                      for i in range(0, len(weights), 4))

    chunk_pos, chunk_nrm, chunk_ind = pos, nrm, ind
    chunk_j, chunk_w = jbytes, wbytes

    def pad4(b, fill=b"\x00"):
        return b + fill * ((4 - len(b) % 4) % 4)

    xs = [v[0] for v in verts]
    ys = [v[1] for v in verts]
    views, offset, bin_parts = [], 0, []
    for i, blobby in enumerate([chunk_pos, chunk_nrm, chunk_ind, chunk_j, chunk_w]):
        views.append({"buffer": 0, "byteOffset": offset, "byteLength": len(blobby)})
        offset += len(blobby)
        bin_parts.append(blobby)
    bin_ = pad4(b"".join(bin_parts))

    n = len(verts)
    gltf = {
        "asset": {"version": "2.0", "generator": "rigcheck demo (make_demo_glb.py)"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": "demo_body"},
                  {"name": "demo_joint_a"}, {"name": "demo_joint_b", "children": []}],
        "skins": [{"joints": [1, 2], "inverseBindMatrices": 0}],   # 不真的需要 IBM 才能过结构闸
        "meshes": [{"primitives": [{
            "attributes": {"POSITION": 0, "NORMAL": 1, "JOINTS_0": 3, "WEIGHTS_0": 4},
            "indices": 2, "mode": 4}]}],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": n, "type": "VEC3",
             "min": [min(xs), min(ys), 0.0], "max": [max(xs), max(ys), 0.0]},
            {"bufferView": 1, "componentType": 5126, "count": n, "type": "VEC3"},
            {"bufferView": 2, "componentType": 5125, "count": len(idx), "type": "SCALAR"},
            {"bufferView": 3, "componentType": 5121, "count": n, "type": "VEC4"},
            {"bufferView": 4, "componentType": 5126, "count": n, "type": "VEC4"},
        ],
        "bufferViews": views,
        "buffers": [{"byteLength": len(bin_)}],
    }
    js = pad4(json.dumps(gltf, separators=(",", ":")).encode("utf-8"), b" ")
    body = struct.pack("<II", len(js), 0x4E4F534A) + js + \
        struct.pack("<II", len(bin_), 0x004E4942) + bin_
    return struct.pack("<III", 0x46546C67, 2, 12 + len(body)) + body


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="只校验，不重写")
    a = ap.parse_args(argv)
    data = build()
    sha = hashlib.sha256(data).hexdigest()
    if a.check:
        if not OUT.is_file():
            print(f"× 缺 {OUT.name}（跑一次 make_demo_glb.py 生成）", file=sys.stderr)
            return 2
        cur = hashlib.sha256(OUT.read_bytes()).hexdigest()
        man = read_json(MANIFEST)
        ok = cur == sha == man["sha256"]
        print(f"{'✓' if ok else '×'} demo_bad_rig.glb sha256={cur[:16]} "
              f"manifest={man['sha256'][:16]} 期望={sha[:16]}")
        return 0 if ok else 1
    OUT.write_bytes(data)
    MANIFEST.write_text(json.dumps({
        "file": OUT.name, "sha256": sha, "bytes": len(data),
        "vertices": W * H, "triangles": TRI,
        "planted": ["WEIGHT_SUM（前 32 行权重和 0.5）",
                    "UNWEIGHTED_VERTS（前 8 行权重全 0）",
                    "TRI_BUDGET（7,938 > quest 7,500，只 WARN）"],
        "regen": "python make_demo_glb.py",
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"→ {OUT}  {len(data):,} B  sha256={sha[:16]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
