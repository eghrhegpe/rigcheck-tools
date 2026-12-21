# -*- coding: utf-8 -*-
"""core/section_matrix.py — 一屏看全：多骨 × 多角度各切一刀，拼成矩阵图。

    blender -b x.blend --python section_matrix.py -- \
        --part cloth_top --bones DEF-spine.002,DEF-spine.003,DEF-spine.004 \
        --degs -70,-50,-30,30,50,70 --outdir /tmp/mat

为什么要有（2026-12-09）：单看一格（`spine.004 -30°`）容易被当成挑出来的证据。
矩阵把「同一件、不同骨、不同角度」摊在一张图上：哪几格坏、哪几格本来就没事，一眼扫完。

每格：`hottest_z` 定刀面 → `render_slice(hot=True)` 出图，同时用 `pose_sweep` 量
该格 p99.9，文件名带读数，拼图时直接当标签。复用 `section_compare` 的切/拍与
`pose_sweep.sweep` 的判据，不另立一套口径。
"""
import os
import sys
import tempfile
from pathlib import Path

try:  # Blender 宿主；纯 Python 单测可按需 stub
    import bpy  # noqa: F401
except Exception:  # noqa: BLE001
    bpy = None

from core import pose_sweep as ps    # noqa: E402
from core import pose_state          # noqa: E402
from core import section_compare as sc  # noqa: E402
from rigcheck_util import parse_kv_argv  # noqa: E402


def render_cells(part, bones, degs, outdir, px=240, scale=0.34, z_default=None):
    """跑完整矩阵的格子：每格量 p99.9 + 切一刀。返回 [(tag,bone,deg,z,p999,spike,n_hot,png)]。

    闸门自动出图也走它（bind_gate 判红时按最坏骨出一行），口径只有这一处。
    """
    import bpy
    from core import pose_util as pu
    outdir = Path(str(outdir))
    outdir.mkdir(parents=True, exist_ok=True)
    arm = sc._main_armature()
    tgt = bpy.data.objects.get(part)
    if arm is None or tgt is None:
        return []
    res = []
    with pose_state.preserve_rotation_modes(arm, clear=ps._clear, flush=ps._flush):
        for b in bones:
            for d in degs:
                tag = "%s_%+.0f" % (b.replace("DEF-", "").replace(".", "-"), d)
                rows = ps.sweep(arm, [tgt], [b], [d], [0.0])
                p999 = rows[0]["p999"] if rows else 0.0
                spike = rows[0].get("spike_rate", 0.0) if rows else 0.0
                pu.unmute_all()
                ps._clear(arm)
                z, n_hot = sc.hottest_z(part, b, d)
                if z is None:
                    continue
                if n_hot == 0 and z_default:
                    z = float(z_default)
                png = str(outdir / ("%s.png" % tag))
                # 矩阵每格装的是单件：固定画幅会把小件拍成一角 → 自适应包围盒（fit=True）
                sc.render_slice(part, z, png, px=px, scale=scale, hot=True, fit=True)
                res.append((tag, b, d, z, p999, spike, n_hot, png))
    return res


from core.section_grid import compose_grid  # noqa: E402,F401（拼图在纯 python 侧跑）

def main(argv=None):
    o = parse_kv_argv(argv)
    part = str(o.get("part", "cloth_top"))
    bones = [b.strip() for b in str(o.get("bones", "")).split(",") if b.strip()]
    degs = [float(x) for x in str(o.get("degs", "")).split(",") if x.strip()]
    outdir = Path(str(o.get("outdir", os.path.join(tempfile.gettempdir(), "mat"))))
    if not bones or not degs:
        print("matrix 需要 --bones 与 --degs", file=sys.stderr)
        return 2
    rows = render_cells(part, bones, degs, outdir, px=int(o.get("px", 240)),
                        scale=float(o.get("scale", 0.34)), z_default=o.get("z-default"))
    if not rows:
        print("matrix 找不到骨架或件 %s" % part, file=sys.stderr)
        return 2
    for tag, b, d, z, p999, spike, n_hot, png in rows:
        print("MATRIX %s|%s|%.0f|%.3f|%.3f|%.4f|%d|%s"
              % (tag, b, d, z, p999, spike, n_hot, png))
    out = o.get("out")
    if out:
        compose_grid(rows, str(out), str(o.get("title") or ("%s：%d 骨 × %d 角度" % (part, len(bones), len(degs)))))
        print("MATRIX GRID %s" % out)
    return 0
