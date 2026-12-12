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
import os as _os, sys as _sys
from rigcheck_util import side_of  # noqa: E402  （唯一口径：rigcheck_util.side_of）
import os
import sys
import bpy
import numpy as np

import rig_health as rh

SD = os.environ.get("SIDE", "L")
DISP = float(os.environ.get("DISP", 60.0)) / 1000.0
PAD = float(os.environ.get("PAD", 0.25))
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


def main():
    path = sys.argv[sys.argv.index("--") + 1]
    bpy.ops.wm.open_mainfile(filepath=path)
    rig = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda o: len(o.data.bones))
    mesh = max([o for o in bpy.data.objects if o.type == 'MESH'
                and any(m.type == 'ARMATURE' and m.object == rig for m in o.modifiers)],
               key=lambda o: len(o.data.vertices))
    killed = []
    for o in (rig,) + tuple(bpy.data.objects):
        ad = getattr(o, "animation_data", None)
        if ad and ad.action:
            killed.append(ad.action.name)
            ad.action = None
    ncons = 0   # 只在没有控制骨时才断约束（断约束本身会改姿态，必须另取基线）

    mw = np.array(mesh.matrix_world)
    rest_v = (mw[:3, :3] @ np.array([tuple(v.co) for v in mesh.data.vertices], dtype=float).T).T + mw[:3, 3]

    bones = [b for b in rig.data.bones if side_of(b.name) == SD and base(b.name) in HAND_FAMS]
    if not bones:
        print("SKIP 无手骨（%s）" % SD)
        return 2
    pts = []
    for b in bones:
        pts.append(np.array(rig.matrix_world @ b.head_local))
        pts.append(np.array(rig.matrix_world @ b.tail_local))
    pts = np.array(pts)
    lo, hi = pts.min(0), pts.max(0)
    pad = PAD * (hi - lo)
    lo, hi = lo - pad, hi + pad
    box = [i for i in range(len(mesh.data.vertices))
           if not (np.any(rest_v[i] < lo) or np.any(rest_v[i] > hi))]
    gn = [g.name for g in mesh.vertex_groups]

    names = {b.name for b in rig.data.bones}

    def M():
        dg = bpy.context.evaluated_depsgraph_get()
        ev = mesh.evaluated_get(dg)
        me = ev.to_mesh()
        m = np.array(mesh.matrix_world)
        v = (m[:3, :3] @ np.array([tuple(x.co) for x in me.vertices], dtype=float).T).T + m[:3, 3]
        ev.to_mesh_clear()
        return v

    # 有 rigify 控制骨就走控制骨（DEF 是约束驱动的，直接改会被覆盖）；没有才断约束
    ctrl = next((c + ".%s" % SD for c in ("hand_fk", "hand_ik", "hand_tweak", "手首") if c + ".%s" % SD in names), None)
    if ctrl is None:
        for p_ in rig.pose.bones:
            for c in p_.constraints:
                if not c.mute:
                    c.mute = True
                    ncons += 1
        ctrl = sorted((b.name for b in bones), key=lambda n: (0 if n.startswith("DEF-") else 1, len(n)))[0]
    hand = ctrl
    base_v = M()                     # 断约束后的基线：与静止姿态的差不算响应
    pb = rig.pose.bones[hand]
    before = pb.location[:]
    pb.location = (before[0], before[1] + DISP, before[2])
    bpy.context.view_layer.update()
    ev_v = M()
    mp = np.array(rig.matrix_world @ pb.matrix)[:3, 3]
    m0 = np.array(rig.matrix_world @ pb.bone.matrix_local)[:3, 3]
    bone_delta = float(np.linalg.norm(mp - m0)) * 1000.0
    pb.location = before
    bpy.context.view_layer.update()

    disp = np.linalg.norm(ev_v[box] - base_v[box], axis=1) * 1000.0
    moved = disp > 0.5 * max(bone_delta, 1.0)
    dead = disp < 1.0

    mass = {}
    unweighted = 0
    for i in np.array(box)[dead]:
        gs = [(gn[g.group], g.weight) for g in mesh.data.vertices[int(i)].groups if g.weight > 0]
        if not gs:
            unweighted += 1
        for n, w in gs:
            mass[n] = mass.get(n, 0.0) + w
    top = sorted(mass.items(), key=lambda kv: -kv[1])[:8]

    if moved.sum() == 0:
        # 激励无效：盒内一个顶点都没跟手走，可能是姿态通道被约束/IK 开关掐死（实测 rigify 的
        # hand_fk / hand_ik 直接改 location 对网格零位移），此时 0.0mm 不能当作「不跟手」的证据。
        print("EXCITATION_INERT[%s/%s] 骨=%s 实移 %.1fmm 盒内 %d 顶点全部未动 —— 本读数不可用作结论"
              % (SD, base(hand), hand, bone_delta, len(box)))
        return 3

    print("DEAD[%s/%s] %s 骨=%s 停约束 %d 静音 action %d 盒 %d 顶点 设定 %.0fmm 实移 %.0fmm"
          % (SD, base(hand), os.path.basename(path), hand, ncons, len(killed), len(box),
             DISP * 1000, bone_delta))
    print("  跟手(>%.0fmm) %d ｜ 不动(<1mm) %d ｜ 中间态 %d"
          % (0.5 * max(bone_delta, 1.0), moved.sum(), dead.sum(), len(box) - moved.sum() - dead.sum()))
    print("  位移 p50 %.1fmm p99 %.1fmm max %.1fmm" % (
        float(np.percentile(disp, 50)), float(np.percentile(disp, 99)), float(disp.max())))
    print("  不动顶点 %d 个，其中无任何权重 %d 个；实际绑定 top：%s"
          % (int(dead.sum()), unweighted,
             ", ".join("%s:%.1f" % (n, w) for n, w in top) or "-"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
