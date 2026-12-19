#!/usr/bin/env python3
"""bleed_diag.py — 串色类型诊断：UV 岛内像素按「离 UV 岛边距离」分层，看脏色是否只在边缘。

判的是**能不能本地修**：
- 边缘层脏、内层干净  → 边缘采样渗色 → 岛色外扩（padding dilation）可修
- 内层也脏           → 岛被邻岛盖写（ghost）→ 本地不可修，回生成端
- 全程都干净          → CLEAN

用法:
  python3 bleed_diag.py <obj> <basecolor.jpg> <outdir> [--res 1024] [--dev 60]
                        [--island N] [--edge-px 4] [--inner-px 16]

抽入说明（2026-12-10）：原在 `rigcheck-binding/…/uvfix/bleed_diag.py`。算法、栅格化、
距离变换、DEV=60 判据与分层区间一行未改，只做三件事：手撸 `sys.argv` 换 argparse；
把写死的「岛 164」改成 `--island` 可显式指定（缺省仍走原来的自动挑法）；把注释里的判读
规则落成 `verdict` 码，省得每次口头解释。

局限：分层是按 **1024 栅格**的像素距（换 4096 图集要把 band 阈值 ÷4 才等价），
且只诊断一个岛——全身件要逐岛跑，`--island` 逐个给。
"""
# architecture: 工具下沉到 diagnostics/probes 后，把工具仓根放回 sys.path 供根级公共层 import。
import os as _arch_os, sys as _arch_sys
_ARCH_ROOT = _arch_os.path.dirname(_arch_os.path.dirname(_arch_os.path.dirname(_arch_os.path.abspath(__file__))))
if _ARCH_ROOT not in _arch_sys.path:
    _arch_sys.path.insert(0, _ARCH_ROOT)
import argparse
import json
import os
import sys
from collections import defaultdict

import numpy as np
from rigcheck_util import write_json  # noqa: E402
from PIL import Image
from scipy import ndimage

DEV = 60.0                     # >60 视为脏色（深棕发距肤~200，藏青衣距肤~150）
BANDS = ((0, 2), (2, 4), (4, 8), (8, 16), (16, 32), (32, 10 ** 9))
RES = 1024


