"""批35：全库「顶点归属」普查（core/owner.py 契约）。

把侧别/裙/体量三线各自在问的事合成四个判词：OK / BLEED（权重域越界）/ SIDE / UNDECIDED。
每件报计数 + BLEED 命中率 + 越界顶点的主导骨 top，用于验证契约在健康件上不红、在坏件上抓得住。

用法：blender -b --factory-startup -P probe_b35_ownership.py -- --list 清单 [--json out]
"""

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from proc_io import write_json  # noqa: E402
import json
import os
import sys
from collections import Counter

import bpy
import numpy as np

from core.owner import GAP_MM, classify
from core.side import (center_bones, geo_side_2d, hip_halfwidth, side_axis,
                       side_of_english, side_of_name)

K_SEAM = 0.30


def _frame(arm, english=False):
    heads = {b.name: (b.head_local.x * 1000.0, b.head_local.y * 1000.0) for b in arm.data.bones}
    axis, mid, pairs = side_axis(heads, english)
    if axis is None:
        return None
    hw = hip_halfwidth(heads, axis, mid, english)
    eps = K_SEAM * hw if hw else 5.0
    band = max(15.0, 0.5 * hw) if hw else 15.0
    return {"axis": axis, "mid": mid, "eps": eps, "center": center_bones(heads, axis, mid, band)}


def census(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=path)
    rec = {"asset": os.path.basename(path), "path": path}
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if not arms:
        rec["skip"] = "NO_RIG"
        return rec
    arm = max(arms, key=lambda o: len(o.data.bones))
    eng = False
    if len({side_of_name(b.name) for b in arm.data.bones if side_of_name(b.name)}) < 2:
        eng = True
    fr = _frame(arm, eng)
    if fr is None:
        rec.update(skip="NO_AXIS")
        return rec
    segs = {}
    for b in arm.data.bones:
        if not b.name.startswith(("DEF-", "mixamorig:", "Bone")):
            continue
        segs[b.name] = (np.array([b.head_local.x, b.head_local.y, b.head_local.z]) * 1000.0,
                        np.array([b.tail_local.x, b.tail_local.y, b.tail_local.z]) * 1000.0)
    if not segs:
        rec.update(skip="NO_DEF_SEG")
        return rec
    parent_of = {b.name: (b.parent.name if b.parent else None) for b in arm.data.bones}

    def side_fn(n):
        return side_of_name(n) or (side_of_english(n) if eng else None)
    tot = Counter()
    bleed_bones = Counter()
    tot_gap = []
    for ob in [o for o in bpy.data.objects if o.type == "MESH"
               and any(m.type == "ARMATURE" for m in o.modifiers)]:
        names = [g.name for g in ob.vertex_groups]
        if not names:
            continue
        W = np.zeros((len(ob.data.vertices), len(names)))
        for i, v in enumerate(ob.data.vertices):
            for g in v.groups:
                W[i, g.group] = g.weight
        mw = ob.matrix_world
        pts = np.array([[(mw @ v.co).x * 1000.0, (mw @ v.co).y * 1000.0,
                         (mw @ v.co).z * 1000.0] for v in ob.data.vertices])
        geo = geo_side_2d(pts[:, :2], fr["mid"], fr["axis"], fr["eps"])
        for n in fr["center"]:
            pass
        r = classify(pts, W, names, segs, side_fn, geo, parent_of=parent_of)
        for k in ("ok", "bleed", "side", "undecided"):
            tot[k] += r[k]
        tot["verts"] += len(pts)
        for name, cnt in Counter(r["_dom_name"][r["_bleed"]]).most_common(5):
            bleed_bones[name] += cnt
        if r["bleed"]:
            tot_gap.append(float(np.median(r["_gap"][r["_bleed"]])))
    rec.update(**tot, gap_p50=(round(float(np.median(tot_gap)), 1) if tot_gap else None),
               top_bleed=bleed_bones.most_common(5),
               bleed_pct=round(100.0 * tot["bleed"] / max(1, tot["verts"]), 3))
    return rec


def main(argv):
    a = list(argv)
    paths, out = [], None
    while a:
        t = a.pop(0)
        if t == "--list":
            paths += [l.strip() for l in open(a.pop(0)) if l.strip()]
        elif t == "--json":
            out = a.pop(0)
        else:
            paths.append(t)
    here = os.path.dirname(os.path.abspath(__file__))
    fixed = []
    for p in paths:
        if not os.path.isabs(p) and not os.path.exists(p):
            for base in ("", os.path.dirname(here)):
                q = os.path.join(base, p)
                if os.path.exists(q):
                    p = q
                    break
        fixed.append(p)
    res = []
    for p in fixed:
        try:
            res.append(census(p))
        except Exception as e:
            res.append({"asset": os.path.basename(p), "skip": "ERROR", "err": str(e)[:160]})
    if out:
        write_json(out, {"gap_mm": GAP_MM, "assets": res}, indent=1)
    print("OWNER " + json.dumps(res, ensure_ascii=False)[:400])


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
