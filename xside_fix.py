"""xside_fix：把「站在这一侧、却带着另一侧骨权重」的腿部顶点，镜像迁移到本侧同名骨。
不是清零（清零会掉权重），是 .L<->.R 同名互换 + 归一化，因此权重和守恒。
用法：blender -b --factory-startup -P xside_fix.py -- <blend> <out.blend> [mid_x_mm]
不带 mid_x 时用两脚质心中点自动定中轴（该件身体不在 x=0，硬用 0 会切到脚上）。
"""
import bpy
import sys
import numpy as np
from mathutils import Matrix

a = sys.argv[sys.argv.index("--") + 1:]
SRC, OUT = a[0], a[1]
MID = float(a[2]) if len(a) > 2 else None
bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda x: len(x.data.bones))
ob = max([o for o in bpy.data.objects if o.type == 'MESH' and any(m.type == 'ARMATURE' for m in o.modifiers)],
         key=lambda o: len(o.data.vertices))
MW = ob.matrix_world
P = np.array([(MW @ v.co)[:] for v in ob.data.vertices]) * 1000.0
gi = {g.name: g.index for g in ob.vertex_groups}

if MID is None:
    cx = {}
    for s in ("L", "R"):
        w = np.zeros(len(ob.data.vertices))
        i = gi.get("DEF-foot.%s" % s)
        for v in ob.data.vertices:
            for g in v.groups:
                if g.group == i:
                    w[v.index] = g.weight
        m = w > 0.5
        cx[s] = P[m, 0].mean() if m.any() else np.nan
    MID = float(np.nanmean([cx["L"], cx["R"]]))
print("XSIDE mid_x %.1f mm" % MID)

LEG = ("thigh", "shin", "foot", "toe")
moved = 0
reverted = [0]
wsum_before = []
for v in ob.data.vertices:
    x = (MW @ v.co).x * 1000.0
    geo = "L" if x > MID else "R"
    if abs(x - MID) < 3.0:
        continue                      # 中轴附近不判侧，避免翻来覆去
    items = [(ob.vertex_groups[g.group].name, g.weight) for g in v.groups]
    items_sum = sum(w for _, w in items)
    wsum_before.append(sum(w for _, w in items))
    changed = False
    for nm, w in items:
        if not any(k in nm for k in LEG):
            continue
        if nm.endswith(".L") or nm.endswith(".R"):
            cur = nm[-1]
            if cur == geo:
                continue
            tgt = nm[:-1] + geo
            if tgt not in gi:
                continue
            ob.vertex_groups[gi[tgt]].add([v.index], w, 'REPLACE')
            ob.vertex_groups[gi[nm]].remove([v.index])
            changed = True
    if changed:
        tot2 = sum(g.weight for g in v.groups)
        if tot2 < 1e-6:                      # 对侧同名骨不存在的极少数顶点：整体回滚，绝不留零权重
            for nm, w in items:
                ob.vertex_groups[gi[nm]].add([v.index], w, 'REPLACE')
                for g in v.groups:
                    if ob.vertex_groups[g.group].name != nm and ob.vertex_groups[g.group].name.endswith(geo):
                        pass
            reverted[0] += 1
            continue
        if abs(tot2 - items_sum) > 1e-6:     # 只在被改动的顶点上还原原权重和，避免全局归一污染别处
            k = items_sum / tot2
            for g in v.groups:
                ob.vertex_groups[g.group].add([v.index], g.weight * k, 'REPLACE')
        moved += 1
print("XSIDE moved_verts %d" % moved)

print("XSIDE reverted_zero %d" % reverted[0])
wsum = np.array([sum(g.weight for g in v.groups) for v in ob.data.vertices])
print("XSIDE wsum_after min %.4f max %.4f zero %d" % (wsum.min(), wsum.max(), int((wsum < 1e-6).sum())))
bpy.ops.wm.save_as_mainfile(filepath=OUT)