def parse(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("obj")
    ap.add_argument("tex")
    ap.add_argument("outdir")
    ap.add_argument("--res", type=int, default=RES)
    ap.add_argument("--dev", type=float, default=DEV)
    ap.add_argument("--island", type=int, default=None, help="显式指定岛 id（缺省自动挑脸岛）")
    ap.add_argument("--edge-px", type=float, default=4.0)
    ap.add_argument("--inner-px", type=float, default=16.0)
    return ap.parse_args(argv)


def load_obj(path):
    vt, v, faces = [], [], []
    for ln in open(path, "r", encoding="utf-8", errors="replace"):
        p = ln.split()
        if not p:
            continue
        if p[0] == "v":
            v.append(tuple(float(x) for x in p[1:4]))
        elif p[0] == "vt":
            vt.append((float(p[1]), float(p[2])))
        elif p[0] == "f":
            f = []
            for tok in p[1:]:
                a = tok.split("/")
                vi, ti = int(a[0]), (int(a[1]) if len(a) > 1 and a[1] else 0)
                f.append((vi - 1 if vi > 0 else len(v) + vi, ti - 1 if ti > 0 else len(vt) + ti))
            faces.append(f)
    return vt, v, faces


def islands(vt, faces):
    parent = list(range(len(vt)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for f in faces:
        ts = [ti for _, ti in f]
        for k in range(1, len(ts)):
            ra, rb = find(ts[0]), find(ts[k])
            if ra != rb:
                parent[ra] = rb
    roots = sorted(set(find(t) for t in range(len(vt))))
    return roots, {r: i for i, r in enumerate(roots)}, find


def rasterize(vt, faces, rid, find, R):
    own = np.full((R, R), -1, dtype=np.int32)

    def px(p):
        return (int(p[0] * R), int((1.0 - p[1]) * R))

    def edge_fn(a, b, p):
        return (p[0] - a[0]) * (b[1] - a[1]) - (p[1] - a[1]) * (b[0] - a[0])

    for f in faces:
        ts = [vt[ti] for _, ti in f]
        if len(ts) < 3:
            continue
        isl = rid[find(f[0][1])]
        pts = [px(t) for t in ts]
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        x0, x1 = max(0, min(xs)), min(R - 1, max(xs))
        y0, y1 = max(0, min(ys)), min(R - 1, max(ys))
        if x1 < x0 or y1 < y0:
            continue
        a, b, c = pts[0], pts[1], pts[2]
        area = edge_fn(a, b, c)
        if area == 0:
            continue
        yy, xx = np.mgrid[y0:y1 + 1, x0:x1 + 1]
        m = ((edge_fn(b, c, (xx, yy)) / area >= 0) & (edge_fn(c, a, (xx, yy)) / area >= 0)
             & (edge_fn(a, b, (xx, yy)) / area >= 0))
        sub = own[y0:y1 + 1, x0:x1 + 1]
        sub[m & (sub == -1)] = isl
    return own


def pick_face_island(own, img, vt, v, faces, rid, find, N):
    """脸岛：肤色均值的最大岛（原判据），且质心在 z 上部 0.70 以上。"""
    t2vz = defaultdict(list)
    for f in faces:
        for vi, ti in f:
            t2vz[ti].append(v[vi][2])
    zs = [c[2] for c in v]
    zmin, zmax = min(zs), max(zs)
    H = zmax - zmin or 1
    cand = []
    for i in range(N):
        m = own == i
        n = int(m.sum())
        if n < 200:
            continue
        mean = img[m].mean(axis=0)
        if not (mean[0] > 170 and mean[0] > mean[1] > mean[2] and mean[2] < 215):
            continue
        r = find(next(t for t in range(len(vt)) if rid[find(t)] == i))
        zc = np.mean([np.mean(t2vz[t]) for t in range(len(vt)) if find(t) == r])
        if (zc - zmin) / H > 0.70:
            cand.append((n, i))
    cand.sort(reverse=True)
    return cand[0][1] if cand else None


def verdict_of(rows, edge_px, inner_px, edge_max=10.0, inner_max=2.0):
    """把注释里的判读规则落成码：边缘脏 + 内层净 = 可修；内层脏 = 回生成端。"""
    edge = [r for r in rows if r["lo"] < edge_px]
    inner = [r for r in rows if r["lo"] >= inner_px]
    e = (sum(r["dirty"] for r in edge) / max(1, sum(r["n"] for r in edge))) * 100 if edge else 0.0
    i = (sum(r["dirty"] for r in inner) / max(1, sum(r["n"] for r in inner))) * 100 if inner else 0.0
    if i > 30.0:
        # 内层三成以上都"脏"，多半不是 ghost，而是这个岛本身就不止一种颜色（发+脸同岛）。
        # 本件的 hc UV 是整头单岛，第一版在这儿报出 GHOST 69%，是判据用错了场景。
        return "NOT_APPLICABLE", round(e, 1), round(i, 1)
    if i > inner_max:
        return "GHOST", round(e, 1), round(i, 1)
    if e > edge_max:
        return "EDGE_BLEED", round(e, 1), round(i, 1)
    return "CLEAN", round(e, 1), round(i, 1)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    a = parse(argv)
    R = a.res
    vt, v, faces = load_obj(a.obj)
    roots, rid, find = islands(vt, faces)
    N = len(roots)
    own = rasterize(vt, faces, rid, find, R)
    img = np.asarray(Image.open(a.tex).convert("RGB").resize((R, R), Image.BILINEAR), dtype=np.float32)

    fid = a.island if a.island is not None else pick_face_island(own, img, vt, v, faces, rid, find, N)
    if fid is None or (own == fid).sum() == 0:
        print("BLEED 找不到可诊断的岛（试 --island 显式给）")
        return 2

    m = own == fid
    dist = ndimage.distance_transform_edt(m)
    core = m & (dist >= 20)
    core_rgb = (np.median(img[core].reshape(-1, 3), axis=0) if core.sum() > 50
                else np.median(img[m].reshape(-1, 3), axis=0))
    d = np.linalg.norm(img - core_rgb, axis=2)
    rows = []
    for lo, hi in BANDS:
        bm = m & (dist >= lo) & (dist < hi)
        n = int(bm.sum())
        if n == 0:
            continue
        dirty = int((d[bm] > a.dev).sum())
        rows.append({"band_px": "%s-%s" % (lo, hi if hi < 10 ** 9 else "inf"), "lo": lo,
                     "n": n, "dirty": dirty, "dirty_pct": round(dirty / n * 100, 1)})
    vc, e_pct, i_pct = verdict_of(rows, a.edge_px, a.inner_px)

    os.makedirs(a.outdir, exist_ok=True)
    res = {"obj": os.path.basename(a.obj), "tex": os.path.basename(a.tex), "res": R,
           "islands": N, "face_island": int(fid),
           "core_rgb": [round(float(c), 1) for c in core_rgb], "dev": a.dev,
           "bands": rows, "edge_dirty_pct": e_pct, "inner_dirty_pct": i_pct, "verdict": vc}
    write_json(os.path.join(a.outdir, 'bleed_diag.json'), res, indent=1)
    md = ["# 串色诊断 %s" % res["obj"], "",
          "岛数 %d，诊断岛 %d，核色 %s，DEV %.0f" % (N, fid, res["core_rgb"], a.dev), "",
          "| 离岛边 | 像素 | 脏像素 | 脏占比 |", "|---|---|---|---|"]
    for r in rows:
        md.append("| %s | %d | %d | %.1f%% |" % (r["band_px"], r["n"], r["dirty"], r["dirty_pct"]))
    md += ["", "**边缘(<%.0fpx) 脏 %.1f%% / 内层(≥%.0fpx) 脏 %.1f%% → %s**" % (
        a.edge_px, e_pct, a.inner_px, i_pct, vc), "",
        "判读：EDGE_BLEED = 岛色外扩（padding）可修；GHOST = 内层被邻岛盖写，回生成端；"
        "CLEAN = 不用动；NOT_APPLICABLE = 岛内不止一种颜色（发+脸同岛），先把岛按语义分开再诊断。"]
    with open(os.path.join(a.outdir, "bleed_diag.md"), "w", encoding="utf-8") as _wf_out:
        _wf_out.write("\n".join(md) + "\n")

    dbg = img.copy()
    dbg[m & (d > a.dev)] = [255, 0, 0]
    Image.fromarray(dbg.astype(np.uint8)).save(os.path.join(a.outdir, "bleed_map.png"))
    print("BLEED %s 岛=%d 诊断岛=%d 核色=%s 边缘脏=%.1f%% 内层脏=%.1f%% → %s" % (
        res["obj"], N, fid, res["core_rgb"], e_pct, i_pct, vc))
    for r in rows:
        print("BLEED   dist %9s n=%6d dirty=%6d (%s%%)" % (r["band_px"], r["n"], r["dirty"], r["dirty_pct"]))
    print("BLEED OUT", a.outdir)
    return 0


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio

    ensure_utf8_stdio()      # 直跑打印 ✓⚠→，不兜底会撞 cp936（docs/143 修复 #6）
    sys.exit(main())
