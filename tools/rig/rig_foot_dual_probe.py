"""双口径足部探针：同一件同时给出
  shipped —— 资产原样（rigify 多段 B-Bone 生效）的可见偏差
  lbs     —— 关段（bbone_segments=1）后的纯 LBS 偏差 = 权重污染真值
两侧一次跑完；姿态 = 分腿 0.6D + 单挪本侧足 IK 0.15D（与定稿口径一致）。
"""
import bpy, sys, os
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core.cli import payload as _argv  # noqa: E402
from core.rigid import pose_matrices, residual_mm, rigid_apply  # noqa: E402
from core.foot_pose import (FOOT_CHAIN_FAMS, FOOT_GROUP_CANDS, FOOT_IK_CANDS, apply_split_foot_pose, foot_region_vertices, region_diagonal_mm, restore_foot_pose)  # noqa: E402
from core.scene_boot import open_rig_mesh, rig_mesh_rest  # noqa: E402
from core.weight import lbs_full  # noqa: E402
from core.eval import vert_array  # noqa: E402  （唯一实现：core/eval.py）
from tools.rig import rig_health as rh
from rigcheck_util import pick_by_side


def snap(mesh):

    return vert_array(mesh, world=False)   # 唯一实现：core/eval.py



def pick(names, cands, sd):
    return pick_by_side(names, cands, sd, depth=2)   # 唯一实现：rigcheck_util.pick_by_side


def main():
    path = _argv()[0]
    rig, mesh = open_rig_mesh(path)
    names = {b.name for b in rig.data.bones}
    rest_v, rest_m = rig_mesh_rest(rig, mesh)
    nseg = sum(1 for b in rig.data.bones if b.bbone_segments > 1)
    stride = min([b for b in rig.data.bones if 'foot_ik' in b.name.lower() or '足ＩＫ' in b.name],
                 key=lambda b: b.name, default=None)

    def measure(sd):
        ik = pick(names, FOOT_IK_CANDS, sd)
        grp = pick(names, FOOT_GROUP_CANDS, sd)
        fb = grp
        if not (ik and grp):
            return None
        region = foot_region_vertices(mesh, grp)
        D = region_diagonal_mm(rest_v, region)
        fams = FOOT_CHAIN_FAMS
        chain = sum(float(rig.pose.bones[f + suf].length) * 1000.0
                    for f in fams for suf in ("." + sd, "." + sd + ".001", "." + sd + ".002")
                    if f + suf in names)
        ik_o = pick(names, FOOT_IK_CANDS, "R" if sd == "L" else "L")
        b_me = rig.pose.bones[ik].location[:]
        b_op = rig.pose.bones[ik_o].location[:] if ik_o else None
        # 分腿：本侧 +0.6D、对侧 −0.6D（与定稿口径一致）
        apply_split_foot_pose(rig, ik, ik_o, sd, D, rh.settle)
        ev = snap(mesh)
        pose_m = pose_matrices(rig, names)
        restore_foot_pose(rig, ik, ik_o, b_me, b_op, rh.settle)
        d = pose_m[fb] @ np.linalg.inv(rest_m[fb])
        own = rigid_apply(d, rest_v[region])
        e_own = residual_mm(ev[region], own)
        full = lbs_full(mesh, region, rest_m, pose_m, rest_v)
        e_full = residual_mm(ev[region], full)
        return dict(n=len(region), D=D, chain=chain, own=e_own, full=e_full)

    rh.force_ik(rig); rh.settle()
    A = {sd: measure(sd) for sd in ("L", "R")}
    for b in rig.data.bones:
        if b.bbone_segments > 1:
            b.bbone_segments = 1
    bpy.context.view_layer.update(); rh.settle()
    B = {sd: measure(sd) for sd in ("L", "R")}

    print("DUAL %s seg_bones=%d" % (os.path.basename(path), nseg))
    for sd in ("L", "R"):
        for tag, r in (("shipped", A[sd]), ("lbs", B[sd])):
            if not r:
                print("  %s %s 缺骨" % (sd, tag)); continue
            p99 = np.percentile(r["own"], 99)
            ef = np.percentile(r["full"], 99)
            print("  %s %-7s n=%d chain=%.0f  p99 %.2fmm (%.4f/chain)  e_full %.2fmm"
                  % (sd, tag, r["n"], r["chain"], p99, p99 / r["chain"], ef))
    return 0


if __name__ == "__main__":
    sys.exit(main())
