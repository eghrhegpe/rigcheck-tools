"""Independent-metric pose sweep for the LIN skirt (second detector, not the solver's own).

Why: every number in release/ comes from the solver's own projection metric. A second,
structurally different detector (body-vertex raycast against a BVH of the skirt surface)
is the cheapest way to find out whether the domain claim (0-60 deg) is a property of the
garment or a property of our ruler.

Skirt and legs live in several meshes here (tripo_part_*), so faces/vertices are gathered
per object and merged in world space.

usage:
  blender -b --factory-startup <blend> -P skirt_pose_sweep.py -- <out.json> [RENDER] [POSES=a,b] \
      [--legbones DEF-thigh.L,DEF-shin.L,...] [--bones L_Thigh=DEF-thigh.L,R_Thigh=DEF-thigh.R,...]

换名件（miko 的 DEF-* 骨）靠 --legbones（射线来源骨表）与 --bones（姿态表骨名映射）跑通；
都不传时沿用 tripo_part / L_Thigh* 的历史默认。
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from proc_io import write_json  # noqa: E402
import bpy, json, math, sys
import numpy as np
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree

from core.pose import is_leg_group, pose_hinge  # noqa: E402  铰链 + 腿骨名判定（唯一实现）

from skirt_name_override import parse_argv  # noqa: E402

ARGV = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
OUT = _os.path.abspath(ARGV[0])
OPTS, _tag, kv = parse_argv(ARGV[1:], ("--legbones", "--bones"))
WANT = set(kv["POSES"].split(",")) if "POSES" in kv else None
RENDER = any(a == "RENDER" for a in ARGV)
# 姿态表里的骨名 → 本资产的实际骨名（不给映射就不翻译）
BONE_MAP = dict(kv_pair.split("=", 1) for kv_pair in (OPTS["--bones"] or "").split(",") if "=" in kv_pair)

arm = max([o for o in bpy.data.objects if o.type == "ARMATURE"], key=lambda a: len(a.data.bones))
for pb in arm.pose.bones:
    pb.rotation_mode = "XYZ"
MESHES = [o for o in bpy.data.objects if o.type == "MESH"]
LEG_BONES = ([b for b in OPTS["--legbones"].split(",") if b]
             or ["L_Thigh", "L_Calf", "L_Foot", "R_Thigh", "R_Calf", "R_Foot"])


def rot_w(name, ax, deg):
    # 世界系铰链只留 core.pose.pose_hinge 一份实现（2026-12-14；本件原来是第三份副本）。
    pose_hinge(arm, BONE_MAP.get(name, name), deg, ax)


def reset_pose():
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.update()


def shift_w(name, d):
    pb = arm.pose.bones.get(name)
    if pb is None:
        return
    M = arm.matrix_world @ pb.matrix
    M2 = Matrix.Translation(Vector(d)) @ M
    pb.matrix = arm.matrix_world.inverted() @ M2
    bpy.context.view_layer.update()


# ── gather skirt faces + leg vertices per object (topology is pose-invariant) ──
SK_OBJ, LEG_OBJ = [], []
for ob in MESHES:
    vg = {g.name: g.index for g in ob.vertex_groups}
    sk_ids = {i for n, i in vg.items() if n.startswith("SKIRT-")}
    lg_ids = {i for n, i in vg.items() if is_leg_group(n, LEG_BONES)}
    w_sk = np.zeros(len(ob.data.vertices))
    w_lg = np.zeros(len(ob.data.vertices))
    for v in ob.data.vertices:
        for g in v.groups:
            if g.group in sk_ids:
                w_sk[v.index] += g.weight
            elif g.group in lg_ids:
                w_lg[v.index] += g.weight
    sk_mask = w_sk > 0.5
    faces = [tuple(p.vertices) for p in ob.data.polygons if all(sk_mask[i] for i in p.vertices)]
    if faces:
        SK_OBJ.append((ob, np.array(faces, dtype=np.int64)))
    legi = np.where(w_lg > 0.5)[0]
    if len(legi):
        LEG_OBJ.append((ob, legi))
print("GATHER skirt_faces", sum(len(f) for _, f in SK_OBJ), "leg_verts", sum(len(v) for _, v in LEG_OBJ), flush=True)

# skirt edges (for the stretch cast), deduped per object
EDGES = []
for ob, faces in SK_OBJ:
    seen = {}
    for tri in faces:
        for i in range(3):
            seen[tuple(sorted((tri[i], tri[(i + 1) % 3])))] = True
    EDGES.append((ob, np.array([list(k) for k in seen], dtype=np.int64)))


def world_geo():
    """returns skirt (V_all, faces_global), leg (V_leg_all), per-object offsets"""
    dg = bpy.context.evaluated_depsgraph_get()
    Vs, Fs, off = [], [], 0
    Lv = []
    for ob, faces in SK_OBJ:
        ev = ob.evaluated_get(dg)
        m = ev.to_mesh()
        mw = ob.matrix_world
        V = np.array([tuple(mw @ v.co) for v in m.vertices])
        ev.to_mesh_clear()
        Vs.append(V)
        Fs.append(faces + off)
        off += len(V)
    for ob, legi in LEG_OBJ:
        ev = ob.evaluated_get(dg)
        m = ev.to_mesh()
        mw = ob.matrix_world
        V = np.array([tuple(mw @ v.co) for v in m.vertices])
        ev.to_mesh_clear()
        Lv.append(V[legi])
    if not Vs or not Lv:
        # 空集不是「零穿透」，是「根本没量到」——不抛 ValueError 冒充读数
        print("NO_MEASURE geometry：skirt_objs=%d leg_objs=%d leg_bones=%s"
              % (len(SK_OBJ), len(LEG_OBJ), LEG_BONES), flush=True)
        raise SystemExit(2)
    return np.vstack(Vs), np.vstack(Fs), np.vstack(Lv)


def proj_seg(p, a, b):
    ab = b - a
    t = max(0.0, min(1.0, float(np.dot(p - a, ab) / max(float(np.dot(ab, ab)), 1e-12))))
    return a + ab * t


def pen_bvh(Vs, Fs, Lv):
    bvh = BVHTree.FromPolygons([tuple(v) for v in Vs], [tuple(int(i) for i in f) for f in Fs])
    mwa = arm.matrix_world
    segs = [(np.array(mwa @ arm.pose.bones[b].head), np.array(mwa @ arm.pose.bones[b].tail)) for b in LEG_BONES]
    n_pen, p_max = 0, 0.0
    zones = {}
    for pw in Lv:
        dmin, seg, axp = 1e9, 0, None
        for j, (a, b) in enumerate(segs):
            q = proj_seg(pw, a, b)
            d = float(np.linalg.norm(pw - q))
            if d < dmin:
                dmin, seg, axp = d, j, q
        if dmin < 0.004:
            continue
        dirv = Vector(((pw - axp) / dmin).tolist())
        ts, o, remain = [], Vector(axp.tolist()), dmin + 0.06
        for _ in range(6):
            loc, _n, _i, _d = bvh.ray_cast(o, dirv, remain)
            if loc is None:
                break
            t = (loc - Vector(axp.tolist())).length
            ts.append(t)
            o = loc + dirv * 2e-5
            remain = dmin + 0.06 - t
            if remain <= 0:
                break
        inner = [t for t in ts if t < dmin - 0.0015]
        outer = [t for t in ts if t >= dmin - 0.001]
        if inner and not outer:
            n_pen += 1
            p_max = max(p_max, (dmin - min(inner)) * 1000.0)
            zones[LEG_BONES[seg]] = zones.get(LEG_BONES[seg], 0) + 1
    return n_pen, round(p_max, 2), zones


POSES = {
    "rest": [],
    "hip_30": [("L_Thigh", "Y", -30)],
    "hip_45": [("L_Thigh", "Y", -45)],
    "hip_60": [("L_Thigh", "Y", -60)],
    "hip_75": [("L_Thigh", "Y", -75)],
    "hip_90": [("L_Thigh", "Y", -90)],
    "hip_105": [("L_Thigh", "Y", -105)],
    "stride": [("Hip", "Z", 8), ("L_Thigh", "Y", -36), ("R_Thigh", "Y", 28),
               ("L_Calf", "Y", 18), ("R_Calf", "Y", 24)],
    "squat_74": [("__drop__",), ("L_Thigh", "Y", -74), ("R_Thigh", "Y", -74),
                 ("L_Calf", "Y", 92), ("R_Calf", "Y", 92), ("Spine01", "Y", 12)],
    "twist": [("Spine01", "Z", 16), ("Spine02", "Z", 20), ("Head", "Z", 15)],
}

reset_pose()
rows = {}
for name, ops in POSES.items():
    if WANT and name not in WANT:
        continue
    reset_pose()
    for op in ops:
        if op[0] == "__drop__":
            shift_w("Hip", (0, 0, -0.22))
        else:
            rot_w(*op)
    Vs, Fs, Lv = world_geo()
    n, mx, zones = pen_bvh(Vs, Fs, Lv)
    rows[name] = {"n": n, "max_mm": mx, "zones": zones}
    print("POSE %-9s pen=%4d max=%6.2fmm %s" % (name, n, mx, zones), flush=True)

write_json(OUT, rows, indent=1, ensure_ascii=True)
print("SWEEP_JSON", OUT)
