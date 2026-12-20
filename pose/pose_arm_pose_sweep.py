"""pose_arm_pose_sweep.py — 手臂姿态批量测试（§二十.164）：FK / IK × 上下 60° / 肘 90°，逐张出图 + 逐条读数。

为什么要有这个环节：权重"看着对"不算数，必须在极限姿态下：
  1. 只有手臂动（躯干位移=0）——证明没有串扰
  2. 拉伸在阈值内——证明没有撕裂
  3. IK 能解到目标（残差小）——证明骨链可用
  4. 截图不是空白、不是拍错轴（交给 pose_report.py 复核）

口径：
  旋转一律用**世界轴**换算到骨骼局部空间（避免 bone 局部轴猜错）：
      R_local = M_rest⁻¹ · R_world · M_rest
  上抬/下压绕「前后轴 dep」，肘弯绕「竖轴 up」。
  IK：forearm 加 IK 约束 chain_count=2，target 为空物体，放在 FK 末端的腕位置。

用法:
  blender -b --factory-startup <rigged.blend> -P pose/pose_arm_pose_sweep.py -- <outdir>
"""
import tempfile
import bpy, sys, os, json, math
import numpy as np
from mathutils import Matrix, Vector, Quaternion
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # -P 不把脚本目录放进 sys.path
from core.cli import payload as _argv  # noqa: E402
from core.eval import vert_array, rest_world_array   # 唯一实现：evaluated / rest 世界坐标
from core.mesh_scan import mesh_edges  # noqa: E402
from proc_io import write_jsonl  # noqa: E402

A = _argv()
outdir = A[0] if A else os.path.join(tempfile.gettempdir(), "pose")
os.makedirs(outdir, exist_ok=True)

rig = [x for x in bpy.data.objects if x.type == "ARMATURE"][0]
mesh = [x for x in bpy.data.objects if x.type == "MESH"][0]
me = mesh.data
P0 = rest_world_array(mesh)   # 唯一实现：core.eval.rest_world_array
n = len(P0)

spans = P0.max(0) - P0.min(0)
up = int(np.argmax(spans))
rest_ax = [i for i in range(3) if i != up]
lat = rest_ax[int(np.argmax([spans[i] for i in rest_ax]))]
dep = [i for i in range(3) if i not in (up, lat)][0]
H = float(spans[up]); lo = float(P0[:, up].min())
vcoord = (P0[:, up] - lo) / H
clat = (float(P0[:, lat].max()) + float(P0[:, lat].min())) / 2
dlat = np.abs(P0[:, lat] - clat) / H
AXIS = {0: "X", 1: "Y", 2: "Z"}
print("SWEEP axes up=%s lat=%s dep=%s H=%.4f" % (AXIS[up], AXIS[lat], AXIS[dep], H))

# 躯干判据：低处(v<0.62) 或 靠近中线(d<0.055)，这些顶点在任何手臂姿态下都不许动
torso = (vcoord < 0.62) | (dlat < 0.055)

bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="POSE")
for pb in rig.pose.bones:
    pb.rotation_mode = "QUATERNION"
    pb.rotation_quaternion = Quaternion((1, 0, 0, 0))


def set_world_rot(name, axis_idx, deg):
    """把世界轴旋转换算进骨骼局部空间（绕骨头 head）。"""
    pb = rig.pose.bones.get(name)
    if pb is None:
        print("SWEEP MISSING_BONE %s" % name); return
    R = Matrix.Rotation(math.radians(deg), 4, AXIS[axis_idx])
    Mr = pb.bone.matrix_local.to_3x3()
    Rl = Mr.inverted() @ R.to_3x3() @ Mr
    pb.rotation_quaternion = Rl.to_quaternion()


def clear_pose():
    for pb in rig.pose.bones:
        pb.rotation_quaternion = Quaternion((1, 0, 0, 0))
        pb.location = (0, 0, 0)
    for s_ in ("L", "R"):
        for c in list(rig.pose.bones["DEF-forearm." + s_].constraints):
            rig.pose.bones["DEF-forearm." + s_].constraints.remove(c)
    bpy.context.view_layer.update()


