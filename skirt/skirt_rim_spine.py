"""skirt_rim_spine：只给裙口一圈（z 窗口 + hips 主导）少量 spine 份额，缓解弯腰时衣身沉进裙子。

背景（ADR §二十.203）：v17 用位置连续场治好了腰线撕裂，但弯腰 45+15° 后衣身下摆沉进裙口、
裙口后沿翘起。裙是 hips 刚体，衣身弯下去必然互穿。本支只动裙口上沿一圈，按 z 的 smoothstep
把 hips 份额转给 spine（0→MAX），不动裙褶主体，也不做整片渐变（§二十.194 那条已否决）。

用法：blender -b --factory-startup -P skirt_rim_spine.py -- <in.blend> <out.blend>
      [--parts 7,43,44,45,65,66,68,69,70] [--z0 0.490 --z1 0.545] [--max 0.50] [--dry]
"""
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
SRC, OUT = argv[0], argv[1] if len(argv) > 1 else argv[0]


def opt(name, default):
    if name not in argv:
        return default
    i = argv.index(name) + 1
    return type(default)(argv[i])


PARTS = {int(x) for x in opt("--parts", "7,43,44,45,65,66,68,69,70").split(",") if x}
Z0 = opt("--z0", 0.490)
Z1 = opt("--z1", 0.545)
MAX = opt("--max", 0.50)
DRY = "--dry" in argv

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda a: len(a.data.bones))
meshes = [o for o in bpy.data.objects if o.type == 'MESH' and o.vertex_groups
          and any(m.type == 'ARMATURE' and m.object == arm for m in o.modifiers)]
obj = max(meshes, key=lambda o: len(o.data.vertices))
me = obj.data
M = obj.matrix_world
N = len(me.vertices)
co = np.array([(M @ v.co)[:] for v in me.vertices], dtype=np.float64)
part = np.array([d.value for d in me.attributes["part"].data])
gh = obj.vertex_groups["DEF-hips"].index
gs = obj.vertex_groups["DEF-spine"].index
wh = np.zeros(N)
ws = np.zeros(N)
for v in me.vertices:
    for g in v.groups:
        if g.group == gh:
            wh[v.index] = g.weight
        elif g.group == gs:
            ws[v.index] = g.weight

z = co[:, 2]
t = np.clip((z - Z0) / max(1e-6, Z1 - Z0), 0.0, 1.0)
f = MAX * (t * t * (3.0 - 2.0 * t))          # 口沿 0 → MAX
sel = np.isin(part, list(PARTS)) & (wh > 0.85) & (z > Z0) & (z < Z1) & (f > 1e-4)
move = f * wh * sel
print("SR parts=%s z %.3f-%.3f max=%.2f  verts=%d  moved hips total=%.1f (avg %.3f)" % (
    sorted(PARTS), Z0, Z1, MAX, int(sel.sum()), float(move.sum()),
    float(move.sum() / max(1, int(sel.sum())))))
if sel.any():
    print("SR z range of touched %.4f-%.4f  part counts %s" % (
        float(z[sel].min()), float(z[sel].max()),
        {int(p): int((part[sel] == p).sum()) for p in sorted(PARTS) if (part[sel] == p).any()}))
if DRY:
    raise SystemExit(0)

vg_h = obj.vertex_groups["DEF-hips"]
vg_s = obj.vertex_groups["DEF-spine"]
idx = np.where(sel)[0]
vg_h.remove([int(i) for i in idx])
vg_s.remove([int(i) for i in idx])
for i in idx:
    i = int(i)
    vg_h.add([i], float(wh[i] - move[i]), 'REPLACE')
    tot = float(wh[i] + ws[i])
    vg_s.add([i], float(min(tot, ws[i] + move[i])), 'REPLACE')
bpy.context.view_layer.update()
bpy.ops.wm.save_as_mainfile(filepath=OUT)
print("SR wrote", OUT)
