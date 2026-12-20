# -*- coding: utf-8 -*-
"""uv_seam_atlas.py — 按 UV 片（chart）上色的 atlas 图 + 缝线图，用来「看见分界线」

为什么要有它（2026-12-11）：`uv_shot.py` 的棋盘只能看出岛「在哪、有没有被拉歪」，
看不出**这条缝到底切在头发的哪一处**。头发件的缝隙问题（813 壳被 4 段骨各自转 → 露缝）
本质是 UV 缝位置问题，必须能在背面直接读到：片与片的交界落在发丝折边上（藏得住）
还是落在发绺正面（一眼看见）。

产出两张 2048² 的 UV 空间图，交给 uv_shot.py tex 直接贴回 3D 看：
  1) `<out>_charts.png`：每片一个随机色，片界 = 色界。
  2) `<out>_seams.png`：白底 + 缝线，缝压在折边上的段画黑色、其余画红色。

用法:
  python3 _rigcheck/uv_seam_atlas.py hair.obj --out /tmp/hair_uv
口径与 uv_seam_metrics 完全一致（load_obj / chart_id / dihedral_deg 直接复用，不另立一套）。
"""

import argparse
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import colorsys
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

import uv_seam_metrics as M


def _load_charts(path, res):
    P, F, UVi, UVc = M.load_obj(path)   # F 面对顶点索引 / UVi 面对 UV 索引 / UVc UV 坐标
    # 必须先按位置焊顶点：xatlas/Tripo 会按片复制顶点，不焊则缝两侧没有共享边（缝长读 0）
    inv, first = M.weld_by_position(P, F, UVi)
    Fw = inv[F]
    if len(np.unique(Fw)) < len(P):
        P = P[first]
        F = Fw
    E, e2f = M.build_edges(F)
    # 片标签：chart_id 只比 UV 坐标，对焊接与否不敏感（实测 823 片 vs uv_seam_metrics 811）
    cid = M.chart_id(F, UVi, UVc, E, e2f)
    return {"P": P, "F": F, "UVi": UVi, "UVc": UVc, "E": E, "e2f": e2f,
            "cid": cid, "nchart": int(cid.max()) + 1, "W": res}


def _chart_colors(nchart):
    # 每片一个色相（黄金分割散开），低饱和低亮度差，避免刺眼
    cols = []
    for i in range(nchart):
        h = (i * 0.61803398875) % 1.0
        r, g, b = colorsys.hsv_to_rgb(h, 0.55, 0.95)
        cols.append((int(r * 255), int(g * 255), int(b * 255)))
    return cols


def _draw_charts(ctx, out):
    F, UVi, UVc, cid, W = ctx["F"], ctx["UVi"], ctx["UVc"], ctx["cid"], ctx["W"]
    cols = _chart_colors(ctx["nchart"])
    img = Image.new("RGB", (W, W), (255, 255, 255))
    dr = ImageDraw.Draw(img)
    for fi, f in enumerate(F):
        if cid[fi] < 0:
            continue
        pts = [tuple(UVc[UVi[fi, k]] * W) for k in range(3)]
        dr.polygon(pts, fill=cols[cid[fi]])
    img.save("%s_charts.png" % out)


def _draw_seams(ctx, crease_deg, out):
    P, F, UVi, UVc, E, e2f, cid, W = (ctx[k] for k in ("P", "F", "UVi", "UVc", "E", "e2f", "cid", "W"))
    # 缝线图：缝合边（两侧面不同片）按「是否压折边」分色
    seam = Image.new("RGB", (W, W), (255, 255, 255))
    ds = ImageDraw.Draw(seam)
    ang = M.dihedral_deg(P, F, E, e2f)
    n_crease = n_soft = 0
    for ei, (ia, ib) in enumerate(E):
        fs = e2f[ei]
        if len(fs) != 2:
            continue
        if cid[fs[0]] < 0 or cid[fs[0]] == cid[fs[1]]:
            continue
        on_crease = ang[ei] > crease_deg
        if on_crease:
            n_crease += 1
        else:
            n_soft += 1
        # 该边在两个面里的 (uv) 端：取任一面即可（缝两侧 UV 本就不同，画两侧更像真实缝）
        for face in fs:
            xs, ys = [], []
            for k in range(3):
                if int(F[face, k]) in (int(ia), int(ib)):
                    xs.append(UVc[UVi[face, k]][0] * W)
                    ys.append(UVc[UVi[face, k]][1] * W)
            if len(xs) == 2:
                ds.line(list(zip(xs, ys)), fill=(20, 20, 20) if on_crease else (220, 30, 30), width=2)
    seam.save("%s_seams.png" % out)
    return n_crease, n_soft


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("obj")
    ap.add_argument("--out", required=True, help="输出前缀，会加 _charts.png / _seams.png")
    ap.add_argument("--res", type=int, default=2048)
    ap.add_argument("--crease-deg", type=float, default=40.0)
    a = ap.parse_args(argv)
    ctx = _load_charts(a.obj, a.res)
    _draw_charts(ctx, a.out)
    n_crease, n_soft = _draw_seams(ctx, a.crease_deg, a.out)
    print("UVSEAM_ATLAS charts=%d seam_edges=%d crease=%d soft=%d out=%s_{charts,seams}.png"
          % (ctx["nchart"], n_crease + n_soft, n_crease, n_soft, a.out))
    return 0

if __name__ == "__main__":
    sys.exit(main())