def eval_verts():
    return vert_array(mesh)   # 唯一实现：core.eval.vert_array


def render(tag):
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.shading.light = "STUDIO"
    sc.display.shading.color_type = "SINGLE"
    sc.display.shading.single_color = (0.78, 0.78, 0.80)
    sc.render.resolution_x = 760
    sc.render.resolution_y = 560
    if "SWEEP_CAM" not in bpy.data.objects:
        cd = bpy.data.cameras.new("SWEEP_CAM"); cd.type = "ORTHO"
        cam = bpy.data.objects.new("SWEEP_CAM", cd)
        sc.collection.objects.link(cam)
    cam = bpy.data.objects["SWEEP_CAM"]
    sc.camera = cam
    # 取景必须覆盖动作范围：只按 rest 高度取，举起的手臂会被切出画框（实测）
    arm_len = 0.0
    for b in rig.data.bones:
        if b.name.startswith("DEF-upper_arm"):
            sfx = b.name[-2:]
            chain = [b.name, "DEF-forearm" + sfx, "DEF-hand" + sfx]
            if all(c in rig.data.bones for c in chain):
                h = rig.matrix_world @ rig.data.bones["DEF-upper_arm" + sfx].head_local
                t = rig.matrix_world @ rig.data.bones["DEF-hand" + sfx].tail_local
                arm_len = max(arm_len, (t - h).length)
    top_u = max(float(P0[:, up].max()), float(P0[:, up].max()) * 0.0 + lo + H * 0.62 + arm_len)
    height_need = top_u - float(P0[:, up].min())
    centre = [(float(P0[:, i].max()) + float(P0[:, i].min())) / 2 for i in range(3)]
    centre[up] = (top_u + float(P0[:, up].min())) / 2
    c0 = Vector(centre)
    cam.data.ortho_scale = max(float(spans[lat]) * 1.15, height_need * (760.0 / 560.0) * 1.20)
    ax = Vector((0, 0, 0)); ax[dep] = 1.0
    cam.location = c0 + ax * 2.0
    cam.rotation_mode = "QUATERNION"
    cam.rotation_quaternion = ax.to_track_quat("Z", "Y")
    sc.render.filepath = os.path.join(outdir, "pose_%s_front.png" % tag)
    bpy.ops.render.render(write_still=True)
    # 侧视
    ax2 = Vector((0, 0, 0)); ax2[lat] = 1.0
    cam.location = c0 + ax2 * 2.0
    cam.rotation_quaternion = ax2.to_track_quat("Z", "Y")
    sc.render.filepath = os.path.join(outdir, "pose_%s_side.png" % tag)
    bpy.ops.render.render(write_still=True)
    return ["pose_%s_front.png" % tag, "pose_%s_side.png" % tag]


def metrics(cur, extra=None):
    disp = np.linalg.norm(cur - P0, axis=1)
    moved = disp > 1e-4
    # 边长拉伸（用 rest 边长做分母）
    E = mesh_edges(me)
    l0 = np.linalg.norm(P0[E[:, 0]] - P0[E[:, 1]], axis=1)
    l1 = np.linalg.norm(cur[E[:, 0]] - cur[E[:, 1]], axis=1)
    ok = l0 > 1e-6
    ratio = l1[ok] / l0[ok]
    d = dict(moved=int(moved.sum()), max_disp_mm=round(float(disp.max()) * 1000, 1),
             torso_moved=int((moved & torso).sum()),
             torso_moved_1mm=int(((disp > 1e-3) & torso).sum()),
             stretch_p99=round(float(np.percentile(ratio, 99)), 3),
             stretch_max=round(float(ratio.max()), 3),
             compress_min=round(float(ratio.min()), 3))
    if extra:
        d.update(extra)
    return d


rows = []
# 1) rest
clear_pose()
cur = eval_verts()
imgs = render("rest")
rows.append(dict(pose="rest", kind="-", imgs=imgs, **metrics(cur)))

