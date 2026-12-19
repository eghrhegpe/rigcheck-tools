# -*- coding: utf-8 -*-
"""bone_skeleton_link.py — 把 Tripo 扁平骨架的散根骨挂回语义父骨（不改骨位、不改权重）

Tripo 交付骨架有 11 个根：thigh/pelvis/breast/shoulder/upper_arm 六对外加 spine。
单腿抬起、单臂抬起都正常，但转根/弯腰时腿和臂留在原地（pose_probe 判 ROOT_NO_LEG）。
本工具按语义表补父子边，保持每根骨的 armature-space 矩阵不变，再导出 GLB。

    blender -b -P _rigcheck/bone/bone_skeleton_link.py -- --glb x.glb --out y.glb [--json r.json]
    blender -b -P _rigcheck/bone/bone_skeleton_link.py -- --glb x.glb --dump     # 只报告怎么挂
"""
import sys, os, json, argparse
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.cli import payload as _argv  # noqa: E402
import bpy
from rigcheck_util import write_json  # noqa: E402
from mathutils import Matrix

LINK = [
    (r"^DEF-thigh\.([LR])$",      "DEF-spine"),
    (r"^DEF-pelvis\.([LR])$",     "DEF-spine"),
    (r"^DEF-shoulder\.([LR])$",   "DEF-spine.005"),
    (r"^DEF-upper_arm\.([LR])$",  "DEF-shoulder.{S}"),
    (r"^DEF-breast\.([LR])$",     "DEF-spine.004"),
]

argv = _argv()
ap = argparse.ArgumentParser()
ap.add_argument("--glb", required=True)
ap.add_argument("--out", default="")
ap.add_argument("--dump", action="store_true")
ap.add_argument("--json", default="")
ap.add_argument("--groups", default="all", help="all|legs|arms：分批连线，用于归因")
a = ap.parse_args(argv)

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=a.glb)
arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")

GROUPS = {"legs": ("DEF-thigh", "DEF-pelvis"), "arms": ("DEF-shoulder", "DEF-upper_arm", "DEF-breast")}
allow = None if a.groups == "all" else GROUPS.get(a.groups, ())
plan, skipped = [], []
for b in arm.data.bones:
    if b.parent is not None:
        continue
    if allow is not None and not b.name.startswith(allow):
        continue
    for pat, tpl in LINK:
        import re
        m = re.match(pat, b.name)
        if not m:
            continue
        if "{S}" in tpl:
            tpl = tpl.replace("{S}", m.group(1))
        if tpl in arm.data.bones:
            plan.append((b.name, tpl))
        else:
            skipped.append((b.name, tpl))
        break

print("LINKPLAN %d 条：%s" % (len(plan), plan), file=sys.stderr)
print("LINKSKIP %d 条：%s" % (len(skipped), skipped), file=sys.stderr)

if a.dump or not a.out:
    sys.exit(0)

# 记录补父前每根骨的世界矩阵（armature space），补完必须逐位一致
before = {b.name: b.matrix_local.copy() for b in arm.data.bones}

bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode="EDIT")
eb = arm.data.edit_bones
for child, parent in plan:
    mw = eb[child].matrix.copy()
    eb[child].parent = eb[parent]
    eb[child].use_connect = False
    eb[child].matrix = mw                    # 世界位置不动
bpy.ops.object.mode_set(mode="OBJECT")

worst = 0.0
for b in arm.data.bones:
    if b.name in before:
        d = max(abs(x - y) for r1, r2 in zip(before[b.name], b.matrix_local) for x, y in zip(r1, r2))
        worst = max(worst, d)
print("LINKWORLD max_abs_diff=%.6f" % worst, file=sys.stderr)

bpy.ops.export_scene.gltf(filepath=a.out, export_format="GLB", use_selection=False)
print("LINKED %s -> %s" % (a.glb, a.out), file=sys.stderr)
if a.json:
    write_json(a.json, {'glb': a.glb, 'linked': plan, 'skipped': skipped, 'matrix_diff': worst}, indent=1)
