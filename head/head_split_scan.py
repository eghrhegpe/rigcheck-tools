"""head_split_scan.py — 头身分离可行性扫描（连通域口径）。

用法: python _rigcheck/head_split_scan.py <obj> [<obj> ...] [--json out.json]

问的问题：**头能不能在不手工切的情况下从身上分出来**（走连通域/自动拆分路线）。
输出每个件：
  - 焊后壳数、壳面积分布
  - 头带（质心高于 0.85H）里的壳数、面积占比、其中「碎壳」个数（单壳 <0.5% 面积）
  - `spanning_shells` = 同时横跨头带与身体（质心 <0.6H）的壳数
    → **>0 意味着头和身体在拓扑上是连着的**，连通域拆不出独立头件，必须手工切或靠生成端语义拆分
  - `head_separable_by_connectivity` = 无 spanning 壳 且 头带壳与身体壳完全分离

口径与边界：
  - up 轴按 bbox 最大延伸猜（站立件≈身高）；权威朝向判据是 `run.py objface`，本脚本不判面朝；
  - 「头带」是高度启发式（0.85H），不是语义分割；它只回答「壳够不够干净」，不回答「是不是头」；
  - 只做连通域体检，不含网格布尔/切割/补全。
"""
import sys
import os
import json
import math
from collections import defaultdict

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import rigcheck_util  # noqa: E402
import numpy as np  # noqa: E402

TOOL_REV = 1

rigcheck_util.ensure_utf8_stdio()


def scan(path, head_band=0.85, body_band=0.60, frag_share=0.005):
    nv, (xs, ys, zs), faces, remap, n_weld = rigcheck_util.load_obj_faces(path)
    P = np.array(list(zip(xs, ys, zs)), dtype=np.float64)

    parent = list(range(nv + 1))
    find = lambda a: rigcheck_util.uf_find(parent, a)

    for f in faces:
        base = remap.get(f[0], f[0])
        for v in f[1:]:
            rigcheck_util.uf_union(parent, base, remap.get(v, v))

    shell_of = {}
    for v in range(1, nv + 1):
        r = find(remap.get(v, v))
        if r not in shell_of:
            shell_of[r] = len(shell_of)
    n_shell = len(shell_of)

    area = defaultdict(float)
    lo = defaultdict(lambda: [1e18] * 3)
    hi = defaultdict(lambda: [-1e18] * 3)
    up_min = defaultdict(lambda: 1e18)
    up_max = defaultdict(lambda: -1e18)
    npts = defaultdict(int)
    for f in faces:
        pts = [P[v - 1] for v in f]
        sh = shell_of[find(remap.get(f[0], f[0]))]
        # R38-F76：面积必须用**三角扇**（以 pts[0] 为扇心，只累加相邻对 i,i+1）。
        # 旧写法累加全部 C(n-1,2) 个顶点对：三角形对、quad 1.5×、五边形 2.17×（越接近筒状越虚高），
        # 且各壳虚高倍数不同 ⇒ 所有 area_share 占比字段一起失真（不是等比缩放）。
        p0 = pts[0]
        for i in range(1, len(pts) - 1):
            ar = 0.5 * float(np.linalg.norm(np.cross(pts[i] - p0, pts[i + 1] - p0)))
            area[sh] += ar
        for p in pts:
            npts[sh] += 1
            for k in range(3):
                lo[sh][k] = min(lo[sh][k], p[k])
                hi[sh][k] = max(hi[sh][k], p[k])
    tot = sum(area.values()) or 1.0

    extent = P.max(axis=0) - P.min(axis=0)
    up = int(np.argmax(extent))
    H = float(extent[up])

    head_shells, body_shells, spanning = [], [], []
    for sh in range(n_shell):
        c = (lo[sh][up] + hi[sh][up]) / 2.0
        frac = (c - P.min(axis=0)[up]) / H
        hi_frac = (hi[sh][up] - P.min(axis=0)[up]) / H
        lo_frac = (lo[sh][up] - P.min(axis=0)[up]) / H
        if frac >= head_band:
            head_shells.append(sh)
        elif frac < body_band:
            body_shells.append(sh)
        if hi_frac >= head_band and lo_frac < body_band:
            spanning.append(sh)

    frag = [s for s in head_shells if area[s] / tot < frag_share]
    head_area = sum(area[s] for s in head_shells)

    return {
        "file": os.path.basename(path),
        "path": path,
        "src_sha": rigcheck_util.sha256_of(path, short=16),
        "verts": nv, "welded_verts": n_weld, "faces": len(faces),
        "up_axis": "XYZ"[up], "height_units": round(H, 4),
        "shells": n_shell,
        "head_band_shells": len(head_shells),
        "head_area_share": round(head_area / tot, 5),
        "head_frag_shells": len(frag),
        "head_frag_area_share": round(sum(area[s] for s in frag) / tot, 5),
        "spanning_shells": len(spanning),
        "spanning_area_share": round(sum(area[s] for s in spanning) / tot, 5),
        "head_separable_by_connectivity": bool(head_shells and not spanning),
        "largest_shell_area_share": round(max(area.values()) / tot, 5) if area else 0,
        "shell_area_shares_top10": [round(area[s] / tot, 5) for s in sorted(area, key=lambda x: -area[x])[:10]],
    }


def main():
    argv = sys.argv[1:]
    out_json = None
    if "--json" in argv:
        i = argv.index("--json")
        out_json = argv[i + 1]
        argv = argv[:i] + argv[i + 2:]
    res = [scan(p) for p in argv]
    keys = ["file", "shells", "head_band_shells", "head_frag_shells", "head_area_share",
            "spanning_shells", "head_separable_by_connectivity", "largest_shell_area_share"]
    print("%-34s %6s %6s %6s %8s %6s %6s %8s" % (
        "file", "shells", "head", "frag", "headA%", "span", "sep", "maxA%"))
    for r in res:
        print("%-34s %6d %6d %6d %8.3f %6d %6s %8.3f" % (
            r["file"][:34], r["shells"], r["head_band_shells"], r["head_frag_shells"],
            r["head_area_share"] * 100, r["spanning_shells"],
            "Y" if r["head_separable_by_connectivity"] else "N",
            r["largest_shell_area_share"] * 100))
    if out_json:
        with open(out_json, "w", encoding="utf-8") as f:
            json.dump({"tool": "head_split_scan.py", "rev": TOOL_REV, "results": res},
                      f, ensure_ascii=False, indent=1)
        print("json →", out_json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
