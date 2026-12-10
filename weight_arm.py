"""手臂距离场刷权重（§二十.163）。

为什么不用 heat：本件 67 个离散壳，`ARMATURE_AUTO` 直接 `Bone Heat Weighting: failed`，
bindlab 报 HEAT_EMPTY。离散布料件上 heat 不可用是常态，必须退到解析权重。

权重口径（可解释、可复算）：
  d_i  = 顶点到第 i 根骨线段的距离
  w_i  = 1 / (d_i + eps)^power，只保留同侧、top-k，再归一
  截断  d_min > radius ⇒ 不给权重（该顶点不在本链管辖内）
  `--shoulder-margin` >0 时，躯干壳上距肩关节 head 小于该半径的顶点也吃一份
  upper_arm 权重（肩袖过渡），否则躯干壳一律不动 —— 这是本版的已知边界。

用法:
  blender -b --factory-startup <rig.blend> -P weight_arm.py -- \
      [--radius 0.10] [--power 4] [--top 2] [--shoulder-margin 0.0] [--render dir] [--save out.blend]
"""
import bpy, sys, os, json
import numpy as np
from mathutils import Vector

A = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
radius = float(A[A.index("--radius") + 1]) if "--radius" in A else 0.10
power = float(A[A.index("--power") + 1]) if "--power" in A else 4.0
topk = int(A[A.index("--top") + 1]) if "--top" in A else 2
margin = float(A[A.index("--shoulder-margin") + 1]) if "--shoulder-margin" in A else 0.0
rdir = A[A.index("--render") + 1] if "--render" in A else None
save = A[A.index("--save") + 1] if "--save" in A else None

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bindlab  # noqa
from core.topo import components  # noqa

mesh = [x for x in bpy.data.objects if x.type == "MESH"][0]
rig = [x for x in bpy.data.objects if x.type == "ARMATURE"][0]
me = mesh.data
Mw = mesh.matrix_world
P = np.array([[*(Mw @ v.co)][:3] for v in me.vertices], dtype=np.float64)
n = len(P)

spans = P.max(0) - P.min(0)
up = int(np.argmax(spans))
rest = [i for i in range(3) if i != up]
lat = rest[int(np.argmax([spans[i] for i in rest]))]
H = float(spans[up])
lo = float(P[:, up].min())
clat = (float(P[:, lat].max()) + float(P[:, lat].min())) / 2
side_of = np.where(P[:, lat] - clat > 1e-6, 1, -1)

# 骨线段（世界坐标）
segs = {}
for b in rig.data.bones:
    if not b.use_deform:
        continue
    h = rig.matrix_world @ b.head_local
    t = rig.matrix_world @ b.tail_local
    segs[b.name] = (np.array(h[:]), np.array(t[:]))


def dist_seg(pts, h, t):
    ht = t - h
    L2 = float(ht @ ht)
    if L2 < 1e-12:
        return np.linalg.norm(pts - h, axis=1)
    u = np.clip(((pts - h) @ ht) / L2, 0.0, 1.0)[:, None]
    return np.linalg.norm(pts - (h + u * ht), axis=1)


names = sorted(segs)
D = np.stack([dist_seg(P, *segs[k]) for k in names], 1)   # (n, nb)

# 只允许同侧骨参与
allow = np.ones_like(D, dtype=bool)
for j, k in enumerate(names):
    if k.endswith(".L"):
        allow[:, j] = side_of > 0
    elif k.endswith(".R"):
        allow[:, j] = side_of < 0
Dm = np.where(allow, D, np.inf)

# 只在臂壳内刷：100mm 半径会把胸锁骨、发丝一并吃进来（已实测溢色）
E = np.array([[e.vertices[0], e.vertices[1]] for e in me.edges], dtype=np.int64)
Q = np.round(P / 1e-5).astype(np.int64)
_uq, _ix, invp = np.unique(Q, axis=0, return_index=True, return_inverse=True)
invp = invp.reshape(-1)
n_u = int(invp.max() + 1)
lab_u, sz = components(n_u, invp[E])
lab = lab_u[invp]
arm_shell = {}
for sg, sfx in ((1, "L"), (-1, "R")):
    best, bestd = None, 0.0
    for c, sc_ in enumerate(sz):
        m = lab == c
        if m.sum() < 100 or np.mean(side_of[m]) * sg < 0.6:
            continue
        if float(np.percentile(d_lat_ := np.abs(P[m, lat] - clat) / H, 99)) > bestd:
            best, bestd = c, float(np.percentile(d_lat_, 99))
    if best is not None:
        arm_shell[sfx] = best
in_scope = np.zeros(n, dtype=bool)
for sfx, c in arm_shell.items():
    in_scope |= (lab == c)
print("WARM arm_shell " + json.dumps({k: int((lab == c).sum()) for k, c in arm_shell.items()}))

d0 = Dm.min(1)
j0 = Dm.argmin(1)
in_scope &= (d0 <= radius * 1.6)

W = np.zeros_like(Dm)
W[in_scope] = 1.0 / np.power(np.where(np.isfinite(Dm[in_scope]), Dm[in_scope], 1e6) + 1e-4, power)
# top-k 裁剪
if topk < len(names):
    idx = np.argpartition(-W, topk, axis=1)[:, topk:]
    np.put_along_axis(W, idx, 0.0, axis=1)
