"""pose_evidence.py — 同机位摆一根骨：出图 + 逐件分布读数（历史推演取证用）

    blender -b x.blend --python pose_evidence.py -- --pose DEF-spine.003:70 \
        --out shots/dir --json r.json [--rest] [--views front,q]

与 render_pose.py 的差别：
  - 摆骨走 pose_util（先 mute 该骨约束，否则 rigify 上摆了个寂寞，实测 maxdisp=0）
  - 同时吐逐件 p99.9 / >10mm 尖刺 / maxdisp，图与数一一对应
  - `--rest` 出静止对照，证明碎片是姿态诱导而非拓扑
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import json, math, sys
from pathlib import Path
import numpy as np
import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from proc_io import write_json  # noqa: E402
import pose_util
from rigcheck_util import parse_kv_argv

o = parse_kv_argv()
out = Path(o.get("out", "shots")).resolve(); out.mkdir(parents=True, exist_ok=True)
js = o.get("json", "")
views = [v for v in (o.get("views") or "front,q").split(",") if v]
pose = o.get("pose") or "DEF-spine.003:70"
rest_only = str(o.get("rest", "0")) not in ("0", "false", "no")

arm = max((x for x in bpy.data.objects if x.type == "ARMATURE"), key=lambda a: len(a.data.bones))
meshes = [x for x in bpy.context.scene.objects if x.type == "MESH" and x.data]
if not rest_only:
    name, deg = pose.rsplit(":", 1)
    pb = arm.pose.bones[name]
    pose_util.mute(pb)
    pose_util.set_world(pb, "x", float(deg))
bpy.context.view_layer.update()

sc = bpy.context.scene
sc.render.engine = "BLENDER_EEVEE"
sc.render.resolution_x = 640; sc.render.resolution_y = 860
sc.world = sc.world or bpy.data.worlds.new("W"); sc.world.use_nodes = True
bg = sc.world.node_tree.nodes.get("Background")
if bg: bg.inputs[0].default_value = (0.92, 0.92, 0.92, 1); bg.inputs[1].default_value = 1.0

only = [x for x in (o.get("only") or "").split(",") if x]
vis = [m for m in meshes if (not only or m.name in only)]
co = np.concatenate([np.array([(x.matrix_world @ v.co)[:] for v in x.data.vertices]) for x in vis])
lo, hi = co.min(0), co.max(0); ctr = (lo + hi) / 2; size = max(hi - lo) * 1.15
zoom = o.get("zoom", "")   # "x,y,z,size"：局部特写
if zoom:
    zx, zy, zz, zs = [float(v) for v in zoom.split(",")]
    ctr = np.array([zx, zy, zz]); size = zs
cam_d = bpy.data.cameras.new("C"); cam_d.type = "ORTHO"; cam_d.ortho_scale = size
cam = bpy.data.objects.new("C", cam_d); sc.collection.objects.link(cam); sc.camera = cam

# 读数（摆姿后）
dg = bpy.context.evaluated_depsgraph_get()
rows = {}
for m in meshes:
    if not len(m.data.edges):
        continue
    r = np.array([(m.matrix_world @ v.co)[:] for v in m.data.vertices])
    ev = m.evaluated_get(dg); me = ev.to_mesh()
    p = np.array([(m.matrix_world @ v.co)[:] for v in me.vertices])
    ev.to_mesh_clear()
    if len(p) != len(r): continue
    e = np.array([tuple(x.vertices) for x in m.data.edges])
    l0 = np.linalg.norm(r[e[:,0]] - r[e[:,1]], axis=1)
    l1 = np.linalg.norm(p[e[:,0]] - p[e[:,1]], axis=1)
    ok = l0 >= 0.002
    if not ok.any(): continue
    ratio = l1[ok] / l0[ok]; elong = l1[ok] - l0[ok]
    # 口径统一（ADR §十六）：spike = 拉伸比>2.5 且 绝对伸长>10mm（两者都要）
    # elong_gt10mm 单列保留，只用它会被长边误计（长边 1% 伸长就 >10mm，不是尖刺）
    spike = (ratio > 2.5) & (elong > 0.010)
    rows[m.name] = {"p999": round(float(np.quantile(ratio, .999)), 3),
                    "max": round(float(ratio.max()), 3),
                    "spikes_gt10mm": int(spike.sum()),
                    "elong_gt10mm": int((elong > 0.010).sum()),
                    "spike_rate": round(float(spike.mean()), 5),
                    "maxdisp": round(float(np.abs(p - r).max()) * 1000, 1),
                    "edges": int(ok.sum())}

if only:
    for m in meshes:
        if m.name not in only:
            m.hide_render = True

for tag, pos in (("front", (ctr[0] + 3 * size, ctr[1], ctr[2])),
                 ("back", (ctr[0] - 3 * size, ctr[1], ctr[2])),
                 ("q", (ctr[0] + 2.2 * size, ctr[1] + 2.2 * size, ctr[2] + .55 * size))):
    if tag not in views: continue
    cam.location = pos
    cam.rotation_euler = (Vector(np.array(ctr) - np.array(pos))).to_track_quat("-Z", "Y").to_euler()
    sc.render.filepath = str(out / f"{tag}.png")
    bpy.ops.render.render(write_still=True)

if not rest_only:
    pose_util.unmute_all()
if js:
    write_json(Path(js), {"pose": pose, "rows": rows}, indent=1)
print("EVID", pose, "worst:", sorted(rows.items(), key=lambda kv: -kv[1]["p999"])[:3])
