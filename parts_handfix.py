"""手区接管：交付件手部权重被 spine.006 稀释到 0.2，这里按"到手骨段的距离"做接管斜坡。
用法: blender -b -P _rigcheck/parts_handfix.py -- <in.blend> <out.blend> [--full 0.35] [--fade 1.3]
"""
import bpy, sys, math
from mathutils import Vector
A = sys.argv[sys.argv.index("--") + 1:]
IN, OUT = A[0], A[1]
FULL = float(A[A.index("--full") + 1]) if "--full" in A else 0.35
FADE = float(A[A.index("--fade") + 1]) if "--fade" in A else 1.3

bpy.ops.wm.open_mainfile(filepath=IN)
o = bpy.data.objects["Body"]
rig = o.find_armature()
MW, RW = o.matrix_world, rig.matrix_world
gi = {g.index: g.name for g in o.vertex_groups}
G = {g.name: g for g in o.vertex_groups}
W = []
for v in o.data.vertices:
    W.append({gi.get(ge.group, ""): ge.weight for ge in v.groups if ge.weight > 0})

def segdist(p, a, b):
    ab = b - a; t = max(0.0, min(1.0, (p - a).dot(ab) / ab.length_squared))
    return (p - (a + ab * t)).length

touch = 0
for side in "LR":
    hb = rig.data.bones["DEF-hand." + side]
    a, b = RW @ hb.head_local, RW @ hb.tail_local
    L = (b - a).length
    for i, v in enumerate(o.data.vertices):
        p = MW @ v.co
        d = segdist(p, a, b)
        t = 1.0 if d <= FULL * L else max(0.0, 1.0 - (d - FULL * L) / ((FADE - FULL) * L))
        if t <= 0:
            continue
        cur = W[i]
        hand = cur.get("DEF-hand." + side, 0.0)
        if t <= hand:
            continue
        rest = {k: w for k, w in cur.items() if k != "DEF-hand." + side}
        s = sum(rest.values()) or 1.0
        scale = (1.0 - t) / s
        W[i] = {k: w * scale for k, w in rest.items()}
        W[i]["DEF-hand." + side] = t
        touch += 1

for g in G.values():
    g.remove(list(range(len(o.data.vertices))))
bad = 0
for i, d in enumerate(W):
    items = sorted(d.items(), key=lambda kv: -kv[1])[:4]
    s = sum(v for _, v in items) or 1.0
    if s <= 0: bad += 1; continue
    for k, v in items:
        G[k].add([i], v / s, "REPLACE")
print("HF 接管顶点=%d 空=%d" % (touch, bad))
for nm in ("DEF-hand.L", "DEF-hand.R", "DEF-spine.006", "DEF-forearm.L"):
    a = sorted(d.get(nm, 0) for d in W if d.get(nm, 0) > 0)
    print("HF %-14s n=%5d max=%.2f p50=%.2f >0.5=%4d" % (nm, len(a), a[-1] if a else 0, a[len(a)//2] if a else 0, sum(1 for x in a if x > 0.5)))
bpy.ops.wm.save_as_mainfile(filepath=OUT); print("OUT", OUT)