# 2) FK 上抬 / 下压 60°
for tag, deg in (("fk_up60", 60.0), ("fk_down60", -60.0)):
    clear_pose()
    set_world_rot("DEF-upper_arm.L", dep, +deg)
    set_world_rot("DEF-upper_arm.R", dep, -deg)
    bpy.context.view_layer.update()
    cur = eval_verts()
    rows.append(dict(pose=tag, kind="FK", imgs=render(tag), **metrics(cur)))

# 3) FK 肘弯 90°（绕竖轴）
clear_pose()
set_world_rot("DEF-forearm.L", up, -90)
set_world_rot("DEF-forearm.R", up, +90)
bpy.context.view_layer.update()
cur = eval_verts()
rows.append(dict(pose="fk_elbow90", kind="FK", imgs=render("fk_elbow90"), **metrics(cur)))

# 4) IK：目标 = FK 上抬 60° 的腕位置，链长 2，看能否解回
clear_pose()
set_world_rot("DEF-upper_arm.L", dep, 60)
set_world_rot("DEF-upper_arm.R", dep, -60)
bpy.context.view_layer.update()
targets = {}
for s in ("L", "R"):
    pb = rig.pose.bones["DEF-forearm." + s]
    targets[s] = (rig.matrix_world @ pb.tail).copy()
clear_pose()
for s in ("L", "R"):
    if "IKT_" + s not in bpy.data.objects:
        e = bpy.data.objects.new("IKT_" + s, None)
        bpy.context.scene.collection.objects.link(e)
    e = bpy.data.objects["IKT_" + s]
    e.location = targets[s]
    pb = rig.pose.bones["DEF-forearm." + s]
    c = pb.constraints.new("IK")
    c.name = "IK_" + s
    c.target = e
    c.chain_count = 2
    c.use_tail = True
bpy.context.view_layer.update()
cur = eval_verts()
res = {}
for s in ("L", "R"):
    pb = rig.pose.bones["DEF-forearm." + s]
    res["ik_err_" + s + "_mm"] = round(float((rig.matrix_world @ pb.tail - targets[s]).length) * 1000, 1)

rows.append(dict(pose="ik_up60", kind="IK", imgs=render("ik_up60"), **metrics(cur, res)))

# 与 FK 同姿态的网格差异（IK 是否真的复现 FK）
clear_pose()
set_world_rot("DEF-upper_arm.L", dep, 60)
set_world_rot("DEF-upper_arm.R", dep, -60)
bpy.context.view_layer.update()
fk_cur = eval_verts()
ik_pose = [r for r in rows if r["pose"] == "ik_up60"][0]
# 重新求值一次 IK 结果做逐点比较
clear_pose()
for s in ("L", "R"):
    e = bpy.data.objects["IKT_" + s]
    pb = rig.pose.bones["DEF-forearm." + s]
    c = pb.constraints.new("IK"); c.name = "IKcmp_" + s; c.target = e; c.chain_count = 2
bpy.context.view_layer.update()
ik_cur = eval_verts()
diff = np.linalg.norm(ik_cur - fk_cur, axis=1)
ik_pose["ik_minus_fk_p50_mm"] = round(float(np.percentile(diff, 50)) * 1000, 1)
ik_pose["ik_minus_fk_max_mm"] = round(float(diff.max()) * 1000, 1)

clear_pose()
bpy.ops.object.mode_set(mode="OBJECT")

write_jsonl(os.path.join(outdir, "poses.jsonl"), rows)
print("SWEEP rows=%d -> %s" % (len(rows), os.path.join(outdir, "poses.jsonl")))
for r in rows:
    print("SWEEP %-12s %-3s moved=%-5d torso=%-3d(>1mm:%d) max=%.1fmm stretch[p99/max]=%.2f/%.2f %s" % (
        r["pose"], r["kind"], r["moved"], r["torso_moved"], r["torso_moved_1mm"], r["max_disp_mm"],
        r["stretch_p99"], r["stretch_max"],
        ("ik_err L/R=%.1f/%.1f mm" % (r.get("ik_err_L_mm", -1), r.get("ik_err_R_mm", -1))) if r["kind"] == "IK" else ""))