s = W.sum(1, keepdims=True)
s[s == 0] = 1.0
W = W / s

# 肩带：上臂几何在躯干壳里，臂壳从肘开始，不给这一段就永远是瘦骨
n_margin = 0
if margin > 0:
    vcoord = (P[:, up] - lo) / H
    for side, sfx in ((1, ".L"), (-1, ".R")):
        k = "DEF-upper_arm" + sfx
        if k not in segs:
            continue
        h = segs[k][0]
        vsh = (h[up] - lo) / H
        dax = dist_seg(P, *segs[k])
        dlat = np.abs(P[:, lat] - clat) / H
        sel = ((side_of == side) & (~in_scope) & (dax < margin)
               & (np.abs(vcoord - vsh) < 0.06) & (dlat > 0.045) & (dlat < 0.20))
        if sel.any():
            j = names.index(k)
            w = (np.clip(1.0 - dax[sel] / margin, 0.0, 1.0) ** 2) * 0.75
            W[sel, :] = 0.0
            W[sel, j] = w
            s2 = W.sum(1, keepdims=True); s2[s2 == 0] = 1
            W = W / s2
            n_margin += int(sel.sum())
        print("WARM shoulder_band %s n=%d" % (sfx, int(sel.sum())))

# 写进顶点组
for g in list(mesh.vertex_groups):
    mesh.vertex_groups.remove(g)
vg = {k: mesh.vertex_groups.new(name=k) for k in names}
for j, k in enumerate(names):
    col = W[:, j]
    nz = np.nonzero(col > 1e-5)[0]
    for i in nz:
        vg[k].add([int(i)], float(col[i]), "REPLACE")

if not any(m.type == "ARMATURE" for m in mesh.modifiers):
    md = mesh.modifiers.new("Armature", "ARMATURE")
    md.object = rig
mesh.parent = rig

rep = dict(method="distance_field", params=dict(radius=radius, power=power, top=topk,
                                                shoulder_margin=margin, H=round(H, 4)),
           verts=n, in_scope=int(in_scope.sum()),
           unweighted=int((W.sum(1) < 1e-6).sum()),
           added_by_margin=n_margin,
           per_bone={k: dict(n=int((W[:, j] > 1e-5).sum()),
                             wsum=round(float(W[:, j].sum()), 1),
                             wmax=round(float(W[:, j].max()), 3))
                     for j, k in enumerate(names)})
print("WARM " + json.dumps(rep, ensure_ascii=False))

cov = bindlab.bone_coverage(mesh, rig, minor_bones=("toe",))
g = bindlab.gate(cov)
print("WARM COV " + json.dumps({k: cov[k] for k in ("bones", "unweighted_pct", "n_empty",
                                                   "empty_bones", "thin_bones", "weak_bones")},
                              ensure_ascii=False))
print("WARM GATE " + json.dumps(g, ensure_ascii=False))

if save:
    bpy.ops.wm.save_as_mainfile(filepath=save)
if rdir:
    os.makedirs(rdir, exist_ok=True)
    if not me.color_attributes:
        me.color_attributes.new(name="Col", type="FLOAT_COLOR", domain="POINT")
    col = me.color_attributes["Col"]
    pal = {"upper_arm.L": (0.15, 0.75, 0.30), "forearm.L": (0.95, 0.85, 0.15),
           "hand.L": (0.85, 0.30, 0.85),
           "upper_arm.R": (0.20, 0.55, 0.95), "forearm.R": (0.95, 0.55, 0.15),
           "hand.R": (0.55, 0.25, 0.80)}
    for i in range(n):
        if W[i].sum() < 1e-6:
            col.data[i].color = (0.72, 0.72, 0.75, 1)
            continue
        j = int(np.argmax(W[i]))
        base = names[j].replace("DEF-", "")
        c = pal.get(base, (0.5, 0.5, 0.5))
        col.data[i].color = (c[0], c[1], c[2], 1)
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.shading.light = "FLAT"
    sc.display.shading.color_type = "VERTEX"
    sc.render.resolution_x = 900; sc.render.resolution_y = 620
    cd = bpy.data.cameras.new("c"); cd.type = "ORTHO"; cd.ortho_scale = float(spans[lat]) * 1.25
    cam = bpy.data.objects.new("c", cd); sc.collection.objects.link(cam); sc.camera = cam
    dep = [i for i in range(3) if i not in (up, lat)][0]
    ax = Vector((0, 0, 0)); ax[dep] = 1.0
    c0 = Vector(((float(P[:, 0].max()) + float(P[:, 0].min())) / 2,
                 (float(P[:, 1].max()) + float(P[:, 1].min())) / 2,
                 (float(P[:, 2].max()) + float(P[:, 2].min())) / 2))
    cam.location = c0 + ax * float(spans[lat]) * 2
    cam.rotation_mode = "QUATERNION"
    cam.rotation_quaternion = ax.to_track_quat("Z", "Y")
    tag = os.path.splitext(os.path.basename(bpy.data.filepath))[0]
    sc.render.filepath = os.path.join(rdir, "weights_%s.png" % tag)
    bpy.ops.render.render(write_still=True)
    print("WARM render " + sc.render.filepath)
