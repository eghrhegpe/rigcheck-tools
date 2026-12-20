"""bone_extent.py — 每根骨「实际占了哪块空间」：顶点数 + 包围盒(mm) + 离骨轴均值

    blender -b asset.blend -P bone_extent.py -- [--tol 0.08]

硬分段资产最该先看这张表：如果 upper_arm.L 的包围盒横跨整个躯干，
那问题就不是「几个点绑错」，而是整块领地错位。
"""
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy

import numpy as np


import os as _rcu_os, sys as _rcu_sys
from tools.weight.weight_util import dominant, group_names  # noqa: E402

from rigcheck_util import parse_kv_argv as opts  # noqa: E402  （R9-F2：CLI 解析唯一实现）


from riglib import mesh_children  # noqa: E402  （R9-F3：与公共实现同体，不再内联）
from bone_geom import point_seg_dist, world_segs, world_verts  # noqa: E402


def main():
    o = opts()
    tol = float(o.get("tol", 0.08))
    from bone_geom import pick_armature
    arm = pick_armature(default=None)         # 骨族统一选骨架
    if arm is None:
        print("NO_ARMATURE", file=sys.stderr)
        return 2
    bound = mesh_children(arm)
    if not bound:
        print("NO_MESH", file=sys.stderr)
        return 2
    # 2026-12-19 统一坐标：骨端与顶点都换算到**世界**（原来骨用骨架局部、顶点用网格局部，
    # 两个对象各自带变换时距离/包围盒都会算错）。
    segs = world_segs(arm)                    # 骨端世界坐标（bone_geom 唯一口径）

    print(f"{'bone':<14}{'verts':>8}{'far>%dmm' % int(tol * 1000):>10}"
          f"{'mean_d':>8}{'max_d':>8}   bbox mm (x / y / z)")
    for ob in bound:
        me = ob.data
        n = len(me.vertices)
        co = world_verts(ob)                    # 局部 → 世界（riglib.rest_coords + xform，bone_geom 转发）
        names = group_names(ob)
        # 只认骨架里真有的骨名：莲的 Head/Top 上还挂着 SEL_Hair / SEL_Sleeve_L 这类
        # 「选区记录」组（权重也是 1.0），不排除的话它们会抢走主导权。
        dom = dominant(names, me.vertices, allow=set(segs))
        print(f"\nMESH {ob.name} verts={n}")
        for gi, name in enumerate(names):
            idx = np.nonzero(dom == gi)[0]
            if len(idx) == 0:
                continue
            h, t = segs.get(name, (np.zeros(3), np.zeros(3)))
            dist = point_seg_dist(co[idx], h, t)   # core.geom.seg_dist 唯一实现
            lo, hi = co[idx].min(0) * 1000, co[idx].max(0) * 1000
            print(f"{name:<14}{len(idx):>8}{int((dist > tol).sum()):>10}"
                  f"{dist.mean() * 1000:>8.0f}{dist.max() * 1000:>8.0f}   "
                  f"x[{lo[0]:>5.0f},{hi[0]:>5.0f}] y[{lo[1]:>5.0f},{hi[1]:>5.0f}] z[{lo[2]:>5.0f},{hi[2]:>5.0f}]")
    return 0


if __name__ == "__main__":
    from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）
    raise SystemExit(emit_rc(main()))
