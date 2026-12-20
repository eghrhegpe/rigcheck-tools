"""手区「响应归因」探针：手骨不动时，手区顶点到底跟谁走。

给「手骨族权重中位 0.15 / 0.00」这类假死件一个不依赖权重读数的判据：
  1) 静音 action、静音全部约束（rigify 的 DEF 骨是约束驱动的，直接改 pose 会被覆盖）；
  2) 把手骨（DEF-hand / 手首）平移 DISP mm；
  3) 量盒内每个顶点的位移：跟手走的 > DISP/2，不动的 < 1mm；
  4) 对不动的顶点做绑定反查：按组名把权重加起来，看它实际绑在哪。

用法： SIDE=L REGION=hand blender -b --factory-startup --python hand_dead_probe.py -- <blend>
环境： DISP（默认 60，mm）、PAD（默认 0.25）
"""

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rigcheck_util import side_of  # noqa: E402  （唯一口径：rigcheck_util.side_of）
import os
import sys
import numpy as np

try:
    import bpy
except ModuleNotFoundError:                     # pragma: no cover  纯 Python 可 import 纯 helper
    bpy = None

from core.scene_boot import pick_largest_armature, pick_largest_skinned_mesh  # noqa: E402

HAND_FAMS = ("hand", "palm", "f_index", "f_middle", "f_ring", "f_pinky", "thumb",
             "手首", "掌", "人指", "中指", "薬指", "小指", "親指")
PREFIX = ("DEF-", "ORG-", "MCH-", "VIS-", "WGT-")


def base(n):
    for p in PREFIX:
        if n.startswith(p):
            n = n[len(p):]
            break
    parts = n.split(".")
    return parts[0]


def parse_env(environ=None):
    """解析环境变量：返回 (side, disp_m, pad)。DISP 输入为 mm。"""
    env = os.environ if environ is None else environ
    return (env.get("SIDE", "L"), float(env.get("DISP", 60.0)) / 1000.0,
            float(env.get("PAD", 0.25)))


def blend_path(argv=None):
    """取 `--` 后的 blend 路径；无参数返回 None。"""
    if argv is None:
        raw = sys.argv
        if "--" not in raw or raw.index("--") + 1 >= len(raw):
            return None
        return raw[raw.index("--") + 1]
    if "--" in argv:
        i = argv.index("--") + 1
        return argv[i] if i < len(argv) else None
    return argv[0] if argv else None


def hand_bones_of(rig, side):
    return [b for b in rig.data.bones if side_of(b.name) == side and base(b.name) in HAND_FAMS]


def bone_world_points(bones, matrix_world):
    pts = []
    for b in bones:
        pts.append(np.array(matrix_world @ b.head_local))
        pts.append(np.array(matrix_world @ b.tail_local))
    return np.array(pts)


def expanded_box(pts, pad):
    """骨端点包围盒按 pad×跨距外扩；返回 (lo, hi)。"""
    lo, hi = pts.min(0), pts.max(0)
    p = pad * (hi - lo)
    return lo - p, hi + p


def points_in_box(rest_v, lo, hi):
    return [i for i in range(len(rest_v))
            if not (np.any(rest_v[i] < lo) or np.any(rest_v[i] > hi))]


def choose_control_name(names, side):
    return next((c + ".%s" % side for c in ("hand_fk", "hand_ik", "hand_tweak", "手首")
                 if c + ".%s" % side in names), None)


def pick_def_bone(bones):
    return sorted((b.name for b in bones),
                  key=lambda n: (0 if n.startswith("DEF-") else 1, len(n)))[0]


def classify_displacement(disp, bone_delta):
    """返回 (moved, dead)：moved > 0.5×max(实测骨移,1mm)，dead < 1mm。"""
    moved = disp > 0.5 * max(bone_delta, 1.0)
    dead = disp < 1.0
    return moved, dead


def weight_mass(vertices, indices, group_names):
    """对指定顶点累计正向权重；返回 (mass_by_group, unweighted_count)。"""
    mass = {}
    unweighted = 0
    for idx in indices:
        gs = [(group_names[g.group], g.weight) for g in vertices[int(idx)].groups if g.weight > 0]
        if not gs:
            unweighted += 1
        for n, w in gs:
            mass[n] = mass.get(n, 0.0) + w
    return mass, unweighted


def top_weights(mass, limit=8):
    return sorted(mass.items(), key=lambda kv: -kv[1])[:limit]


def _rest_world(mesh):
    mw = np.array(mesh.matrix_world)
    return (mw[:3, :3] @ np.array([tuple(v.co) for v in mesh.data.vertices], dtype=float).T).T + mw[:3, 3]


