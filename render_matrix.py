# AI生成
"""render_matrix.py — 批量出图：固定机位 + 陷腿顶点红标 + 每格指标，产出可拼图的等比小图

为什么另起一个：之前的出图脚本一次只渲一张、机位随手改，参数一多就没法横向比。
这里把所有配置塞进一份清单，机位/灯光/分辨率统一，陷腿顶点用红方块标出来，
文件名带配置名与帧号，拼图交给 sheet.py。

    blender -b --factory-startup -P render_matrix.py -- manifest.json <outdir> [step=3]

清单格式：[{"blend": "...", "label": "chain6", "angle": 45, "frames": [22,45,90]}, ...]
"""
import json
import os
import sys

import addon_utils
import bmesh
import bpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from rigcheck_util import write_json  # noqa: E402  读数落盘单源

a = sys.argv[sys.argv.index("--") + 1:]
man_path, outdir = a[0], a[1]
STEP = 3
ZCUT_FRAC = 0.685    # 只看裙区（腰以下）——按身高比例，换件不失效
STEP = int([x.split("=")[1] for x in a if x.startswith("step=")][0]) if any(x.startswith("step=") for x in a) else 3
os.makedirs(outdir, exist_ok=True)
with open(man_path, encoding="utf-8") as _f:
    man = json.load(_f)
addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)

DIRS = [Vector((1, 0, 0)), Vector((0.37, 0.93, 0.11)), Vector((-0.62, 0.28, 0.73))]


def thigh_plane(name):
    """返回该腿对应的大腿骨（世界）head 与指向膝盖的单位向量；用来沿骨轴切掉骨盆桩。"""
    arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
    bn = "L_Thigh" if name.endswith("1") else "R_Thigh"
    pb = arm.pose.bones.get(bn) or arm.pose.bones.get(bn.replace("L_", "R_").replace("R_Thigh", "L_Thigh"))
    h = arm.matrix_world @ pb.head
    d = ((arm.matrix_world @ pb.tail) - h).normalized()
    return h, d


def closed(ob):
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=5e-5)
    # 腿件自带骨盆桩（z 到 0.616），与裙子腰部天然重叠；只保留髋关节以下的腿身，
    # 免得把"裙腰埋在骨盆桩里"当成穿模。
    h, d = thigh_plane(ob.name)
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if (v.co - h).dot(d) < 0], context="VERTS")
    bmesh.ops.holes_fill(bm, edges=bm.edges, sides=0)
    bm.faces.ensure_lookup_table()
    V = [v.co.copy() for v in bm.verts]
    F = [[v.index for v in f.verts] for f in bm.faces]
    bm.free()
    return BVHTree.FromPolygons(V, F, all_triangles=False)


def hit_depth(trees, p):
    votes = 0
    for dv in DIRS:
        d = dv.normalized()
        o, n, cur = Vector(p), 0, 0.0
        for _ in range(48):
            best = None
            for t in trees:
                h = t.ray_cast(o + d * cur, d, 60.0 - cur)
                if h[0] is not None and (best is None or h[3] < best[3]):
                    best = h
            if best is None:
                break
            n += 1
            cur += best[3] + 1e-5
        votes += (n % 2)
    if votes < len(DIRS) / 2.0:
        return 0.0
    dep = None
    for t in trees:
        h = t.find_nearest(Vector(p))
        if h[3] is not None:
            dep = h[3] if dep is None else min(dep, h[3])   # 最近的面，不是最远的腿
    return dep or 0.0


