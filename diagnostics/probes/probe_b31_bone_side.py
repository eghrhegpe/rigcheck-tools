"""批31：骨架自己的左右可不可信 —— 骨级侧别核对（core/side 唯一实现）。

批30 的读数全按"骨名 → 侧"求和，前提是**骨名与骨头位置一致**。本批先把这个前提量出来：
每根带侧骨的 head x 落在中轴的哪一侧、和名字对不对。对不上有两种：
  FLIP   整件镜像命名（所有 .L 都在 −x，所有 .R 都在 +x）——判据可以整体翻，不算错
  MIXED  同一族里 L/R 混着来（一半对一半错）——这才是真·骨骼侧别错位

用法：blender -b --factory-startup -P probe_b31_bone_side.py -- --list 清单 [--json out]
"""

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from proc_io import write_json  # noqa: E402
import json
import os
import sys

import bpy
import numpy as np

from core.side import side_axis, side_of_english, side_of_name


_FAM_RE = None


def _family(n):
    """骨族名：把侧别写法抹掉再聚族（`.L`/`_L`/`Left`/`Right` 都抹）。

    首版用"名字里第一个点之前"当族名，mixamo 的 `mixamorig:LeftUpLeg` 每根骨自成一族，
    于是"每族都镜像"这个结论是假的（32 骨里 8 冲突被算成 8 个镜像族）。
    """
    import re
    s = re.sub(r"[._](L|R)(?=([._]|$))", "", n)
    s = re.sub(r"[:_ ](left|right)(?=[A-Z_]|$)", "", s, flags=re.I)
    return s


def census(path, eps=2.0):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=path)
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    rec = {"asset": os.path.basename(path), "path": path}
    if not arms:
        rec["skip"] = "NO_RIG"
        return rec
    arm = max(arms, key=lambda o: len(o.data.bones))
    heads = {b.name: (float(b.head_local.x) * 1000.0, float(b.head_local.y) * 1000.0)
             for b in arm.data.bones}
    tier = "A"
    axis, mid, pairs = side_axis(heads)
    if axis is None:
        tier = "B"
        axis, mid, pairs = side_axis(heads, english=True)
    if axis is None:
        rec.update(tier="C", skip="NO_AXIS")
        return rec
    rec.update(tier=tier, axis=[round(float(v), 3) for v in axis],
               mid_xy=[round(float(v), 1) for v in mid], pairs=int(pairs), bones=len(heads))
    fam = {}
    near = 0
    for n, xy in heads.items():
        s = side_of_name(n) or (side_of_english(n) if tier == "B" else None)
        if not s:
            continue
        proj = float((np.asarray(xy) - np.asarray(mid)) @ np.asarray(axis))
        if abs(proj) < eps:
            near += 1
            continue
        on = "L" if proj > 0 else "R"
        key = _family(n)
        d = fam.setdefault(key, {"L": 0, "R": 0, "bad": []})
        d[s] += 1
        if on != s:
            d["bad"].append(n)
    mixed = {k: v["bad"] for k, v in fam.items() if v["bad"] and (v["L"] and v["R"])}
    flipped = {k: v["bad"] for k, v in fam.items() if v["bad"] and not (v["L"] and v["R"])}
    rec.update(near_axis=near,
               basics=sum(v["L"] + v["R"] for v in fam.values()),
               conflicts=sum(len(v["bad"]) for v in fam.values()),
               mixed_families=len(mixed), flipped_families=len(flipped),
               sample_mixed=(list(mixed.items())[:3]), sample_flipped=(list(flipped.items())[:3]))
    return rec


def main(argv):
    a = list(argv)
    paths, out = [], None
    while a:
        k = a.pop(0)
        if k == "--list":
            paths += [l.strip() for l in open(a.pop(0)) if l.strip()]
        elif k == "--json":
            out = a.pop(0)
        else:
            paths.append(k)
    here = os.path.dirname(os.path.abspath(__file__))
    fixed = []
    for p in paths:
        if not os.path.isabs(p):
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
            res.append({"asset": os.path.basename(p), "path": p, "skip": "ERROR", "err": str(e)[:160]})
    if out:
        write_json(out, {"assets": res}, indent=1)
    print("BONESIDE " + json.dumps(res, ensure_ascii=False)[:300])


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
