"""B-Bone 剥离实验：同一件在「多段形变」与「关段=纯 LBS」两种状态下测同一残差。

若关段后残差显著下降 → 残差里确有逐段样条形成分（B-Bone 干扰成立）；
若几乎不变 → 残差主要来自权重，B-Bone 只是次要项。

同时输出 e_full（全权重 LBS 预测 vs 实测），关段后 e_full 应趋近 0。
"""
import bpy, sys, os
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
from core.rigid import pose_matrices, residual_mm, rest_matrices, rigid_apply  # noqa: E402
from core.foot_pose import (FOOT_GROUP_CANDS, FOOT_IK_CANDS, foot_region_vertices, region_diagonal_mm, side_candidates)  # noqa: E402
from core.weight import lbs_full  # noqa: E402
from core.eval import vert_array  # noqa: E402  （唯一实现：core/eval.py）
from core.scene_boot import open_rig_mesh, rig_mesh_rest  # noqa: E402
from tools.rig import rig_health as rh

SD = os.environ.get("SIDE", "L")
IK = side_candidates(FOOT_IK_CANDS, SD)
GRP = side_candidates(FOOT_GROUP_CANDS, SD)
BONE = GRP
CHAIN = tuple(n + ".%s" % SD for n in ("DEF-shin", "DEF-shin.001", "DEF-foot", "DEF-foot.001",
         "DEF-toe", "DEF-toe.001", "足", "足首", "かかと", "つま先"))


def snap(mesh):

    return vert_array(mesh, world=False)   # 唯一实现：core/eval.py



def measure(rig, mesh, rest_v, region, ik, fb, D):
    base = rig.pose.bones[ik].location[:]
    l = list(base); l[2] += 0.15 * D / 1000.0
    rig.pose.bones[ik].location = l
    rh.settle()
    ev = snap(mesh)
    pose_m = pose_matrices(rig)
    rig.pose.bones[ik].location = base
    rh.settle()

    rest_m = rest_matrices(rig)
    d = pose_m[fb] @ np.linalg.inv(rest_m[fb])
    own = rigid_apply(d, rest_v[region])
    e_own = residual_mm(ev[region], own)

    full = lbs_full(mesh, region, rest_m, pose_m, rest_v)
    e_full = residual_mm(ev[region], full)
    return e_own, e_full


def main():
    path = _argv()[0]
    rig, mesh = open_rig_mesh(path)
    names = {b.name for b in rig.data.bones}
    ik = next((n for n in IK if n in names), None)
    grp = next((g for g in GRP if g in mesh.vertex_groups), None)
    fb = next((n for n in BONE if n in names), None)
    if not (ik and grp and fb):
        print("SKIP 缺骨/组"); return 2
    rest_v, _ = rig_mesh_rest(rig, mesh)
    region = foot_region_vertices(mesh, grp)
    D = region_diagonal_mm(rest_v, region)
    chain = sum(float(rig.pose.bones[b].length) for b in CHAIN if b in names) * 1000.0
    nseg = sum(1 for b in rig.data.bones if b.bbone_segments > 1)

    rh.force_ik(rig); rh.settle()
    e_own1, e_full1 = measure(rig, mesh, rest_v, region, ik, fb, D)

    # 关段：所有多段骨退回单段（纯 LBS）
    for b in rig.data.bones:
        if b.bbone_segments > 1:
            b.bbone_segments = 1
    bpy.context.view_layer.update()
    rh.settle()
    e_own2, e_full2 = measure(rig, mesh, rest_v, region, ik, fb, D)

    def s(x):
        return "p50 %.2f p99 %.2f max %.2f" % (np.percentile(x, 50), np.percentile(x, 99), x.max())

    print("BB[%s] %s n=%d D=%.0f chain=%.0f seg_bones=%d" % (SD, os.path.basename(path), len(region), D, chain, nseg))
    print("  多段(原状)  e_own %s | e_full %s" % (s(e_own1), s(e_full1)))
    print("  关段(纯LBS) e_own %s | e_full %s" % (s(e_own2), s(e_full2)))
    print("  残差下降 p99: %.2f → %.2f mm；归一(chain) %.4f → %.4f"
          % (np.percentile(e_own1, 99), np.percentile(e_own2, 99),
             np.percentile(e_own1, 99) / chain, np.percentile(e_own2, 99) / chain))
    return 0


if __name__ == "__main__":
    sys.exit(main())
