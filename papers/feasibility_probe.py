"""可行性体检（只读）：G3「材质≥3」与 G2「权重和≥0.9」在本线资产上到底能不能成立。

三问：
  Q1 材质：Tripo 线是不是整模一张图集？件数/材质/图片数各多少。
  Q2 眼件：件名里有没有 eye/iris/pupil/eyelid/lash/brow。
  Q3 权重：分档 <0.9 / <0.85 / <0.8 / <0.5 的顶点占比，最大影响数。

不判、不改，只出数。
用法：blender -b <blend> -P feasibility_probe.py
"""
import bpy, json, sys, collections

out_line = {}

arm_objs = [o for o in bpy.data.objects if o.type == "ARMATURE"]
arm = None
if arm_objs:
    arm = max(arm_objs, key=lambda x: sum(
        len(m.data.vertices) for m in bpy.data.objects
        if m.type == "MESH" and any(mm.type == "ARMATURE" and mm.object is x for mm in m.modifiers)))
meshes = [o for o in bpy.data.objects if o.type == "MESH"
          and arm is not None and any(m.type == "ARMATURE" and m.object is arm for m in o.modifiers)]

mats = set()
for o in meshes:
    for ms in o.material_slots:
        if ms.material:
            mats.add(ms.material.name)
imgs = [i.name for i in bpy.data.images if i.source == "FILE"]
eyes = [o.name for o in meshes if any(k in o.name.lower() for k in
                                      ("eye", "iris", "pupil", "eyelid", "lash", "brow"))]

tot = 0
bins = {"0.5": 0, "0.8": 0, "0.85": 0, "0.9": 0}
infl = collections.Counter()
if arm is not None:
    defs = {b.name for b in arm.data.bones if b.use_deform}
    for m in meshes:
        gn = [g.name for g in m.vertex_groups]
        for v in m.data.vertices:
            tot += 1
            gs = [g for g in v.groups if gn[g.group] in defs and g.weight > 0]
            s = sum(g.weight for g in gs)
            infl[len(gs)] += 1
            for k in bins:
                if s < float(k):
                    bins[k] += 1

print("FEAS|" + json.dumps({
    "arm": arm.name if arm else None, "parts": len(meshes), "verts": tot,
    "materials": len(mats), "images": len(imgs), "mat_names": sorted(mats)[:4],
    "img_names": imgs[:3], "eyes": eyes[:6],
    "below": bins, "pct": {k: round(100.0 * v / max(1, tot), 2) for k, v in bins.items()},
    "max_influences": max(infl) if infl else 0,
}, ensure_ascii=False))
