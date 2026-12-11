"""在既有交付骨架上「换血」：保留骨层级 / 顶点组 / action，只重写形变权重，并补裙发骨。

认领在**无姿态源网格**上算（交付件是垂臂姿态，臂带判据会全错），再用 KD 最近点把
部位标签搬到交付网格；权重则由「只允许本部位的骨」做骨段距离（1/d^p，top4 归一）。
这样指骨、.001 副骨、toe 这些既有骨自动拿到权重，不需要 23→73 的手写映射表。

用法: blender -b -P _rigcheck/parts_rewight.py -- <in.blend> <out.blend> --src <apose.obj>
"""
import bpy, sys, os, math, bmesh
from collections import Counter
from mathutils import Vector
from mathutils.kdtree import KDTree

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts
from parts.reframe import fit

a = sys.argv[sys.argv.index("--") + 1:]
src, dst = a[0], a[1]
SRCOBJ = a[a.index("--src") + 1] if "--src" in a else None
POW = float(os.environ.get('RW_POW', 4))
SMOOTH = int(os.environ.get('RW_SMOOTH', 0))
TOPK = 4


def build(co, edges, n):
    cx = sum(c.x for c in co) / n
    cy = sum(c.y for c in co) / n
    H = max(c.z for c in co) - min(c.z for c in co)
    adj = {}
    for x, y in edges:
        adj.setdefault(x, []).append(y)
        adj.setdefault(y, []).append(x)
    isl, seen = [], set()
    todo = [i for i in range(n)]
    # 用边做连通分量（比面遍历快，且对薄壳一致）
    for s0 in todo:
        if s0 in seen:
            continue
        st = [s0]; seen.add(s0); vs = []
        while st:
            v = st.pop(); vs.append(v)
            for w in adj.get(v, ()):
                if w not in seen:
                    seen.add(w); st.append(w)
        isl.append(vs)
    INFO = []
    for vs in isl:
        zz = [co[i].z for i in vs]; yy = [co[i].y for i in vs]
        INFO.append(dict(vs=vs, n=len(vs), z0=min(zz), z1=max(zz),
                         rm=max(math.hypot(co[i].x - cx, co[i].y - cy) for i in vs),
                         ay=sum(abs(y) for y in yy) / len(yy)))
    ramp = lambda v, lo, hi: max(0.0, min(1.0, (v - lo) / (hi - lo))) if hi != lo else 1.0
    ctx = dict(co=co, n=n, cx=cx, cy=cy, H=H, isl=INFO, ramp=ramp, adj=adj)
    ctx["ref"] = fit(co, n)
    ctx["isl_of"] = {v: k for k, it in enumerate(INFO) for v in it["vs"]}
    return ctx


def claims(ctx):
    taken, part, owner = set(), {}, {}
    for P in parts.PARTS:
        p_ = P()
        for i, sub in p_.claim(ctx, taken).items():
            if i in taken:
                continue
            part[i] = sub; owner[i] = p_.name; taken.add(i)
    return part, owner


bpy.ops.wm.open_mainfile(filepath=src)
o = max([x for x in bpy.data.objects if x.type == "MESH"], key=lambda x: len(x.data.vertices))
rig = [x for x in bpy.data.objects if x.type == "ARMATURE"][0]
me = o.data
co = [o.matrix_world @ v.co for v in me.vertices]
n = len(co)

if SRCOBJ:
    before = set(bpy.data.objects)
    bpy.ops.wm.obj_import(filepath=SRCOBJ)
    so = max([x for x in bpy.data.objects if x not in before and x.type == "MESH"],
             key=lambda x: len(x.data.vertices))
    bm2 = bmesh.new(); bm2.from_mesh(so.data)
    bmesh.ops.remove_doubles(bm2, verts=bm2.verts, dist=1e-5)
    bm2.to_mesh(so.data); bm2.free(); so.data.update()
    sco = [so.matrix_world @ v.co for v in so.data.vertices]
    sctx = build(sco, [(e.vertices[0], e.vertices[1]) for e in so.data.edges], len(sco))
    spart, sowner = claims(sctx)
    print("SRC n=%d claim=%s" % (len(sco), dict(Counter(sowner.values()))))
    kd = KDTree(len(sco))
    for i, c in enumerate(sco):
        kd.insert(c, i)
    kd.balance()
    part, owner = {}, {}
    for i in range(n):
        _, si, _ = kd.find(co[i])
        if si in sowner:
            part[i] = spart[si]; owner[i] = sowner[si]
    bpy.data.objects.remove(so, do_unlink=True)   # 源网格只做标签来源，不许留在成品里
    print("SRC removed, objects=%d" % len(bpy.data.objects))
else:
    ctx = build(co, [(e.vertices[0], e.vertices[1]) for e in me.edges], n)
    part, owner = claims(ctx)
print("XFR n=%d claim=%s unlabeled=%d" % (n, dict(Counter(owner.values())), n - len(owner)))

H = max(c.z for c in co) - min(c.z for c in co)
ref = fit(co, n)
z1 = max(c.z for c in co)

