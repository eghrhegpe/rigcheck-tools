# -*- coding: utf-8 -*-
"""ref_proportions.py — 同类参考件的"可见比例"对照（只用几何，不碰绑定）

用户的话：别拿烂绑定折腾。所以这里只吃**未绑定的生成源网格**（.obj 原样），
量的是外轮廓围长比例（臀/腰），不含任何权重、骨架、动作——绑定好坏进不来。

口径：全体顶点（含衣）的角分箱围长，按 %H 归一化后在同一批高度取数，
输出 hip(≤0.56H 最大) / waist(0.56–0.66H 最小) 与其比。不同身高、不同角色可直接比。

用法：blender -b -P ref_proportions.py -- a.obj b.obj ... [--json out.json]
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from proc_io import write_json  # noqa: E402
import bpy
import sys
import json
import os

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, HERE)
from core.cli import payload as _argv  # noqa: E402
from tools.body import body_metrics as BM


def one(path):
    o = BM.load(path)
    co = [o.matrix_world @ v.co for v in o.data.vertices]
    z0, z1 = min(c.z for c in co), max(c.z for c in co)
    H = z1 - z0
    idx = list(range(len(co)))
    rows = []
    for pct in (0.46, 0.48, 0.50, 0.52, 0.54, 0.56, 0.58, 0.60, 0.62, 0.64):
        g = BM.girth(o, idx, z0 + pct * H, half=0.05 * H)
        if g:
            rows.append((pct, g * 1000))
    if not rows:
        return None
    hip = max([r for r in rows if r[0] <= 0.56], key=lambda r: r[1])
    wa = min([r for r in rows if 0.56 <= r[0] <= 0.66] or rows, key=lambda r: r[1])
    return dict(file=os.path.basename(path), H=round(H, 3), n=len(co),
                hip=dict(pct=hip[0], mm=round(hip[1])), waist=dict(pct=wa[0], mm=round(wa[1])),
                ratio=round(hip[1] / wa[1], 3), rows=[(r[0], round(r[1])) for r in rows])


def main():
    argv = _argv()
    out = argv[argv.index("--json") + 1] if "--json" in argv else None
    files = [x for x in argv if not x.startswith("--") and x != out]
    res = []
    for p in files:
        try:
            r = one(p)
        except Exception as e:
            print("SKIP %s (%s)" % (os.path.basename(p), e))
            continue
        if r:
            res.append(r)
            print("REF %-42s H=%.3f 臀=%.0f@%.2f 腰口=%.0f@%.2f 臀/腰=%.2f" % (
                r["file"], r["H"], r["hip"]["mm"], r["hip"]["pct"],
                r["waist"]["mm"], r["waist"]["pct"], r["ratio"]))
    if out:
        write_json(out, res, indent=1)


if __name__ == "__main__":
    main()
