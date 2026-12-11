"""wfold_helper：把 DEF-*.001 辅助骨的权重整段折进同主骨，再归一。

用途：验证「同一块肉被主骨与 .001 辅助骨两套旋转同时拉」是不是接缝单点的病根。
只处理名字形如 DEF-x.L.001 → DEF-x.L 的成对关系；没有主骨组可折的跳过。
用法：blender -b --factory-startup -P wfold_helper.py -- <blend> <out.blend> [--count-only]
"""
import re
import sys

import bpy

argv = sys.argv[sys.argv.index("--") + 1:]
SRC = argv[0]
OUT = None if "--count-only" in argv else argv[1]
HELPER = re.compile(r"^(.+)\.001\.(L|R)$")   # DEF-shin.L.001 这种是 .L.001 结尾
HELPER2 = re.compile(r"^(DEF-[^.]+)\.(L|R)\.001$")

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda a: len(a.data.bones))
meshes = [o for o in bpy.data.objects if o.type == 'MESH'
          and (o.parent == arm or any(m.type == 'ARMATURE' and m.object == arm for m in o.modifiers))]
folded = folded_w = 0
for m in meshes:
    names = {g.index: g.name for g in m.vertex_groups}
    pairs = {}
    for gi, name in names.items():
        mm = HELPER2.match(name) or HELPER.match(name)
        if not mm:
            continue
        base = mm.group(1) + "." + mm.group(2) if mm.re is HELPER else None
        if mm.re is HELPER2:
            base = mm.group(1) + "." + mm.group(2)
        else:
            base = mm.group(1) + "." + mm.group(2)
        g = m.vertex_groups.get(base)
        if g is not None:
            pairs[gi] = g.index
    if not pairs:
        continue
    for v in m.data.vertices:
        got = {}
        for gr in v.groups:
            if gr.group in pairs and gr.weight > 0:
                got[pairs[gr.group]] = got.get(pairs[gr.group], 0.0) + gr.weight
                m.vertex_groups[gr.group].add([v.index], 0.0, 'REPLACE')
                folded_w += gr.weight
                folded += 1
        if not got:
            continue
        total = sum(gr.weight for gr in v.groups)
        if total <= 1e-6:
            continue
        for base_gi, w in got.items():
            m.vertex_groups[base_gi].add([v.index], w, 'ADD')
        for gr in v.groups:
            m.vertex_groups[gr.group].add([v.index], gr.weight / total, 'REPLACE')
print("WFOLD", {"entries": folded, "weight_sum": round(folded_w, 1), "meshes": len(meshes)})
if OUT:
    bpy.ops.wm.save_as_mainfile(filepath=OUT)
