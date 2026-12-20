"""ik_shot.py：把小腿/踝带在 40mm 抬脚姿态下真渲出来（灰模 + 脚骨权重带两张口径）。

为什么要有这支：`ik_mode_probe` 给的是毫米数字，`ik_worst_edges` 给的是边与权重。两样都
看不见「折痕有多硬、有没有穿插、平不平」。渲染是唯一能判「优化在哪、差在哪」的一层。

口径：Workbench STUDIO + 单色 + 腔体（render_common.setup_gray_workbench），正交相机按
「本侧腿在踝上 0–160mm 窗口内的顶点包围盒」取景，四个方位各一张（az=0 相机在 -Y）。
`--mode wband` 用顶点色把脚骨权重标出来：红 w_foot≥0.9（claim 区）、黄 0.5–0.9（过渡）、
蓝 <0.5（胫区），用于看「补的那一刀到底改了哪一段」。

用法：blender -b --factory-startup -P ik_shot.py -- <blend> <out_prefix> --side L --mm 40 \
        --az 0 --mode gray|wband
"""

import os

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from core import cli
import sys
from math import radians

import bpy
import numpy as np
from mathutils import Matrix, Vector

from core.eval import vert_map  # noqa: E402  （唯一实现：core/eval.py）
from core.scene_boot import show_all_objects  # noqa: E402
from rigcheck_util import default_asset_root  # noqa: E402
from core.foot_pose import reset_pose as reset_pose_basis, zero_thigh_parent_ik_fk  # noqa: E402
from tools.viewer import render_common as RC  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:]
SRC, OUTP = argv[0], argv[1]


opt = cli.opt_in(argv)


SIDE = opt("--side", "L")
MM = opt("--mm", 40.0)
AZ = opt("--az", 0.0)
MODE = opt("--mode", "gray")
WIN = opt("--win", 160.0)     # 踝上取景高度
DOWN = opt("--down", 40.0)    # 踝下留多少

bpy.ops.wm.open_mainfile(filepath=SRC)
arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
arm = max(arms, key=lambda a: len(a.data.bones))
ms = [o for o in bpy.data.objects if o.type == "MESH"
      and (o.parent == arm or any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers))]
show_all_objects()

zero_thigh_parent_ik_fk(arm)
reset_pose_basis(arm)

ankle = None
for bn in (f"ORG-foot.{SIDE}", f"DEF-foot.{SIDE}"):
    b = arm.data.bones.get(bn)
    if b:
        ankle = (arm.matrix_world @ b.head_local).z
        break
if ankle is None:
    print("NO_ANKLE", file=sys.stderr)
    raise SystemExit(2)   # rc=1 会被 run.py 当"软失败"放过（R19-F4）

def snap():

    return vert_map(ms)   # 唯一实现：core/eval.py



REST = snap() if MODE == "strain" else None

if MM:
    ik = arm.pose.bones.get(f"foot_ik.{SIDE}")
    if ik:
        ik.matrix = Matrix.Translation((0, 0, MM / 1000.0)) @ ik.matrix
        bpy.context.view_layer.update()

# 取景：本侧腿在 [ankle-down, ankle+win] 窗口里的顶点
lo_z, hi_z = ankle - DOWN / 1000.0, ankle + WIN / 1000.0
# 腿骨权重阈值自适应（R-51）：写死 0.3 会把「权重摊薄但仍有效」的绑件判成没有腿顶点
LEG_BONES = tuple(f"DEF-{b}.{SIDE}" for b in ("foot", "shin", "thigh", "thigh.001"))
wmax_side = 0.0
per_mesh = []
for m in ms:
    gi = {g.name: g.index for g in m.vertex_groups}
    idx = {gi[n] for n in LEG_BONES if n in gi}
    per_mesh.append((m, idx))
    for v in m.data.vertices:
        for g in v.groups:
            if g.group in idx:
                wmax_side = max(wmax_side, g.weight)
THR = max(0.05, 0.35 * wmax_side)      # 相对该侧腿骨自身峰值取 1/3，最少 0.05
pts = []
for m, idx in per_mesh:
    if not idx:
        continue
    for v in m.data.vertices:
        if not any(g.group in idx and g.weight > THR for g in v.groups):
            continue
        co = m.matrix_world @ v.co
        if lo_z - 0.01 <= co.z <= hi_z + 0.01:
            pts.append(co)
