# -*- coding: utf-8 -*-
"""section_matrix.py — 一屏看全：多骨 × 多角度各切一刀，拼成矩阵图。

    blender -b x.blend --python section_matrix.py -- \
        --part cloth_top --bones DEF-spine.002,DEF-spine.003,DEF-spine.004 \
        --degs -70,-50,-30,30,50,70 --outdir /tmp/mat

为什么要有（2026-12-09）：单看一格（`spine.004 -30°`）容易被当成挑出来的证据。
矩阵把「同一件、不同骨、不同角度」摊在一张图上：哪几格坏、哪几格本来就没事，一眼扫完。

每格：`hottest_z` 定刀面 → `render_slice(hot=True)` 出图，同时用 `pose_sweep` 量
该格 p99.9，文件名带读数，拼图时直接当标签。复用 `section_compare` 的切/拍与
`pose_sweep.sweep` 的判据，不另立一套口径。
"""
import sys
from pathlib import Path

import bpy

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import pose_sweep as ps  # noqa: E402
import section_compare as sc  # noqa: E402
from rigcheck_util import parse_kv_argv  # noqa: E402


def main(argv=None):
    o = parse_kv_argv(argv)
    part = str(o.get("part", "cloth_top"))
    bones = [b.strip() for b in str(o.get("bones", "")).split(",") if b.strip()]
    degs = [float(x) for x in str(o.get("degs", "")).split(",") if x.strip()]
    outdir = Path(str(o.get("outdir", "/tmp/mat")))
    outdir.mkdir(parents=True, exist_ok=True)
    if not bones or not degs:
        print("matrix 需要 --bones 与 --degs", file=sys.stderr)
        return 2
    arm = sc._main_armature()
    tgt = bpy.data.objects.get(part)
    if arm is None or tgt is None:
        print("matrix 找不到骨架或件 %s" % part, file=sys.stderr)
        return 2
    for b in bones:
        for d in degs:
            tag = "%s_%+.0f" % (b.replace("DEF-", "").replace(".", "-"), d)
            # 先量后切：sweep 会自己摆姿势，hottest_z 再摆一次并把姿势留在 render 那一刻，
            # 保证「量到的那格」和「画出来的那格」是同一个姿势（顺序反了就会差一档）
            rows = ps.sweep(arm, [tgt], [b], [d], [0.0])
            p999 = rows[0]["p999"] if rows else 0.0
            spike = rows[0].get("spike_rate", 0.0) if rows else 0.0
            # sweep 会把整套骨架留在 T-pose 基底上（拍出来是横着的袖子，不是胸前那一圈）；
            # 画之前必须先把约束/姿势清回静止，再由 hottest_z 只摆这一根
            import pose_util as pu
            pu.unmute_all()
            ps._clear(arm)
            z, n_hot = sc.hottest_z(part, b, d)
            # 该格没有热边时 hottest_z 退到「顶点 z 中位数」= 腰线，切出来是一圈空袖子；
            # 用 --z-default 把这种格子拉回撕裂带，否则矩阵里一半格子拍的是别的东西
            zdef = o.get("z-default")
            if n_hot == 0 and zdef:
                z = float(zdef)
            if z is None:
                print("MATRIX SKIP %s" % tag)
                continue
            png = str(outdir / ("%s.png" % tag))
            sc.render_slice(part, z, png, px=int(o.get("px", 240)),
                            scale=float(o.get("scale", 0.34)), hot=True)
            print("MATRIX %s|%s|%.0f|%.3f|%.3f|%.4f|%d|%s"
                  % (tag, b, d, z, p999, spike, n_hot, png))
    return 0


if __name__ == "__main__":
    sys.exit(main())
