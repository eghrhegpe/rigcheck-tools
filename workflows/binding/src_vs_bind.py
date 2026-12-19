# -*- coding: utf-8 -*-
"""src_vs_bind.py — 同一件「未绑定源」与「绑定件」的形状差异（只量外轮廓）

用途：回答"绑定到底改了多少几何"。不吃权重、不吃骨架，只比两组顶点。

指标（均按各自 H 归一，故免去尺度差）：
  crotch_pct   裆高（复用 body_metrics.leg_columns 的连通性口径，非投影 gap）
  leg_vis      可见腿长 = crotch - z_min
  arm_z        z>0.72H 处的最大 |x|（举手/垂手的判别量）
  dW[z]        逐层剪影宽度差（源 - 绑定），正=绑定变窄

用法：
  blender -b -P src_vs_bind.py -- <src.obj> <bind.blend> [--json out.json] [--sheet out.png]

注意：顶点顺序不可假定一致（实测茉子 25,820 vs 25,817 但逐点位移中位 435mm，
      属顺序错位），故一律走形状统计，不做逐顶点配对。
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from proc_io import write_json  # noqa: E402
import bpy
import sys
import os
import json

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, HERE)
from core.cli import payload as _argv  # noqa: E402
from body import body_metrics as BM


def stats(co):
    zs = [c.z for c in co]
    z0, z1 = min(zs), max(zs)
    H = z1 - z0 if z1 > z0 else 1.0
    t = [(c.z - z0) / H for c in co]
    xs = [abs(c.x) / H for c in co]
    up = [xs[i] for i in range(len(co)) if t[i] > 0.72]
    n = 100
    w = []
    for i in range(n):
        lo, hi = i / n, (i + 1) / n
        seg = [abs(c.x) / H for c in co if lo <= (c.z - z0) / H < hi]
        w.append((max(seg) - min(seg)) if len(seg) > 10 else None)
    return dict(H=H, z0=z0, arm_z=max(up) if up else None, width=w, co=co)


def load_any(path):
    if path.lower().endswith((".obj",)):
        o = BM.load(path)
        return [o.matrix_world @ v.co for v in o.data.vertices]
    bpy.ops.wm.open_mainfile(filepath=path)
    ms = [o for o in bpy.data.objects if o.type == 'MESH']
    ob = max(ms, key=lambda o: len(o.data.vertices))
    return [ob.matrix_world @ v.co for v in ob.data.vertices]


def crotch_of(co):
    """复用 leg_columns：低于 ztest 处为两独立细柱，两柱上端的最小值即裆"""
    zs = [c.z for c in co]
    z0, z1 = min(zs), max(zs)
    H = z1 - z0
    # 粗块：按 z 分层做 1D 聚类，不依赖 islands（obj 常为单块）
    cols = []
    for lo in (0.18, 0.22, 0.26, 0.30, 0.34):
        zt = z0 + lo * H
        seg = [c.x for c in co if zt - 0.01 * H <= c.z < zt + 0.01 * H]
        if len(seg) < 20:
            continue
        seg.sort()
        gaps = [(seg[i + 1] - seg[i], i) for i in range(len(seg) - 1)]
        if not gaps:
            continue
        g, i = max(gaps)
        if g > 0.06 * H and abs((seg[i] + seg[i + 1]) / 2) < 0.10 * H:
            cols.append(lo)
    # 取"仍有分腿"的最高层，其上一层即裆
    if not cols:
        return None
    return max(cols)


def main():
    argv = _argv()
    out = argv[argv.index("--json") + 1] if "--json" in argv else None
    files = [x for x in argv if not x.startswith("--") and x != out]
    if len(files) < 2:
        print("usage: -- <src.obj> <bind.blend>")
        return
    src, bind = files[0], files[1]
    a = load_any(src)
    bpt = load_any(bind)
    sa = stats(a)
    sb = stats(bpt)
    ca, cb = crotch_of(a), crotch_of(bpt)
    d = dict(src=os.path.basename(src), bind=os.path.basename(bind),
             H_src=round(sa["H"], 3), H_bind=round(sb["H"], 3),
             scale=round(sb["H"] / sa["H"], 4),
             crotch_pct_src=ca, crotch_pct_bind=cb,
             leg_vis_src=round(ca, 3) if ca else None,
             leg_vis_bind=round(cb, 3) if cb else None,
             leg_pull=(round(cb / ca, 3) if ca and cb else None),
             arm_z_src=round(sa["arm_z"], 3) if sa["arm_z"] else None,
             arm_z_bind=round(sb["arm_z"], 3) if sb["arm_z"] else None)
    dW = []
    for i in range(len(sa["width"])):
        x, y = sa["width"][i], sb["width"][i]
        dW.append(None if x is None or y is None else round(x - y, 4))
    d["dW"] = dW
    print("SVB " + json.dumps(d, ensure_ascii=False))
    if out:
        write_json(out, d, indent=1)


if __name__ == "__main__":
    main()