rows = []
for job in man:
    bpy.ops.wm.open_mainfile(filepath=job["blend"])
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_EEVEE"
    w = bpy.data.worlds.new("w")
    w.use_nodes = True
    w.node_tree.nodes["Background"].inputs[0].default_value = (0.05, 0.05, 0.06, 1)
    sc.world = w
    ld = bpy.data.lights.new("k", "AREA")
    ld.energy, ld.size = 140, 2.0
    lo = bpy.data.objects.new("k", ld)
    sc.collection.objects.link(lo)
    _v = job.get("view", "front")
    _L = {"front": (-1.2, -1.4, 1.7), "left": (1.5, -0.9, 1.5), "right": (-1.5, -0.9, 1.5),
          "q34": (-1.0, -1.4, 1.7), "q34l": (1.0, -1.4, 1.7)}.get(_v, (-1.2, -1.4, 1.7))
    lo.location = _L
    e = bpy.data.objects.new("e", None)
    e.location = (0, 0, 0.48)
    sc.collection.objects.link(e)
    c2 = lo.constraints.new("TRACK_TO")
    c2.target, c2.track_axis, c2.up_axis = e, "TRACK_NEGATIVE_Z", "UP_Y"
    cd = bpy.data.cameras.new("c")
    cd.type, cd.ortho_scale = "ORTHO", float(job.get("ortho", 0.62))
    cam = bpy.data.objects.new("c", cd)
    sc.collection.objects.link(cam)
    t = bpy.data.objects.new("t", None)
    t.location = tuple(job.get("target", (0.02, 0, 0.45)))
    sc.collection.objects.link(t)
    c = cam.constraints.new("TRACK_TO")
    c.target, c.track_axis, c.up_axis = t, "TRACK_NEGATIVE_Z", "UP_Y"
    VIEWS = {"front": (0.0, -1.30, 0.46), "left": (1.30, 0.0, 0.46), "right": (-1.30, 0.0, 0.46),
             "q34": (-0.92, -0.92, 0.52), "q34l": (0.92, -0.92, 0.52), "back": (0.0, 1.30, 0.46)}
    cam.location = VIEWS.get(job.get("view", "front"), VIEWS["front"])
    sc.camera = cam
    sc.render.resolution_x, sc.render.resolution_y = 420, 470

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from units_contract import Landmarks
    ZCUT = Landmarks.from_scene().z(ZCUT_FRAC)
    print("UNIT 身高=%.4f 裙区上限 z<%.3f" % (Landmarks.from_scene().height, ZCUT))
    mk = bpy.data.meshes.new("MARK")
    mkob = bpy.data.objects.new("MARK", mk)
    sc.collection.objects.link(mkob)
    mat = bpy.data.materials.new("MK")
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (1, 0.05, 0.05, 1)
    bsdf.inputs["Emission Color"].default_value = (1, 0.05, 0.05, 1)
    bsdf.inputs["Emission Strength"].default_value = 2.0
    mkob.data.materials.append(mat)
    mkob.hide_render = True

    for f in job["frames"]:
        sc.frame_set(f)
        _c = {}
        for nm in ("tripo_part_1", "tripo_part_2"):
            _o = bpy.data.objects[nm]
            _me = bpy.data.meshes.new_from_object(_o.evaluated_get(bpy.context.evaluated_depsgraph_get()))
            _P = [_o.matrix_world @ v.co for v in _me.vertices]
            _c[nm] = (sum(p.x for p in _P) / len(_P), sum(p.y for p in _P) / len(_P), sum(p.z for p in _P) / len(_P))
        print("LEGC %s f=%d  part1=(%+.3f,%+.3f,%.3f) part2=(%+.3f,%+.3f,%.3f)" % (
            job["label"], f, *_c["tripo_part_1"], *_c["tripo_part_2"]))
        bpy.context.view_layer.update()
        objs = [bpy.data.objects[n] for n in ("tripo_part_1", "tripo_part_2")]
        trees = [closed(o) for o in objs]
        pen, dmax, pts = 0, 0.0, []
        per = {}
        for nm in ("tripo_part_7", "tripo_part_4"):
            ob = bpy.data.objects[nm]
            dg = bpy.context.evaluated_depsgraph_get()
            me = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
            P = [(ob.matrix_world @ v.co).copy() for v in me.vertices]
            for p in [q for q in P[::STEP] if q.z < ZCUT]:
                dd = hit_depth(trees, p)
                if dd > 0:
                    pen += 1
                    dmax = max(dmax, dd)
                    c, dd2 = per.get(nm, (0, 0.0))
                    per[nm] = (c + 1, max(dd2, dd))
                    if nm == "tripo_part_7":     # 只标外层荷叶边；part_4 是骨盆桩重叠的固定底噪
                        pts.append(p)
        bm = bmesh.new()
        for p in pts[:600]:
            bmesh.ops.create_cube(bm, size=0.0045, matrix=Matrix.Translation(p))
        bm.to_mesh(mk)
        bm.free()
        mkob.hide_render = len(pts) == 0
        name = "%s_s%g_f%03d" % (job["label"], job["angle"], f)
        sc.render.filepath = os.path.join(outdir, name + ".png")
        bpy.ops.render.render(write_still=True)
        # 红块在腿里面，正常渲染看不见；把腿藏掉单渲一张带透明底的标记层，
        # 之后用 PIL 叠上去，读数才跟图对得上。
        if pts:
            for o in objs:
                o.hide_render = True
            mkob.hide_render = False
            sc.render.film_transparent = True
            sc.render.filepath = os.path.join(outdir, name + "_mk.png")
            bpy.ops.render.render(write_still=True)
            sc.render.film_transparent = False
            mkob.hide_render = True
            for o in objs:
                o.hide_render = False
        rows.append({"file": name + ".png", "label": job["label"], "angle": job["angle"],
                     "frame": f, "pen": pen * STEP, "depth_mm": round(dmax * 1000, 1),
                     "pen7": per.get("tripo_part_7", (0, 0))[0] * STEP,
                     "d7": round(per.get("tripo_part_7", (0, 0))[1] * 1000, 1),
                     "pen4": per.get("tripo_part_4", (0, 0))[0] * STEP,
                     "d4": round(per.get("tripo_part_4", (0, 0))[1] * 1000, 1)})
        print("TILE %-18s pen=%3d(7:%3d/%.1fmm 4:%3d/%.1fmm)" % (
            name, pen * STEP, per.get("tripo_part_7", (0, 0))[0] * STEP,
            per.get("tripo_part_7", (0, 0))[1] * 1000,
            per.get("tripo_part_4", (0, 0))[0] * STEP, per.get("tripo_part_4", (0, 0))[1] * 1000))

write_json(os.path.join(outdir, "tiles.json"), rows, indent=1)
print("MATRIX_DONE", outdir)
