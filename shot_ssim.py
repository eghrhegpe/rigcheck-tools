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