NEW = [("DEF-skirt", (0, 0, ref.z_hip + 0.16 * H), (0, 0, ref.z_hem), "DEF-spine"),
       ("DEF-hair", (0.01, 0, z1 - 0.14 * H), (0.0, 0, ref.z_hip + 0.15 * H), "DEF-spine.006"),
       ("DEF-hair.L", (0.01, 0.03 * ref.y_arm_max, z1 - 0.16 * H), (0.01, 0.05 * ref.y_arm_max, ref.z_hip + 0.12 * H), "DEF-spine.006"),
       ("DEF-hair.R", (0.01, -0.03 * ref.y_arm_max, z1 - 0.16 * H), (0.01, -0.05 * ref.y_arm_max, ref.z_hip + 0.12 * H), "DEF-spine.006")]
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="EDIT")
eb = rig.data.edit_bones
for nm, h, t, par in NEW:
    if nm in eb:
        continue
    b = eb.new(nm); b.head = Vector(h); b.tail = Vector(t); b.parent = eb.get(par); b.use_deform = True
bpy.ops.object.mode_set(mode="OBJECT")
print("BONES", len(rig.data.bones))

allnames = {b.name for b in rig.data.bones}


def fingers(s):
    out = ["DEF-palm.0%d.%s" % (k, s) for k in (1, 2, 3, 4)]
    out += ["DEF-%s.%02d.%s" % (f, k, s) for f in ("f_index", "f_middle", "f_ring", "f_pinky") for k in (1, 2, 3)]
    out += ["DEF-thumb.%02d.%s" % (k, s) for k in (1, 2, 3)]
    return [x for x in out if x in allnames]


def allow(pn, sub):
    if pn == "hair":
        return ["DEF-hair", "DEF-hair.L", "DEF-hair.R"]
    if pn == "skirt":
        return ["DEF-skirt", "DEF-pelvis.L", "DEF-pelvis.R"]
    if pn == "headneck":
        return ["DEF-spine.006"] if sub == "head" else ["DEF-spine.005", "DEF-spine.004"]
    if pn == "torso":
        return ["DEF-spine", "DEF-spine.001", "DEF-spine.002", "DEF-spine.003",
                "DEF-spine.004", "DEF-spine.005", "DEF-pelvis.L", "DEF-pelvis.R"]
    if pn == "arm":
        s = sub[-1]
        return [x for x in ("DEF-shoulder." + s, "DEF-upper_arm." + s, "DEF-upper_arm." + s + ".001",
                            "DEF-forearm." + s, "DEF-forearm." + s + ".001", "DEF-hand." + s) if x in allnames] + fingers(s)
    if pn == "leg":
        s = sub[-1]
        return [x for x in ("DEF-pelvis." + s, "DEF-thigh." + s, "DEF-thigh." + s + ".001",
                            "DEF-shin." + s, "DEF-shin." + s + ".001", "DEF-foot." + s, "DEF-toe." + s) if x in allnames]
    return ["DEF-spine"]


seg = {b.name: (rig.matrix_world @ b.head_local, rig.matrix_world @ b.tail_local) for b in rig.data.bones}


def dseg(p, h, t):
    v = t - h
    L2 = v.length_squared
    if L2 < 1e-12:
        return (p - h).length
    u = max(0.0, min(1.0, (p - h).dot(v) / L2))
    return (p - (h + v * u)).length


G = {}
for b in rig.data.bones:
    G[b.name] = o.vertex_groups.get(b.name) or o.vertex_groups.new(name=b.name)
for g in G.values():
    g.remove(list(range(n)))

ADJ = {}
for e in o.data.edges:
    a, b = e.vertices
    ADJ.setdefault(a, []).append(b); ADJ.setdefault(b, []).append(a)
W = [dict() for _ in range(n)]
for i in range(n):
    pn = owner.get(i, "torso")
    names = [x for x in allow(pn, part.get(i)) if x in seg] or ["DEF-spine"]
    p = co[i]
    ds = sorted((dseg(p, *seg[nm]), nm) for nm in names)[:TOPK]
    ws = [(1.0 / (d + 1e-4) ** POW, nm) for d, nm in ds]
    tot = sum(w for w, _ in ws)
    W[i] = {nm: w / tot for w, nm in ws}

# 部位内平滑（只和同部位的邻居平均，避免跨越部位边界再串）
for _ in range(SMOOTH):
    NW = [None] * n
    for i in range(n):
        acc = dict(W[i])
        cnt = 1
        for j in ADJ.get(i, ()):
            if owner.get(j) != owner.get(i):
                continue
            for k, v in W[j].items():
                acc[k] = acc.get(k, 0.0) + v
            cnt += 1
        ssum = sum(acc.values())
        NW[i] = {k: v / ssum for k, v in acc.items()}
    W = NW

for i in range(n):
    ok = set(allow(owner.get(i, "torso"), part.get(i)))
    W[i] = {k: v for k, v in W[i].items() if k in ok and v > 0} or W[i]
    items = sorted(W[i].items(), key=lambda kv: -kv[1])[:TOPK]
    tot = sum(v for _, v in items) or 1.0
    for nm, v in items:
        G[nm].add([i], v / tot, "REPLACE")

gn = {g.index: g.name for g in o.vertex_groups}
empty = 0; bad = 0; viol = 0
for v in me.vertices:
    s = sum(ge.weight for ge in v.groups)
    if s < 1e-4:
        empty += 1
    elif abs(s - 1.0) > 1e-3:
        bad += 1
    pn = owner.get(v.index, "torso")
    ok = set(allow(pn, part.get(v.index)))
    for ge in v.groups:
        if ge.weight > 1e-4 and gn[ge.group] not in ok:
            viol += 1
print("CHECK empty=%d bad_sum=%d leak=%d" % (empty, bad, viol))
bpy.ops.wm.save_as_mainfile(filepath=dst)
print("OUT", dst)