def _evaluated_world(mesh):
    dg = bpy.context.evaluated_depsgraph_get()
    ev = mesh.evaluated_get(dg)
    me = ev.to_mesh()
    m = np.array(mesh.matrix_world)
    v = (m[:3, :3] @ np.array([tuple(x.co) for x in me.vertices], dtype=float).T).T + m[:3, 3]
    ev.to_mesh_clear()
    return v


def clear_actions(rig):
    killed = []
    for o in (rig,) + tuple(bpy.data.objects):
        ad = getattr(o, "animation_data", None)
        if ad and ad.action:
            killed.append(ad.action.name)
            ad.action = None
    return killed


def mute_constraints(rig):
    ncons = 0
    for p_ in rig.pose.bones:
        for c in p_.constraints:
            if not c.mute:
                c.mute = True
                ncons += 1
    return ncons


def main(argv=None):
    side, disp, pad = parse_env()
    path = blend_path(argv)
    if not path:
        print("SKIP 缺 blend 路径")
        return 2
    if bpy is None:
        print("SKIP 需在 blender 下运行（本机无 bpy）")
        return 0
    bpy.ops.wm.open_mainfile(filepath=path)
    rig = pick_largest_armature()
    mesh = pick_largest_skinned_mesh(rig)
    killed = clear_actions(rig)
    rest_v = _rest_world(mesh)
    bones = hand_bones_of(rig, side)
    if not bones:
        print("SKIP 无手骨（%s）" % side)
        return 2
    pts = bone_world_points(bones, rig.matrix_world)
    lo, hi = expanded_box(pts, pad)
    box = points_in_box(rest_v, lo, hi)
    gn = [g.name for g in mesh.vertex_groups]
    names = {b.name for b in rig.data.bones}

    # 有 rigify 控制骨就走控制骨（DEF 是约束驱动的，直接改会被覆盖）；没有才断约束
    ctrl = choose_control_name(names, side)
    ncons = 0
    if ctrl is None:
        ncons = mute_constraints(rig)
        ctrl = pick_def_bone(bones)
    hand = ctrl
    base_v = _evaluated_world(mesh)       # 断约束后的基线：与静止姿态的差不算响应
    pb = rig.pose.bones[hand]
    before = pb.location[:]
    pb.location = (before[0], before[1] + disp, before[2])
    bpy.context.view_layer.update()
    ev_v = _evaluated_world(mesh)
    mp = np.array(rig.matrix_world @ pb.matrix)[:3, 3]
    m0 = np.array(rig.matrix_world @ pb.bone.matrix_local)[:3, 3]
    bone_delta = float(np.linalg.norm(mp - m0)) * 1000.0
    pb.location = before
    bpy.context.view_layer.update()

    disp_arr = np.linalg.norm(ev_v[box] - base_v[box], axis=1) * 1000.0
    moved, dead = classify_displacement(disp_arr, bone_delta)
    mass, unweighted = weight_mass(mesh.data.vertices, np.array(box)[dead], gn)
    top = top_weights(mass)

    if moved.sum() == 0:
        # 激励无效：盒内一个顶点都没跟手走，可能是姿态通道被约束/IK 开关掐死（实测 rigify 的
        # hand_fk / hand_ik 直接改 location 对网格零位移），此时 0.0mm 不能当作「不跟手」的证据。
        print("EXCITATION_INERT[%s/%s] 骨=%s 实移 %.1fmm 盒内 %d 顶点全部未动 —— 本读数不可用作结论"
              % (side, base(hand), hand, bone_delta, len(box)))
        return 3

    print("DEAD[%s/%s] %s 骨=%s 停约束 %d 静音 action %d 盒 %d 顶点 设定 %.0fmm 实移 %.0fmm"
          % (side, base(hand), os.path.basename(path), hand, ncons, len(killed), len(box),
             disp * 1000, bone_delta))
    print("  跟手(>%.0fmm) %d ｜ 不动(<1mm) %d ｜ 中间态 %d"
          % (0.5 * max(bone_delta, 1.0), moved.sum(), dead.sum(), len(box) - moved.sum() - dead.sum()))
    print("  位移 p50 %.1fmm p99 %.1fmm max %.1fmm" % (
        float(np.percentile(disp_arr, 50)), float(np.percentile(disp_arr, 99)), float(disp_arr.max())))
    print("  不动顶点 %d 个，其中无任何权重 %d 个；实际绑定 top：%s"
          % (int(dead.sum()), unweighted,
             ", ".join("%s:%.1f" % (n, w) for n, w in top) or "-"))
    return 0


if __name__ == "__main__":
    sys.exit(main())