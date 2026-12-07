"""按几何重挂「件名可疑」的件（只读输入，输出另存）。

2026-12-07 芦花实测：`hand_L_02` 名字说手，质心却在胯中线 (0.006,-0.036,0.512)、
宽 14cm；`weight_rebind --fix` 按 hand 白名单把它 86 个顶点分给了左右拇指骨 →
抬臂时 skin p99.9 6.25×（比修前 5.64× 还差）。按几何改挂 spine/pelvis 后 → 1.02×、G6 OK。

用法：blender -b <blend> -P refit_suspect_piece.py -- --out x.blend --part hand_L_02 \
        [--bones spine,pelvis] [--top 2]
"""
import bpy, sys
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def g(n, d):
    return argv[argv.index(n) + 1] if n in argv else d


OUT = g("--out", "")
PART = g("--part", "")
PREFIX = [x for x in g("--bones", "spine,pelvis").split(",") if x]
TOPN = int(g("--top", "2"))
if not OUT or not PART:
    print("用法：-- --out x.blend --part <件名> [--bones spine,pelvis]", file=sys.stderr)
    raise SystemExit(2)

arm = max([o for o in bpy.data.objects if o.type == "ARMATURE"],
          key=lambda x: sum(len(m.data.vertices) for m in bpy.data.objects
                            if m.type == "MESH" and any(mm.type == "ARMATURE" and mm.object is x
                                                        for mm in m.modifiers)))
o = bpy.data.objects.get(PART)
if o is None:
    print(f"找不到件 {PART}", file=sys.stderr)
    raise SystemExit(2)
cand = [b for b in arm.data.bones if b.use_deform and any(k in b.name for k in PREFIX)]
if not cand:
    print(f"没有匹配 {PREFIX} 的形变骨", file=sys.stderr)
    raise SystemExit(2)


def pdist(p, a, b):
    p, a, b = (np.array([float(q[0]), float(q[1]), float(q[2])]) for q in (p, a, b))
    ab = b - a
    den = float((ab * ab).sum())
    t = 0.0 if den < 1e-12 else max(0.0, min(1.0, float(((p - a) * ab).sum()) / den))
    return float(((p - (a + t * ab)) ** 2).sum()) ** 0.5


for v in o.data.vertices:
    for gr in list(v.groups):
        o.vertex_groups[gr.group].remove([v.index])
    p = o.matrix_world @ v.co
    ds = sorted((pdist(p, arm.matrix_world @ b.head_local, arm.matrix_world @ b.tail_local), b.name)
                for b in cand)
    w = [(n, 1.0 / (d ** 4 + 1e-12)) for d, n in ds[:TOPN]]
    s = sum(x for _, x in w)
    for n, x in w:
        (o.vertex_groups.get(n) or o.vertex_groups.new(name=n)).add([v.index], x / s, "REPLACE")
print(f"REFIT {PART} → 骨族 {[b.name for b in cand][:4]}…（{len(cand)} 根，top{TOPN}）")
bpy.ops.wm.save_as_mainfile(filepath=OUT)
print("SAVED", OUT)
