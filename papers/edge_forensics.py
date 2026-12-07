"""单格边长比取证：G6 报「skin p99.9 5.64x（hand_L_02）」时，到底是哪条边、被谁拉的。

做法：摆一格姿势（默认 DEF-upper_arm.L +60°），逐顶点算伸长比，取超线最狠的 N 条边，
打印：所在件、边长、比值、两端顶点的主权重骨 / 骨数 / 权重和、该顶点到其主骨的距离。

用法：blender -b <blend> -P edge_forensics.py -- [--bone DEF-upper_arm.L] [--x 60] [--z 0] [--limit 2] [--top 8]
"""
import bpy, sys, math
import numpy as np
from mathutils import Vector

sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck")
import pose_sweep as ps  # noqa: E402


def _arg(n, d):
    return sys.argv[sys.argv.index("--") + 1:] and (
        sys.argv[sys.argv.index("--") + 1 + sys.argv[sys.argv.index("--") + 1:].index(n) + 1]
        if n in sys.argv[sys.argv.index("--") + 1:] else d)


argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
def g(n, d):
    return argv[argv.index(n) + 1] if n in argv else d

BONE = g("--bone", "DEF-upper_arm.L")
AX = float(g("--x", "60"))
AZ = float(g("--z", "0"))
LIMIT = float(g("--limit", "2.0"))
TOPN = int(g("--top", "10"))

arm_objs = [o for o in bpy.data.objects if o.type == "ARMATURE"]
arm = max(arm_objs, key=lambda x: sum(
    len(m.data.vertices) for m in bpy.data.objects
    if m.type == "MESH" and any(mm.type == "ARMATURE" and mm.object is x for mm in m.modifiers)))
meshes = [o for o in bpy.data.objects if o.type == "MESH"
          and any(m.type == "ARMATURE" and m.object is arm for m in o.modifiers)]
deform = {b.name for b in arm.data.bones if b.use_deform}

def co(o):
    dg = bpy.context.evaluated_depsgraph_get()
    ev = o.evaluated_get(dg)
    me = ev.to_mesh()
    a = np.empty(len(me.vertices) * 3, dtype=np.float32)
    me.vertices.foreach_get("co", a)
    ev.to_mesh_clear()
    mw = np.array(o.matrix_world, dtype=np.float32)
    return a.reshape(-1, 3) @ mw[:3, :3].T + mw[:3, 3]

def seg(p, a, b):
    ab = b - a
    L2 = ab.length_squared
    t = 0.0 if L2 < 1e-12 else max(0.0, min(1.0, (p - a).dot(ab) / L2))
    return (p - (a + ab * t)).length

bones = [(b.name, arm.matrix_world @ b.head_local, arm.matrix_world @ b.tail_local)
         for b in arm.data.bones if b.use_deform]

rows = []
for o in meshes:
    me = o.data
    E = np.array([tuple(e.vertices) for e in me.edges], dtype=np.int32) if len(me.edges) else None
    if E is None or not len(E):
        continue
    rest = co(o)
    base = np.linalg.norm(rest[E[:, 0]] - rest[E[:, 1]], axis=1)
    keep = base >= 0.002
    if not keep.any():
        continue
    E, base = E[keep], base[keep]
    rows.append((o, E, base, rest))

info = [(o.name, [(v.index, sorted(((o.vertex_groups[g.group].name, g.weight) for g in v.groups),
                                       key=lambda kv: -kv[1])) for v in o.data.vertices]) for o, *_ in rows]
INFO = {n: dict(lst) for n, lst in info}

ps._pose2(arm, BONE, AX, AZ)

cand = []
for o, E, base, rest in rows:
    cur = co(o)
    r = np.linalg.norm(cur[E[:, 0]] - cur[E[:, 1]], axis=1) / base
    idx = np.where(r > LIMIT)[0]
    for i in idx:
        a, b = int(E[i, 0]), int(E[i, 1])
        cand.append((float(r[i]), o.name, a, b, float(base[i]), rest[a], rest[b]))
cand.sort(reverse=True)
print("[edge] %s x=%+.0f：超 %.2fx 的边 %d 条（件 %d）" % (BONE, AX, LIMIT, len(cand), len(rows)))
for r, name, a, b, bl, pa, pb in cand[:TOPN]:
    da = INFO.get(name, {}).get(a, [])
    db = INFO.get(name, {}).get(b, [])
    def fmt(name, vi):
        d = [(k, v) for k, v in INFO.get(name, {}).get(vi, []) if k in deform and v > 0]
        s = sum(v for _, v in d)
        return "主骨 %s %.2f｜%d 骨 和%.2f" % (d[0][0] if d else "-", d[0][1] if d else 0,
                                              len(d), s)

print("[edge] %s x=%+.0f：超 %.2fx 的边 %d 条（件 %d）" % (BONE, AX, LIMIT, len(cand), len(rows)))
for r, name, a, b, bl, pa, pb in cand[:TOPN]:
    print("  %.2fx  %-18s 边长 %.1fmm" % (r, name, bl * 1000))
    print("      A%d %s" % (a, fmt(name, a)))
    print("      B%d %s" % (b, fmt(name, b)))
ps._clear(arm)
