"""把 41 骨 UniRig 原生权重按最近点继承到交付件（只接管四肢链），解决"距离权重把肢体摊平"。
用法: blender -b -P _rigcheck/parts_inherit.py -- <交付件.blend> <出.blend> --fk <41骨.fbx> [--thr 0.02]
"""
import bpy, sys, os, math
from mathutils import kdtree
A = sys.argv[sys.argv.index("--") + 1:]
SRC_BLEND, OUT = A[0], A[1]
FKP = A[A.index("--fk") + 1]
THR = float(A[A.index("--thr") + 1]) if "--thr" in A else 0.02

MAP = {}
for s in "LR":
    MAP["%s_Hand" % s] = "DEF-hand.%s" % s
    MAP["%s_ForearmTwist01" % s] = "DEF-forearm.%s" % s
    MAP["%s_ForearmTwist02" % s] = "DEF-forearm.%s" % s
    MAP["%s_UpperarmTwist01" % s] = "DEF-upper_arm.%s" % s
    MAP["%s_UpperarmTwist02" % s] = "DEF-upper_arm.%s" % s
    MAP["%s_Clavicle" % s] = "DEF-shoulder.%s" % s
    MAP["%s_ThighTwist01" % s] = "DEF-thigh.%s" % s
    MAP["%s_ThighTwist02" % s] = "DEF-thigh.%s" % s
    MAP["%s_CalfTwist01" % s] = "DEF-shin.%s" % s
    MAP["%s_CalfTwist02" % s] = "DEF-shin.%s" % s
    MAP["%s_Foot" % s] = "DEF-foot.%s" % s
    MAP["%s_ToeBase" % s] = "DEF-toe.%s" % s
CHAIN = ("DEF-hand", "DEF-forearm", "DEF-upper_arm", "DEF-shoulder",
         "DEF-thigh", "DEF-shin", "DEF-foot", "DEF-toe")

bpy.ops.wm.open_mainfile(filepath=SRC_BLEND)
o = bpy.data.objects["Body"] if "Body" in bpy.data.objects else [x for x in bpy.data.objects if x.type == "MESH"][0]
rig = o.find_armature()
MW = o.matrix_world
co = [MW @ v.co for v in o.data.vertices]
n = len(co)
H = max(c.z for c in co) - min(c.z for c in co)
gi = {g.index: g.name for g in o.vertex_groups}
cur = [dict() for _ in range(n)]
for v in o.data.vertices:
    for ge in v.groups:
        if ge.weight > 0:
            cur[v.index][gi.get(ge.group, "")] = ge.weight

# 导入 41 骨 FBX 取原生权重
before = set(bpy.data.objects.keys())
bpy.ops.import_scene.fbx(filepath=FKP)
cand = [x for x in bpy.data.objects if x.type == "MESH" and x.name not in before
        and len(x.data.vertices) > 1000 and any(g.name == "L_Hand" for g in x.vertex_groups)]
sm = sorted(cand, key=lambda x: -len(x.data.vertices))[0]
print("INH fk-mesh", sm.name, len(sm.data.vertices), len(sm.vertex_groups))
fkarm = sm.find_armature()
if fkarm is not None:
    fkarm.data.pose_position = "REST"
    if fkarm.animation_data:
        fkarm.animation_data.action = None
bpy.context.view_layer.update()
dg = bpy.context.evaluated_depsgraph_get()
sme = sm.evaluated_get(dg)
sMW = sm.matrix_world
sc = [sMW @ v.co for v in sme.data.vertices]
print("INH fk-rest", sc and round(min(c.z for c in sc), 3), round(max(c.z for c in sc), 3),
      round(min(c.y for c in sc), 3), round(max(c.y for c in sc), 3))
sg = {g.index: g.name for g in sm.vertex_groups}
sw = []
for v in sm.data.vertices:
    d = {}
    for ge in v.groups:
        nm = sg.get(ge.group, "")
        if nm in MAP and ge.weight > 0.001:
            k = MAP[nm]
            d[k] = d.get(k, 0.0) + ge.weight
    sw.append(d)
# 交付件是垂臂 A-pose，41 骨件是 T-pose：先把交付件手臂摆到 T，再取最近点做对应
import mathutils
from mathutils import Vector, Matrix
qco = list(co)
if "--pose" in A:
    for pb in rig.pose.bones:
        for c in pb.constraints:
            c.mute = True
    for s_, tgt in (("L", Vector((0, 1, 0))), ("R", Vector((0, -1, 0)))):
        pb = rig.pose.bones.get("DEF-upper_arm." + s_)
        if not pb:
            continue
        h = pb.head.copy()
        cdir = (pb.tail - pb.head)
        if cdir.length < 1e-6:
            continue
        R = cdir.normalized().rotation_difference(tgt).to_matrix().to_4x4()
        pb.matrix = Matrix.Translation(h) @ R @ Matrix.Translation(-h) @ pb.matrix
        bpy.context.view_layer.update()
    dg2 = bpy.context.evaluated_depsgraph_get()
    oe = o.evaluated_get(dg2)
    mev = oe.to_mesh()
    qco = [MW @ v.co for v in mev.vertices]
    print("INH posed x[%.3f %.3f] y[%.3f %.3f]" % (min(c.x for c in qco), max(c.x for c in qco),
                                                   min(c.y for c in qco), max(c.y for c in qco)))
    oe.to_mesh_clear()

kd = kdtree.KDTree(len(sc))
for i, c in enumerate(sc):
    kd.insert(c, i)
kd.balance()

G = {}
for b in rig.data.bones:
    G[b.name] = o.vertex_groups.get(b.name) or o.vertex_groups.new(name=b.name)

hit = miss = 0
for i in range(n):
    c = co[i]
    p, si, dist = kd.find(qco[i])
    if dist > THR * H or not sw[si]:
        miss += 1; continue
    if (c.x - 0) * (sc[si].x) < 0:      # 左右别串
        miss += 1; continue
    inh = sw[si]
    tot = sum(inh.values())
    if tot <= 0:
        miss += 1; continue
    hit += 1
    old = cur[i]
    keep = {k: v for k, v in old.items() if not k.startswith(CHAIN)}
    ks = sum(keep.values()) or 0.0
    new = {k: v / tot * (1.0 - min(tot, 1.0)) * 0 + v * (1.0 - min(tot, 1.0)) / ks for k, v in keep.items()} if ks > 0 else {}
    for k, v in inh.items():
        new[k] = new.get(k, 0.0) + v
    cur[i] = new

# 写回：limit total 4 + 归一化
for g in G.values():
    g.remove(list(range(n)))
bad = 0
for i in range(n):
    items = sorted(cur[i].items(), key=lambda kv: -kv[1])[:4]
    s = sum(v for _, v in items) or 1.0
    if abs(s) < 1e-9:
        bad += 1; continue
    for k, v in items:
        if v / s > 1e-4:
            G[k].add([i], v / s, "REPLACE")
print("INH n=%d H=%.3f 继承=%d 未继承=%d thr=%.3f 空=%d mesh=%s" % (n, H, hit, miss, THR, bad, sm.name))
for nm in ("DEF-hand.L", "DEF-hand.R"):
    a = sorted(cur[i].get(nm, 0) for i in range(n) if cur[i].get(nm, 0) > 0)
    print("INH %-12s n=%d max=%.2f p50=%.2f >0.5=%d" % (nm, len(a), a[-1] if a else 0, a[len(a)//2] if a else 0, sum(1 for x in a if x > 0.5)))
pass
bpy.ops.wm.save_as_mainfile(filepath=OUT)
print("OUT", OUT)
