# -*- coding: utf-8 -*-
"""shot_ssim.py — 两张/两目录截图对照的量化（T0 影子许可证的执行工具，纯 python）

    python3 _rigcheck/shot_ssim.py --ref DIR --cand DIR [--views front,right] [--json]

判什么：尺寸、覆盖率、包围盒（位置/尺度）、灰度 SSIM、平均绝对差、剪影 IoU。
为什么不用肉眼：1164/1166 反复写「凭肉眼判没坏会翻车」；本工具只出读数，不下最终判词。
SSIM 用 64 个 8×8 块的全局均值（不引 skimage）——够判「是不是同一张图」，
但**不能**用 0.98 这种阈值去卡跨 Blender 版本的差异（那是版本差异，不是回归）。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np
from PIL import Image


def load(path: Path) -> np.ndarray:
    return np.asarray(Image.open(path).convert("RGB"), dtype=np.float32) / 255.0


def gray(a: np.ndarray) -> np.ndarray:
    return a @ np.array([0.299, 0.587, 0.114], dtype=np.float32)


def ssim(a: np.ndarray, b: np.ndarray, block: int = 8) -> float:
    """块均值 SSIM（简化版：全局均值/方差，块内统计）。"""
    g1, g2 = gray(a), gray(b)
    if g1.shape != g2.shape:
        return float("nan")
    h, w = g1.shape
    vals = []
    for y in range(0, h - block + 1, block):
        for x in range(0, w - block + 1, block):
            p, q = g1[y:y + block, x:x + block], g2[y:y + block, x:x + block]
            mu1, mu2 = p.mean(), q.mean()
            v1, v2 = p.var(), q.var()
            cov = ((p - mu1) * (q - mu2)).mean()
            c1, c2 = 0.01 ** 2, 0.03 ** 2
            vals.append(((2 * mu1 * mu2 + c1) * (2 * cov + c2)) /
                        ((mu1 ** 2 + mu2 ** 2 + c1) * (v1 + v2 + c2)))
    return float(np.mean(vals)) if vals else float("nan")


def bg_color(a: np.ndarray) -> np.ndarray:
    corners = np.concatenate([a[:4, :4].reshape(-1, 3), a[:4, -4:].reshape(-1, 3),
                              a[-4:, :4].reshape(-1, 3), a[-4:, -4:].reshape(-1, 3)])
    return np.median(corners, axis=0)


def mask(a: np.ndarray, tol: float = 0.06) -> np.ndarray:
    return np.abs(a - bg_color(a)).max(axis=2) > tol


def bbox(m: np.ndarray) -> tuple[int, int, int, int]:
    ys, xs = np.where(m)
    if len(ys) == 0:
        return (0, 0, 0, 0)
    return int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())


def strict_diff(a: np.ndarray, b: np.ndarray, tol: float = 8 / 255.0,
                edge_gain: float = 20 / 255.0, aa_r: int = 1,
                aa_max: float = 26 / 255.0) -> dict:
    """独立于 SSIM 的硬门禁：**排除抗锯齿后**还剩多少真差异。

    参数性质（重要）：`aa_max=26/255` 是**经验值**，来自丛雨/莲两套灰模的实测上限
    （真实对拍最大 21/255）。AA 的中间值幅度随边缘对比度变化——深色/高对比材质可能
    把真实 AA 顶到 26 以上（误判 hard），低对比资产又可能让真差异躲进 26 以内（漏判）。
    换材质类别（色卡/高光/贴图资产）时必须复测这组参数，不能当通用常数搬走。

    为什么不能只靠 SSIM：SSIM 是区域结构相似度，整体轮廓一致时对「孤立的一两个像素变了」
    几乎不敏感——那正是内容真的变了的信号。这里把「紧贴强边缘」的差异判为 AA（渲染器的
    亚像素采样），其余任何差异都算**硬差异**，必须为 0 才放行。
    """
    if a.ndim == 3:                                  # RGB：按通道取最大差异，灰度算梯度
        d = np.abs(a - b).max(axis=2)
        ga, gb = a.mean(axis=2), b.mean(axis=2)
    else:
        d = np.abs(a - b)
        ga, gb = a, b
    hard = d > tol
    # 强边缘（任一图）：用于把差异归入「AA 噪声」
    g = np.maximum(np.abs(np.gradient(ga)[0]) + np.abs(np.gradient(ga)[1]),
                   np.abs(np.gradient(gb)[0]) + np.abs(np.gradient(gb)[1]))
    edge = g > edge_gain
    if aa_r > 0:                                    # 强边缘的 ±1px 邻域都算 AA 带（边缘脚下梯度会偏低）
        from scipy.ndimage import maximum_filter
        edge = maximum_filter(edge.astype(np.uint8), size=2 * aa_r + 1).astype(bool)
    # AA 只在**小幅度**时成立：结构位移（整块错位 2px）同样发生在边缘，但差值很大，
    # 不能拿「贴边」当免死金牌（2026-12-08 实测：2px 平移曾被全判成 AA → 假绿）。
    aa = hard & edge & (d <= aa_max)
    kept = hard & ~aa
    ys, xs = np.where(kept)
    return {"hard_px": int(kept.sum()),
            "hard_max": round(float(d[kept].max()) if kept.any() else 0.0, 4),
            "aa_px": int((hard & aa).sum()),
            "first_hard_xy": [int(xs[0]), int(ys[0])] if len(xs) else None,
            "gate": "pass" if not kept.any() else "fail"}


def _mad(a, b):
    return float(np.abs(a - b).mean())


def best_shift(a: np.ndarray, b: np.ndarray, r: int = 3, gain: float = 3.0) -> dict:
    """整体位移检测：小范围平移搜索，**最佳平移非零即 FAIL**。

    为什么需要这把尺：逐像素 + AA 分类的判据对「整图错位」不是确定性的——2px 平移里
    大部分差异点贴着边缘、幅度又在 AA 上限内，会被 AA 吃掉，只剩几十个点靠 hard>0
    兜住。1px 平移更极端：可能一个 hard 都不剩。平移搜索不看像素分类，只问「换个
    位置是不是更像」，对 1px/2px 位移是确定性的。

    判据：最优位移 (dx,dy) 非零，且误差降到不含位移时的 1/gain 以下才算真位移
    （只在边缘附近抬一下不算），避免对称图形把噪声当位移。
    """
    if a.shape != b.shape:
        return {"shift": None, "gate": "n/a"}
    H, W = a.shape[:2]
    if max(H, W) > 512:                               # 降采样只为找位移，不做像素判据
        k = int(np.ceil(max(H, W) / 512))
        a = a[::k, ::k]
        b = b[::k, ::k]
        H, W = a.shape[:2]
    e0 = _mad(a, b)
    best = (0, 0, e0)
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            if not (dx or dy):
                continue
            ya0, ya1 = max(0, dy), min(H, H + dy)
            yb0, yb1 = max(0, -dy), min(H, H - dy)
            xa0, xa1 = max(0, dx), min(W, W + dx)
            xb0, xb1 = max(0, -dx), min(W, W - dx)
            if ya1 <= ya0 or xa1 <= xa0:
                continue
            e = _mad(a[ya0:ya1, xa0:xa1], b[yb0:yb1, xb0:xb1])
            if e < best[2]:
                best = (dx, dy, e)
    shifted = bool(best[0] or best[1])
    real = shifted and e0 > 0 and best[2] * gain < e0
    # 分类：残差≈0 是真位移（换渲染器/镜头后最可能第一声报警）；残差仍明显更像亚像素/
    # 版本差异，值得人工看一眼。两者都 FAIL（宁严勿松），但输出要能分开读。
    if not real:
        kind = "none"
    elif best[2] <= max(1.0 / 255.0, 0.02 * e0):
        kind = "translated"
    else:
        kind = "residual"
    return {"shift": [int(best[0]), int(best[1])],
            "shift_err": round(best[2], 5), "shift_err0": round(e0, 5),
            "shift_kind": kind,
            "gate": "fail" if real else "pass"}


def compare(ref: Path, cand: Path) -> dict:
    a, b = load(ref), load(cand)
    if a.shape != b.shape:
        return {"ref": ref.name, "cand": cand.name, "size_mismatch": [list(a.shape), list(b.shape)]}
    ma, mb = mask(a), mask(b)
    ca = float(ma.mean())
    cb = float(mb.mean())
    ba, bb = bbox(ma), bbox(mb)
    inter = float((ma & mb).sum())
    union = float((ma | mb).sum()) or 1.0
    ha = max(1, ba[3] - ba[1] + 1)
    hb = max(1, bb[3] - bb[1] + 1)
    return {
        "ref": ref.name, "cand": cand.name,
        "size": list(a.shape[:2]),
        "cover": [round(ca, 4), round(cb, 4)],
        "bbox": [list(ba), list(bb)],
        "bbox_shift_px": [int(bb[0] - ba[0]), int(bb[1] - ba[1])],
        "scale_ratio": round(hb / ha, 4),
        "iou": round(inter / union, 4),
        "ssim": round(ssim(a, b), 5),
        "mae": round(float(np.abs(a - b).mean()), 5),
        **strict_diff(a, b),
        **best_shift(a, b),
    }


def find_view(d: Path, view: str) -> Path | None:
    hits = sorted(p for p in d.glob("*.png") if p.stem.endswith(f"_{view}"))
    return hits[0] if hits else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", required=True)
    ap.add_argument("--cand", required=True)
    ap.add_argument("--views", default="front,right,back,left")
    ap.add_argument("--json", default="")
    a = ap.parse_args()
    rows = []
    for v in [x for x in a.views.split(",") if x]:
        r, c = find_view(Path(a.ref), v), find_view(Path(a.cand), v)
        if not r or not c:
            print(f"{v:<6} 缺图（ref={bool(r)} cand={bool(c)}）")
            continue
        rows.append(compare(r, c))
    print(f"{'view':<7}{'cover':>16}{'iou':>8}{'ssim':>9}{'mae':>8}{'scale':>8}{'shift':>12}")
    for row in rows:
        v = row["ref"].split("_")[-1].replace(".png", "")
        if "size_mismatch" in row:
            print(f"{v:<7} SIZE {row['size_mismatch']}")
            continue
        print(f"{v:<7}{str(row['cover']):>16}{row['iou']:>8.3f}{row['ssim']:>9.4f}"
              f"{row['mae']:>8.4f}{row['scale_ratio']:>8.3f}{str(row['bbox_shift_px']):>12}")
    if a.json:
        Path(a.json).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
