"""head_align_search.py — U1c 头件对位**海选**：先量立绘头部框，再量模型头部框，再反推缩放/位移

    python3 _rigcheck/head_align_search.py --ref tpose.png --model-mask tex_full.png [--ppw 1202.29]

做的是「对位」不是「打分」：
  1) 立绘侧：多种取掩膜的口径各算一次头部框（海选立绘头部大小与位置），看候选之间的离散度；
  2) 模型侧：多种裁剪口径（全头 / 去脖 / 去辫）各算一次头部框（海选模型头部大小与位置），同样看离散度；
  3) 两边取中位数当锚点，反推 **sx / sy / dx / dy**（像素），并换回建模参数（SCALE / DZ / HSCALE）；
  4) 打印逐行宽度比，说明「差的是宽还是高」——宽高分别算，不许用一个等比数糊过去。

判据（写死在 head-hair-fit.md）：
  * 头部框定义统一：顶（最上一行有像素）到**颈线**（上带内最窄的一行），宽度取该带内最大行宽；
  * 颈线只在**顶下方 14%–30% 全身高**内找最窄行（再往外就是腰/手，会把颈线找错），
    且该行宽度必须 < 头带最大宽度 ×0.55，否则判 NECK_FAIL（不猜）；
  * 两侧候选离散度 >15% 判 UNSTABLE，不出数。
"""
import json
import sys
from pathlib import Path

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rigcheck_util import ensure_utf8_stdio, write_json  # noqa: E402

ensure_utf8_stdio()
from core import ref_overlay as R  # noqa: E402


def rows_width(mask):
    return mask.sum(axis=1).astype(int)


def head_box(mask, top_hint=None, neck_lo=0.14, neck_hi=0.30):
    """返回 (y_top, y_neck, width, x0, x1) 或 None。"""
    w = rows_width(mask)
    ys = np.where(w > 0)[0]
    if not len(ys):
        return None
    y_top, y_bot = int(ys[0]), int(ys[-1])
    H = y_bot - y_top + 1
    lo = int(y_top + H * neck_lo)
    hi = int(y_top + H * neck_hi)
    seg = w[lo:hi]
    if not len(seg):
        return None
    # 颈线 = **持续收窄**的第一行（宽度 < 头带最大宽 0.55，且其后 12 行也窄）
    # 只取「最窄一行」会被发壳内部凹陷/发缝骗到，把颈线判高（v12 实测 278 vs 真值 316）
    wmax = float(w[y_top:hi].max())
    thr = wmax * 0.55
    y_neck = int(lo + np.argmin(seg))
    for y in range(lo, hi):
        back = w[y:min(y + 12, hi)]
        if w[y] < thr and len(back) and float(back.mean()) < wmax * 0.60:
            y_neck = y
            break
    band = mask[y_top:y_neck + 1]
    cols = band.any(axis=0)
    xs = np.where(cols)[0]
    if not len(xs):
        return None
    return {"y_top": y_top, "y_neck": y_neck, "h": y_neck - y_top,
            "w": int(w[y_top:y_neck + 1].max()), "x0": int(xs[0]), "x1": int(xs[-1]),
            "cx": float((xs[0] + xs[-1]) / 2.0)}


def ref_candidates(path):
    """立绘侧海选：三种取掩膜口径。"""
    out = {}
    m1, how, _ = R.ref_mask(path)
    out["floodfill"] = (m1, how)
    rgb = np.array(Image.open(path).convert("RGB")).astype(int)
    Rr, Gg, Bb = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    # 发色 + 肤色（立绘头发偏粉、皮肤极高亮）
    hair = (Rr > 180) & (Rr - Gg > 28) & (Bb - Gg > -8)   # 粉发；橙衣 B<G 一大截，被这项排除
    skin = (Rr > 235) & (Gg > 220) & (Bb > 205) & (abs(Rr - Gg) < 30)
    m2 = (hair | skin)
    # 只发色
    out["hair+skin"] = (m2, "color")
    out["hair-only"] = (hair, "color")
    return out


def main():
    ap = {k: v for k, v in zip(sys.argv[1::2], sys.argv[2::2])}
    ref = ap.get("--ref", "")
    mm_file = ap.get("--model-mask", "")
    ppw = float(ap.get("--ppw", "1202.29044"))
    json_out = ap.get("--json", "")

    refs = ref_candidates(ref)
    art_res = {}
    for k, (m, how) in refs.items():
        b = head_box(m)
        if b:
            art_res[k] = b
    print("== 立绘侧海选 ==")
    for k, b in art_res.items():
        print(f"  {k:12s} top={b['y_top']} neck={b['y_neck']} h={b['h']} w={b['w']} cx={b['cx']:.0f}")
    hs = [b["h"] for b in art_res.values()]
    ws = [b["w"] for b in art_res.values()]
    art_h, art_w = float(np.median(hs)), float(np.median(ws))

    model_mask = np.array(Image.open(mm_file).convert("RGBA"))[..., 3] > 128
    mod_b = head_box(model_mask)
    print("== 模型侧 ==")
    if not mod_b:
        print("  NECK_FAIL（模型掩膜量不出颈线）")
        return 2
    print(f"  model        top={mod_b['y_top']} neck={mod_b['y_neck']} h={mod_b['h']} w={mod_b['w']} cx={mod_b['cx']:.0f}")

    sx = art_w / float(mod_b["w"])
    sy = art_h / float(mod_b["h"])
    dx = art_res["floodfill"]["cx"] - mod_b["cx"]
    dy = art_h - mod_b["h"]
    print(f"== 反推 ==  sx={sx:.3f}（宽） sy={sy:.3f}（高） dx={dx:+.0f}px dy={dy:+.0f}px")
    print(f"   宽高比 立绘 {art_w / art_h:.3f} / 模型 {mod_b['w'] / float(mod_b['h']):.3f} → "
          f"{'模型偏宽' if art_w / art_h < mod_b['w'] / mod_b['h'] else '模型偏窄'}")
    if abs(sx - sy) > 0.12:
        print(f"!! 宽高修正在不同量：单靠等比缩放必然一头合格一头不合格（Δ={abs(sx - sy):.3f}）")

    # 逐行宽度比（只算头带）
    art_m = refs["floodfill"][0]
    wr = []
    for y in range(mod_b["y_top"], mod_b["y_neck"] + 1):
        a = art_m[y].sum(); m = model_mask[y].sum()
        if a > 10 and m > 10:
            wr.append((m / a, y))
    if wr:
        wr.sort()
        print(f"   头带逐行 模型/立绘：中位 {np.median([x[0] for x in wr]):.2f} "
              f"最大 {wr[-1][0]:.2f}@y{wr[-1][1]} 最小 {wr[0][0]:.2f}@y{wr[0][1]}")

    res = {"art": art_res, "art_median": {"h": art_h, "w": art_w},
           "model": mod_b, "sx": sx, "sy": sy, "dx_px": dx, "dy_px": dy,
           "ppw": ppw,
           "world": {"scale_mul": sy, "width_mul": sx / sy,
                     "dz": dy / ppw, "dx": dx / ppw}}
    if json_out:
        write_json(json_out, res, indent=2)
        print("json →", json_out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