fallback = False
if not pts:                            # 兜底：几何窗口内的全部顶点（并打标，便于事后区分口径）
    fallback = True
    for m, _ in per_mesh:
        for v in m.data.vertices:
            co = m.matrix_world @ v.co
            if lo_z - 0.01 <= co.z <= hi_z + 0.01:
                pts.append(co)
if not pts:
    raise SystemExit("NO_LEG_VERTS leg_wmax=%.2f thr=%.2f" % (wmax_side, THR))
lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
center = (lo + hi) / 2
span = max(hi.x - lo.x, hi.y - lo.y, hi.z - lo.z, 0.05) * 1.18
TIGHT = opt("--tight", 1.0)
span = span * TIGHT

scene = bpy.context.scene
if MODE == "tex":
    RC.relink_missing_images(root=os.path.dirname(os.path.abspath(SRC)))
    # 绑定工作区里的 image 数据块指向的是分线前的旧相对路径（双段目录），取不到；
    # 同名贴图实际在 rigcheck-assets/<角色>/<服装>/生成源（混元3d-3.1）/原始/ —— 按名字补一份。
    import glob as _g
    for im in bpy.data.images:
        if im.size[0] == 0:
            for cand in _g.glob(os.path.join(str(default_asset_root()), "*", "*",
                                             "生成源（混元3d-3.1）", "原始", im.name)):
                im.filepath = os.path.abspath(cand)
                im.reload()
                break
    RC.setup_tex_eevee(scene, 900, 900)
else:
    RC.setup_gray_workbench(scene, 900, 900, color_type="VERTEX" if MODE in ("wband", "strain") else "SINGLE")
if MODE == "strain":
    CUR = snap()
    for m in ms:
        if m.name not in REST:
            continue
        me = m.data
        e = np.array([list(ed.vertices) for ed in me.edges], dtype=np.int64)
        if len(e) == 0:
            continue
        l0 = np.linalg.norm(REST[m.name][e[:, 0]] - REST[m.name][e[:, 1]], axis=1)
        l1 = np.linalg.norm(CUR[m.name][e[:, 0]] - CUR[m.name][e[:, 1]], axis=1)
        inc = (l1 - l0) * 1000.0
        vmax = np.zeros(len(me.vertices))
        np.maximum.at(vmax, e[:, 0], inc)
        np.maximum.at(vmax, e[:, 1], inc)
        attr = me.color_attributes.get("strain") or me.color_attributes.new("strain", "FLOAT_COLOR", "POINT")
        for i, v in enumerate(me.vertices):
            x = vmax[i]
            if x >= 3.0:
                c = (0.72, 0.03, 0.03, 1)
            elif x >= 2.0:
                c = (0.90, 0.35, 0.05, 1)
            elif x >= 1.0:
                c = (0.98, 0.80, 0.20, 1)
            elif x >= 0.4:
                c = (0.55, 0.80, 0.45, 1)
            else:
                c = (0.72, 0.74, 0.78, 1)
            attr.data[i].color = c
        me.color_attributes.active_color = attr
if MODE == "wband":
    for m in ms:
        gi = m.vertex_groups.get(f"DEF-foot.{SIDE}")
        if gi is None:
            continue
        attr = m.data.color_attributes.get("wband") or m.data.color_attributes.new("wband", "FLOAT_COLOR", "POINT")
        for v in m.data.vertices:
            w = 0.0
            for g in v.groups:
                if g.group == gi.index:
                    w = g.weight
                    break
            c = (0.85, 0.12, 0.12, 1) if w >= 0.9 else ((0.95, 0.72, 0.15, 1) if w >= 0.5 else (0.18, 0.35, 0.75, 1))
            attr.data[v.index].color = c
        m.data.color_attributes.active_color = attr

cam, cd = RC.create_ortho_cam(scene, "ik_cam", reuse=False)
cd.ortho_scale = span
a = radians(AZ)
d = span * 2
loc = center + Vector((-d * np.sin(a), -d * np.cos(a), 0.0))
cam.location = loc
cam.rotation_euler = (center - loc).to_track_quat("-Z", "Y").to_euler()

tag = f"{SIDE}_{int(MM)}mm_az{int(AZ)}_{MODE}"
out = f"{OUTP}.{tag}.png"
RC.render_to(scene, out, guard=False)
print("SHOT", tag, out, "ortho", round(span, 3))
