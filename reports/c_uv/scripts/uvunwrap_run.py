#!/usr/bin/env python3
"""R5 对照：对纯几何低模跑 uvunwrap 全量重展，输出带 UV 的 OBJ。

用法：python3 uvunwrap_run.py <geo.obj> <out.obj>（需在装有 uvunwrap 包的解释器里跑，如 C 组用的 uvenv）
与 full/scripts/bake_full_prep.py 同口径（page_size=2048, padding=2, packing=shape）；
S060 类 faer AMD panic 回退 max_chart_angle=60（沿用既有口径）。
"""
import json
import os
import sys
import time

import numpy as np
import uvunwrap


def main():
    src, dst = sys.argv[1], sys.argv[2]
    V, F = [], []
    for line in open(src, errors="ignore"):
        if line.startswith("v "):
            p = line.split()
            V.append((float(p[1]), float(p[2]), float(p[3])))
        elif line.startswith("f "):
            ids = [int(t.split("/")[0]) - 1 for t in line.split()[1:]]
            for k in range(1, len(ids) - 1):
                F.append((ids[0], ids[k], ids[k + 1]))
    P = np.asarray(V, np.float32)
    F = np.asarray(F, np.uint32)
    t0 = time.time()
    try:
        atlas = uvunwrap.generate(
            [uvunwrap.Mesh(P, F.ravel(), polygons=list(range(len(F))))],
            page_size=2048, padding=2, packing="shape")
    except BaseException:
        atlas = uvunwrap.generate(
            [uvunwrap.Mesh(P, F.ravel(), polygons=list(range(len(F))))],
            page_size=2048, padding=2, packing="shape", max_chart_angle=60.0)
    dt = time.time() - t0
    m = atlas.meshes[0]
    uv = np.asarray(m.uv, float).reshape(-1, 2)
    idx = np.asarray(m.indices, np.int64).reshape(-1, 3)
    xref = np.asarray(m.xref, np.int64)
    Vout = P[xref]
    os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
    with open(dst, "w") as f:
        for p in Vout:
            f.write("v %.6f %.6f %.6f\n" % tuple(p))
        for p in uv:
            f.write("vt %.8f %.8f\n" % (p[0], p[1]))
        for tr in idx:
            f.write("f %d/%d %d/%d %d/%d\n" % (tr[0] + 1, tr[0] + 1,
                                                 tr[1] + 1, tr[1] + 1,
                                                 tr[2] + 1, tr[2] + 1))
    print("UVUNWRAP", os.path.basename(dst), "tris", len(idx), "time", round(dt, 2))


if __name__ == "__main__":
    main()
