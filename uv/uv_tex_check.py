# -*- coding: utf-8 -*-
"""uv_tex_check.py — 真实贴图搬迁的逐面保真度（不是「看着差不多」）

棋盘替身验不出配对错误：棋盘是低频图案，角对错了也还是相近的灰白格。
真贴图有高频线稿，角一错就整片串色——所以要有独立的一把尺子。

口径：同一个三角形，在旧 UV 处从**源贴图**取色、在新 UV 处从**烘后贴图**取色，
两者按逐面质心做双线性采样，Δ = max(|ΔR|,|ΔG|,|ΔB|) ∈ [0,1]。
恒等对照（--new 传旧 UV 的 obj）用来钉住这条尺子的下限：理想情况 p50 ≈ 0.001。

用法：
  python3 _rigcheck/uv_tex_check.py --old old.obj --new new.obj \\
      --src texture.png --baked baked.png [--json out.json]
"""

import argparse
import json
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))

import uv_seam_metrics as M  # noqa: E402


def read_rgb(path):
    """读 PNG → (h,w,3) float [0,1]，行 0 = 图顶（PIL 序）。"""
    from PIL import Image
    return np.asarray(Image.open(path).convert("RGB"), np.float32) / 255.0


def sample(img, uv, v_up=True):
    """双线性采样。uv 的 v=0 对应图底（OBJ/glTF 约定），故行序要翻；v_up=False 时不翻。"""
    h, w = img.shape[:2]
    x = np.clip(uv[..., 0] * w - 0.5, 0, w - 1)
    y = np.clip((1.0 - uv[..., 1] if v_up else uv[..., 1]) * h - 0.5, 0, h - 1)
    x0 = np.floor(x).astype(int)
    y0 = np.floor(y).astype(int)
    x1 = np.minimum(x0 + 1, w - 1)
    y1 = np.minimum(y0 + 1, h - 1)
    fx = (x - x0)[..., None]
    fy = (y - y0)[..., None]
    return (img[y0, x0] * (1 - fx) * (1 - fy) + img[y0, x1] * fx * (1 - fy)
            + img[y1, x0] * (1 - fx) * fy + img[y1, x1] * fx * fy)


def face_corner_uv(UV, UVp):
    """UV 形如 (nf,3) 的 vt 索引（1-based）→ 逐面三个角的 UV (nf,3,2)。"""
    return UVp[np.asarray(UV, int) - 1]


def face_color(img, UV, UVp, v_up=True):
    """逐面取色：三个角各采一次再平均。

    不在质心采：按面栅格化只填「像素中心落在三角形内」的像素，小面可能一个像素都没占到，
    质心正好落在空洞上会读到黑（第一版就这么把恒等对照读成 p50 0.18）。
    """
    return sample(img, face_corner_uv(UV, UVp), v_up=v_up).mean(1)


def check(old_obj, new_obj, src_png, baked_png, v_up_baked=True):
    Vo, Fo, UVo, UVpo = M.load_obj(old_obj)
    Vn, Fn, UVn, UVpn = M.load_obj(new_obj)
    if len(UVo) != len(UVn):
        raise SystemExit("面数不一致（旧 %d / 新 %d）：先用 uv_swap 的面键映射对齐"
                         % (len(UVo), len(UVn)))
    src = read_rgb(src_png)
    bak = read_rgb(baked_png)
    co = face_color(src, UVo, UVpo)                           # (nf,3)
    cn = face_color(bak, UVn, UVpn, v_up=v_up_baked)
    d = np.abs(co - cn).max(1)                                # 逐通道最大差 → (nf,)
    rep = dict(faces=int(len(d)),
               delta_p50=round(float(np.percentile(d, 50)), 4),
               delta_p95=round(float(np.percentile(d, 95)), 4),
               delta_p99=round(float(np.percentile(d, 99)), 4),
               delta_max=round(float(d.max()), 4),
               gt_010=round(float((d > 0.10).mean()), 4),
               gt_025=round(float((d > 0.25).mean()), 4),
               gt_050=round(float((d > 0.50).mean()), 4))
    return rep, d


def main(argv=None):
    ap = argparse.ArgumentParser(description="真实贴图搬迁的逐面保真度")
    ap.add_argument("--old", required=True, help="旧 UV 的 obj")
    ap.add_argument("--new", required=True, help="新 UV 的 obj")
    ap.add_argument("--src", required=True, help="源贴图 png")
    ap.add_argument("--baked", required=True, help="烘到新 UV 的 png")
    ap.add_argument("--json", default="")
    args = ap.parse_args(argv)

    rep, d = check(args.old, args.new, args.src, args.baked)
    print("UVTEX faces=%(faces)d｜Δ p50 %(delta_p50).4f p95 %(delta_p95).4f p99 %(delta_p99).4f "
          "max %(delta_max).4f｜>0.10 %(gt_010).2f%% >0.25 %(gt_025).2f%% >0.50 %(gt_050).2f%%"
          % dict(rep, gt_010=rep["gt_010"] * 100, gt_025=rep["gt_025"] * 100,
                 gt_050=rep["gt_050"] * 100))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(rep, fh, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
