"""b1probe.metrics — B1 眼宽的动态读数（纯 PIL/numpy，不 import bpy）。

为什么存在：`measure_eye_width.py` 的固定眼框是 `y 520–690`，但 B1 v3 虹膜实际在
`y 466–511`；同一张图会被量到下方 18/19 px 的小连通块，而不是 37/31 px 的虹膜。
这里不再写死眼框，直接取蓝紫掩膜里最大的两个连通块，按 x 排序作为 L/R。

口径：
- 掩膜：sRGB 归一化后 B > R+0.03 且 B > G+0.03 且 max(R,G,B) < 0.60（与旧尺一致）。
- 连通域：4 邻接；取面积最大的两个块；按质心 x 排序。
- 宽度：该块逐行像素数的最大值（最宽一行），单位 px。
- 眼距：两块质心 x 差；眼线高差：质心 y 差。
- 归一化：width * 295 / 眼距，便于不同机位同尺比较。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage as ndi

TARGET_EYE_DIST = 295.0
MASK = "B > R+0.03 and B > G+0.03 and max(R,G,B) < 0.60"
MIN_COMPONENT_PX = 500


def load_rgb(path: str | Path) -> np.ndarray:
    """读 RGB 并归一到 0~1 float。透明底先合成白底，避免 alpha 变黑污染掩膜。"""
    im = Image.open(path)
    if im.mode == "RGBA":
        bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
        bg.alpha_composite(im)
        im = bg
    return np.asarray(im.convert("RGB"), dtype=np.float32) / 255.0


def iris_mask(rgb: np.ndarray) -> np.ndarray:
    a = np.asarray(rgb, dtype=np.float32)
    if a.max() > 1.0:
        a = a / 255.0
    return ((a[:, :, 2] > a[:, :, 0] + 0.03)
            & (a[:, :, 2] > a[:, :, 1] + 0.03)
            & (a.max(axis=2) < 0.60))


def find_iris(rgb: np.ndarray, min_px: int = MIN_COMPONENT_PX) -> list[dict]:
    """返回按 x 排序的两个虹膜连通块；不足两个返回现有块。"""
    mask = iris_mask(rgb)
    lab, n = ndi.label(mask)
    if n == 0:
        return []
    sizes = ndi.sum(mask, lab, range(1, n + 1))
    comps = []
    for i in np.argsort(sizes)[::-1]:
        if float(sizes[i]) < min_px:
            continue
        mm = lab == (int(i) + 1)
        ys, xs = np.where(mm)
        comps.append({
            "cx": float(xs.mean()),
            "cy": float(ys.mean()),
            "px": int(mm.sum()),
            "width": int(max(int(mm[y].sum()) for y in range(mm.shape[0]) if mm[y].sum())),
            "bbox": [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())],
        })
        if len(comps) == 2:
            break
    comps.sort(key=lambda c: c["cx"])
    return comps


def measure(rgb: np.ndarray, min_px: int = MIN_COMPONENT_PX) -> dict:
    comps = find_iris(rgb, min_px=min_px)
    if len(comps) < 2:
        return {"ok": False, "error": f"只找到 {len(comps)} 个虹膜连通块", "components": comps}
    l, r = comps
    dist = abs(r["cx"] - l["cx"])
    out = {
        "ok": True,
        "mask": MASK,
        "L": {k: l[k] for k in ("width", "px", "bbox")},
        "R": {k: r[k] for k in ("width", "px", "bbox")},
        "eye_dist_px": round(dist, 1),
        "eye_line_dy_px": round(abs(r["cy"] - l["cy"]), 1),
    }
    if dist > 0:
        out["normalized_295"] = [
            round(l["width"] * TARGET_EYE_DIST / dist, 1),
            round(r["width"] * TARGET_EYE_DIST / dist, 1),
        ]
    return out


def measure_path(path: str | Path, min_px: int = MIN_COMPONENT_PX) -> dict:
    d = measure(load_rgb(path), min_px=min_px)
    d["image"] = str(path)
    return d


def main(argv=None):
    ap = argparse.ArgumentParser(description="B1 eye iris dynamic ruler")
    ap.add_argument("images", nargs="+")
    ap.add_argument("--min-px", type=int, default=MIN_COMPONENT_PX)
    ap.add_argument("--json", default="")
    ns = ap.parse_args(argv)
    rows = [measure_path(p, ns.min_px) for p in ns.images]
    text = json.dumps(rows, ensure_ascii=False, indent=2)
    if ns.json:
        Path(ns.json).write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
