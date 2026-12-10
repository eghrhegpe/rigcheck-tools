"""wclean_cross：清两类串权再归一——① 对侧骨（左顶点上的 .R 权重）② 手指骨跑到腿上的权重。

依据：2026-12-10 找接缝单点时，最差边的权重组合里反复出现三种异物：
  - 居家服 L：DEF-shin.R 0.14–0.18；
  - congyu_jindoufu R：DEF-shin.L.001 0.16；
  - luhua：DEF-f_index.03.L / DEF-f_middle.03.R 落在小腿顶点上。
它们都不是「过渡带宽窄」问题，是骨头影响串到了别处，归一后重新量。

用法：blender -b --factory-startup -P wclean_cross.py -- <blend> <out.blend> [--mm-drop 60]
"""
import sys

import re

import bpy

SIDE_RE = re.compile(r"\.(L|R)(\.|$)")   # 覆盖 DEF-shin.R.001 这种带 .001 的辅助骨

argv = sys.argv[sys.argv.index("--") + 1:]
SRC = argv[0]
OUT = None if "--count-only" in argv else argv[1]
COUNT_ONLY = OUT is None
CENTER_MM = 5.0        # |x| 小于这个值视作中线，不做跨侧判定
FAR_MM = 200.0         # 手指骨离顶点超过这个距离就判「跑偏」

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda a: len(a.data.bones))
meshes = [o for o in bpy.data.objects if o.type == 'MESH'
          and (o.parent == arm or any(m.type == 'ARMATURE' and m.object == arm for m in o.modifiers))]
heads = {b.name: (arm.matrix_world @ b.head_local).copy() for b in arm.data.bones}
used = {"cross": 0, "finger": 0, "verts": 0}
for m in meshes:
    names = {g.index: g.name for g in m.vertex_groups}
    MW = m.matrix_world
    for v in m.data.vertices:
        p = MW @ v.co
        side = None
        if p.x > CENTER_MM / 1000.0:
            side = "L"
        elif p.x < -CENTER_MM / 1000.0:
            side = "R"
        drop = []
        for g in v.groups:
            name = names.get(g.group)
            if not name or g.weight <= 0.001:
                continue
            if SIDE_RE.search(name):
                if side and SIDE_RE.search(name).group(1) != side:
                    drop.append((g.group, name, "cross"))
                    continue
            if name.startswith(("DEF-f_", "DEF-thumb", "DEF-p_")):
                h = heads.get(name)
                if h is not None and (MW @ v.co - MW @ h).length * 1000 > FAR_MM:
                    drop.append((g.group, name, "finger"))
        if not drop:
            continue
        grp = {g.group: g.weight for g in v.groups}
        for gi, name, kind in drop:
            used[kind] += 1
            grp.pop(gi, None)
        total = sum(grp.values())
        if total <= 1e-6:
            continue
        for gi in list({g.group for g in v.groups}):
            g = m.vertex_groups[gi]
            w = grp.get(gi, 0.0)
            g.add([v.index], w / total, 'REPLACE')
        used["verts"] += 1
print("WCLEAN", used)
if not COUNT_ONLY:
    bpy.ops.wm.save_as_mainfile(filepath=OUT)
