"""smart_fingers.py — ARP 手指推理三角化（smart_metarig 流程可选第 2.5 步）

复刻 ARP `_screenshot_fingers`（auto_rig_smart.py:2612-2732）+ `_set_markers_fingers_from_keypoints`
（:2735-2871）：围绕手轴拍 1+2×samples 张 256×256 特写 → inference_fingers.exe →
逐指多视图射线对三角化（对样本取中位数）→ fingers.json（ARP 帧，与 joints.json 同帧）。

跑法（blender 5.2）：
  blender -b --factory-startup -P _rigcheck\\smart_fingers.py -- \
      --in <obj> --joints <joints.json> --views <smart_render 输出目录> \
      --out <fingers.json> [--samples 6] [--ai <AI根目录>]
依赖 joints.json 里的 left_wrist/left_hand_tip/right_wrist/right_hand_tip（ARP 帧原样，不交换侧别）。
"""
import bpy
import json
import math
import os
import subprocess
import sys
from itertools import combinations
import numpy as np
from mathutils import Vector, Matrix

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
IN = argv[argv.index("--in") + 1]
JOINTS = argv[argv.index("--joints") + 1]
VIEWS = argv[argv.index("--views") + 1]
OUT = argv[argv.index("--out") + 1] if "--out" in argv else os.path.join(VIEWS, "fingers.json")
AI = argv[argv.index("--ai") + 1] if "--ai" in argv else os.path.expanduser(r"~\Documents\AutoRigPro\AI")
SAMPLES = int(argv[argv.index("--samples") + 1]) if "--samples" in argv else 16
THRESH = argv[argv.index("--thresh") + 1] if "--thresh" in argv else "0.2"
RES = 256
MARGIN = float(argv[argv.index("--margin") + 1]) if "--margin" in argv else 1.6
V = Vector
INF = os.path.join(AI, "inference")

data = json.load(open(JOINTS, encoding="utf-8"))
J = {k: V(v) for k, v in data["joints"].items()}   # ARP 帧原样

bpy.ops.wm.read_factory_settings(use_empty=True)

# ---------- 导入网格（与 smart_render 同一归一化，保证与 joints.json 同帧） ----------
bpy.ops.wm.obj_import(filepath=IN)
mesh = bpy.context.selected_objects[0]
mesh.name = "body_temp"
bpy.ops.object.select_all(action="DESELECT")
mesh.select_set(True)
bpy.context.view_layer.objects.active = mesh
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.mesh.remove_doubles(threshold=0.0001)
bpy.ops.object.mode_set(mode="OBJECT")
mesh.rotation_euler = (math.radians(90), 0, math.radians(90))
bpy.ops.object.transform_apply(rotation=True)
mesh.rotation_euler = (0, 0, math.radians(180))
bpy.ops.object.transform_apply(rotation=True)
if len(mesh.data.polygons) < 6000:   # ARP：低模加 subsurf 改善着色
    mesh.modifiers.new("Subsurf", "SUBSURF")

scn = bpy.context.scene
scn.render.engine = 'BLENDER_WORKBENCH'
scn.display.shading.light = 'STUDIO'
scn.display.shading.color_type = 'SINGLE'
scn.display.shading.show_cavity = True
scn.render.film_transparent = True
scn.render.resolution_x = scn.render.resolution_y = RES
scn.render.resolution_percentage = 100
scn.render.image_settings.file_format = 'JPEG'
scn.render.image_settings.quality = 98


def lookat_up_camera(eye, target, up):
    forward = (eye - target).normalized()          # 相机 -Z 指向目标
    right = up.cross(forward).normalized()
    up2 = forward.cross(right).normalized()
    m = Matrix((
        [right[0], up2[0], forward[0], 0],
        [right[1], up2[1], forward[1], 0],
        [right[2], up2[2], forward[2], 0],
        [0, 0, 0, 1]))
    m.translation = eye
    return m


def get_axis(mat, axis):
    return V((mat[0][axis], mat[1][axis], mat[2][axis])).normalized()


def rotate_about(obj, angle, axis, center):
    """绕世界轴 axis 过 center 点旋转 obj（等价 ARP rotate_object）"""
    rot = Matrix.Rotation(angle, 4, axis)
    obj.matrix_world = (Matrix.Translation(center) @ rot @ Matrix.Translation(-center)) @ obj.matrix_world


def closest_point_lines(p1, d1, p2, d2, tol=1e-8):
    w0 = p2 - p1
    a, b, c = d1.dot(d1), d1.dot(d2), d2.dot(d2)
    e, f = w0.dot(d1), w0.dot(d2)
    denom = (a * c) - (b * b)
    if abs(denom) < tol:
        t = w0.dot(d1) / a
        return p1 + d1 * t
    t = (c * e - b * f) / denom
    s = (b * e - a * f) / denom
    return (p1 + d1 * t + p2 + d2 * s) * 0.5


HANDS = [("_l", "left"), ("_r", "right")]
FINGERS = ["thumb", "index", "middle", "ring", "pinky"]
result = {"frame": "ARP(+Z up, facing -Y)", "samples": SAMPLES}

