"""split_piece_split.py — piece_split：在 Tripo 的 part 之上派生一层 `piece`（语义件），不改几何、不改权重。

为什么需要：Tripo 的 103 件粒度呈双峰——12 件占 69% 顶点，29 件不足 50 顶点；
而且 P1/P2 跨 z 0.01–0.62（踝→腰）、P4 跨 0.46–0.80（腰→肩）、P5/P6 跨肘，
腰区被切成三件（P1 39% hips / P2 24% / P4 40%），P1 甚至左右混在一起。
上一轮"髋带污染裙"就是这件事的后果：按 part 定策略无从谈起。

piece = (part, zone, side)：
  zone 用「主导骨」判（不是纯 z），所以肘/腕这种横着的关节也能切；
  side 用主导骨后缀判，没有再退回最近肢骨，不看 y 符号。
用法：blender -b --factory-startup -P split/split_piece_split.py -- <blend> <out.json>
"""
import json
import os
import sys

import bpy
import numpy as np
import os as _os, sys as _sys  # noqa: E402  （Blender -P 下脚本目录不在 sys.path）
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from core.cli import payload as _argv  # noqa: E402
from core.weight import group_name_map  # noqa: E402
from rigcheck_util import write_json  # noqa: E402
from riglib import pick_biggest_mesh  # noqa: E402
from core.scene_boot import pick_largest_armature  # noqa: E402

argv = _argv()
SRC, OUT = argv[0], argv[1]

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = pick_largest_armature()
mesh = pick_biggest_mesh([o for o in bpy.data.objects if o.type == 'MESH'])
me = mesh.data
gi = group_name_map(mesh)
co = np.array([v.co[:] for v in me.vertices], dtype=np.float64)
H = float(co[:, 2].max() - co[:, 2].min())

nv = len(me.vertices)
part = np.zeros(nv, dtype=np.int64)
me.attributes["part"].data.foreach_get("value", part)

dom, ro = [], np.zeros(nv)
for v in me.vertices:
    if v.groups:
        g = max(v.groups, key=lambda x: x.weight)
        dom.append(gi.get(g.group, "?"))
        ro[v.index] = g.weight
    else:
        dom.append("?")
dom = np.array(dom)

# 每根骨 → 部位区（按骨名归类，别按 z，横向关节才能切）
def zone_of(bone, z):
    if bone.startswith("h") and "_" in bone:
        return "hair"
    n = bone.lower()
    for key, zname in (("thigh", "thigh"), ("shin", "shin"), ("foot", "foot"), ("toe", "foot"),
                       ("upper_arm", "uarm"), ("forearm", "farm"), ("hand", "hand"),
                       ("clavicle", "clav")):
        if key in n:
            return zname
    if "head" in n:
        return "head"
    if "neck" in n:
        return "neck"
    if "chest" in n:
        return "chest"
    if "spine" in n:
        return "chest" if z > 0.62 else "waist"
    if "hips" in n:
        return "pelvis" if z > 0.52 else "waist"
    return "misc"


def side_of(bone):
    if bone.endswith(".L"):
        return "L"
    if bone.endswith(".R"):
        return "R"
    return "C"


def sd_of(k):
    return k.rsplit("-", 1)[-1]


pieces = {}
for i in range(nv):
    zn = zone_of(dom[i], co[i, 2])
    sd = side_of(dom[i]) if zn in ("thigh", "shin", "foot", "uarm", "farm", "hand", "clav", "hair") else "C"
    k = f"P{int(part[i]):03d}-{zn}-{sd}"
    pieces.setdefault(k, []).append(i)

# 二次细化：piece 若仍跨 >0.2H，就在 z 中位数处切成两半，递归到不超
def refine(k, ids, depth=0):
    ids = np.array(ids)
    z = co[ids, 2]
    if depth >= 3 or (z.max() - z.min()) / H <= 0.20:
        return {k: ids.tolist()}
    m = float(np.median(z))
    lo, hi = ids[z <= m], ids[z > m]
    out = {}
    if len(lo):
        out.update(refine(k + "a", lo.tolist(), depth + 1))
    if len(hi):
        out.update(refine(k + "b", hi.tolist(), depth + 1))
    return out


refined = {}
for k, ids in pieces.items():
    refined.update(refine(k, ids))
pieces = refined

rows = []
for k, ids in pieces.items():
    ids = np.array(ids)
    z = co[ids, 2]
    y = co[ids, 1]
    wmass = {}
    for i in ids:
        wmass[dom[i]] = wmass.get(dom[i], 0) + 1
    tot = sum(wmass.values())
    top = max(wmass.values()) / tot
    rows.append(dict(piece=k, verts=int(len(ids)),
                     z=[round(float(z.min()), 3), round(float(z.max()), 3)],
                     span=round(float((z.max() - z.min()) / H), 3),
                     impurity=round(1.0 - top, 3),
                     cross_side=(sd_of(k) != "C") and bool((y > 0.02).any() and (y < -0.02).any()),
                     top_bone=max(wmass, key=wmass.get),
                     rigid_share=round(float((ro[ids] > 0.98).mean()), 2)))

rows.sort(key=lambda r: (-r["verts"]))
write_json(OUT, dict(src=os.path.basename(SRC), H=round(H, 3), groups=len(rows), detail=rows), indent=1)

print("PIECE pieces=%d  impure>0.35: %d  span>0.25: %d  cross_side: %d  <50v: %d" % (
    len(rows), sum(1 for r in rows if r["impurity"] > 0.35),
    sum(1 for r in rows if r["span"] > 0.25),
    sum(1 for r in rows if r["cross_side"]),
    sum(1 for r in rows if r["verts"] < 50)))
for r in rows[:12]:
    print("  %-16s v=%5d z=%.2f-%.2f span=%.2f imp=%.2f %s%s" % (
        r["piece"], r["verts"], r["z"][0], r["z"][1], r["span"], r["impurity"],
        r["top_bone"], " CROSS" if r["cross_side"] else ""))
print("PIECE wrote " + OUT)