for side, jside in HANDS:
    wrist, tip = J[jside + "_wrist"], J[jside + "_hand_tip"]
    hand_dir = tip - wrist
    hand_mid = (tip + wrist) * 0.5
    side_fac = 1 if side == "_l" else -1
    if hand_dir.length < 1e-4:
        print(f"[smart_fingers] {side} hand_dir 退化，跳过")
        continue

    cam_data = bpy.data.cameras.new("fcam")
    cam_data.type = 'ORTHO'
    cam_data.clip_start = hand_dir.length / 100
    cam_data.clip_end = hand_dir.length * 100
    cam = bpy.data.objects.new("fcam", cam_data)
    bpy.context.collection.objects.link(cam)
    scn.camera = cam

    cam_pos = hand_mid + (V((0, -1 * side_fac, 0)).cross(hand_dir.normalized())).normalized() * hand_dir.length
    up = (V((0, 0, 1 * side_fac)).cross(hand_dir.normalized())).normalized()
    cam.matrix_world = lookat_up_camera(cam_pos, hand_mid, up)
    cam_data.ortho_scale = hand_dir.length * MARGIN

    rotate_field = 65 + (SAMPLES - 5) * 4
    rot_angle = math.radians(rotate_field / SAMPLES)
    axis_x = get_axis(cam.matrix_world, 0)

    # 1 张正对 + forward samples + backward samples
    shots = [("hand1" + side, cam.matrix_world.copy())]
    for i in range(1, SAMPLES + 1):
        rotate_about(cam, rot_angle, axis_x, hand_mid)
        shots.append((f"hand{i+1}" + side, cam.matrix_world.copy()))
    rotate_about(cam, math.radians(-rotate_field), axis_x, hand_mid)   # 回起点
    for i in range(1, SAMPLES + 1):
        rotate_about(cam, -rot_angle, axis_x, hand_mid)
        shots.append((f"hand{1+SAMPLES+i}" + side, cam.matrix_world.copy()))

    imgs = []
    for name, mat in shots:
        cam.matrix_world = mat
        bpy.context.view_layer.update()
        path = os.path.join(INF, name + ".jpg")
        scn.render.filepath = path
        bpy.ops.render.render(write_still=True)
        imgs.append(name + ".jpg")

    # 相机自检：投影 wrist/hand_tip 到 shot1 像素，应落在掌根/指尖附近
    ci = cam.matrix_world.inverted()
    hs = hand_dir.length * MARGIN / 2
    def _proj(pw):
        q = ci @ pw
        return (round((q.x / hs + 1) / 2 * RES), round((1 - (q.y / hs + 1) / 2) * RES))
    print(f"[smart_fingers][自检] {side} wrist_px={_proj(wrist)} tip_px={_proj(tip)} mid_px={_proj(hand_mid)}")
    print(f"[smart_fingers] {side}: {len(shots)} shots")
    _cnt = {}
    for _f in FINGERS:
        for _n in range(1, 5):
            _cnt[_f + str(_n)] = sum(1 for _d in kp_files_placeholder if _f + str(_n) in _d) if False else 0

    # 推理
    exe = os.path.join(INF, "inference_fingers.exe")
    subprocess.run([exe, ",".join(imgs), "5", THRESH], capture_output=True, text=True, cwd=AI)
    kp_files = []
    for name, _ in shots:
        kp_file = os.path.join(INF, name + "_kp.py")
        if not os.path.isfile(kp_file):
            continue
        with open(kp_file, encoding="utf-8") as fh:
            kp_files.append(json.loads(fh.readline()))
    if not kp_files:
        print(f"[smart_fingers] {side} 推理无输出，跳过")
        continue

    # 过滤整指 None（ARP 原样：任一关节 None 则整指丢弃）
    for d in kp_files:
        dead = {f for f, v in d.items() if v is None}
        for f in list(d):
            if f[:-1] in dead:
                del d[f]

    out_side = {}
    for fname in FINGERS:
        obs = [(i, d[fname + str(n)]) for i, d in enumerate(kp_files)
               for n in range(1, 5) if fname + str(n) in d and d[fname + str(n)]]
        # 按关节号分组三角化（每关节需要 ≥2 个视图读数）
        joints3d = {}
        for n in range(1, 5):
            pts = [(i, d[fname + str(n)]) for i, d in enumerate(kp_files)
                   if fname + str(n) in d and d[fname + str(n)]]
            if len(pts) < 2:
                continue
            pairs = list(combinations(pts, 2))   # 全对（ARP 取随机 n-1 对，实测方差大：等价参数 fist 7.3~22.5）
            samples = []
            for (i1, c1), (i2, c2) in pairs:
                m1, m2 = shots[i1][1], shots[i2][1]
                p1 = m1 @ (V(((c1[0] - 128) / 128, -(c1[1] - 128) / 128, 0)) * (hand_dir.length * MARGIN / 2))
                p2 = m2 @ (V(((c2[0] - 128) / 128, -(c2[1] - 128) / 128, 0)) * (hand_dir.length * MARGIN / 2))
                try:
                    samples.append(closest_point_lines(p1, get_axis(m1, 2), p2, get_axis(m2, 2)))
                except Exception:
                    pass
            if samples:
                joints3d[n] = [round(float(c), 5) for c in np.median(samples, axis=0)]
        if joints3d:
            out_side[fname] = joints3d
            print(f"  {side} {fname}: joints {sorted(joints3d)}")
        else:
            print(f"  {side} {fname}: 三角化失败")
    result["left" if side == "_l" else "right"] = out_side
    bpy.data.objects.remove(cam)

with open(OUT, "w", encoding="utf-8") as fh:
    json.dump(result, fh, indent=2, ensure_ascii=False)
print(f"[smart_fingers] saved {OUT}")
