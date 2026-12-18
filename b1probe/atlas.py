"""b1probe.atlas — 只放大虹膜纹理、不改几何的 atlas 工具（纯 PIL/numpy）。

这是对 2026-12-08 手工探针的固化：固定 `b1_v3_features.obj`，只改 `b1_v3_atlas.png`
的眼 cell 内容。流程：
1. 找蓝紫虹膜连通块（默认下半图、>=3000 px）；
2. 用连通块 + 补洞 + 2 px 膨胀做 mask；
3. 用 cell 内非虹膜像素的中位数填掉旧虹膜（近似眼白）；
4. 把虹膜 crop 按 scale 同中心放大，按 mask 贴回；
5. 输出 PNG + JSON（含每块源/目标 bbox；目标 bbox 触到 crop 边缘时标 edge_touch）。

注意：这是 **纹理层探针**，不是生产烘焙。旧 cell 边界会把放大后的虹膜下缘切平；
`edge_touch` 只提示“可能被 cell 边界裁”，不是几何穿模判据。
"""
from __future__ import annotations
import sys as _rigcheck_sys
from pathlib import Path as _rigcheck_Path
_RIGCHECK_ROOT = _rigcheck_Path(__file__).resolve().parents[1]
if str(_RIGCHECK_ROOT) not in _rigcheck_sys.path:
    _rigcheck_sys.path.insert(0, str(_RIGCHECK_ROOT))
_B1_DIR = _rigcheck_Path(__file__).resolve().parent
if str(_B1_DIR) not in _rigcheck_sys.path:
    _rigcheck_sys.path.insert(0, str(_B1_DIR))
from proc_io import write_json  # noqa: E402

import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage as ndi
try:
    from .mask import iris_mask as _iris_mask, V_MAX_ATLAS
except ImportError:  # 直接 `python3 b1probe/atlas.py` 时走同级模块
    from mask import iris_mask as _iris_mask, V_MAX_ATLAS

IRIS_MIN_PX = 3000
MASK = "B > R+0.03 and B > G+0.03 and max(R,G,B) < 0.70"


def iris_mask(rgb: np.ndarray) -> np.ndarray:
    return _iris_mask(rgb, V_MAX_ATLAS)   # 唯一实现：b1probe/mask.py（阈值漂移见文件头）


def find_iris_cells(path: str | Path, min_px: int = IRIS_MIN_PX) -> list[dict]:
    im = Image.open(path).convert("RGB")
    a = np.asarray(im, dtype=np.float32) / 255.0
    m = iris_mask(a)
    lab, n = ndi.label(m)
    cells = []
    for i in range(1, n + 1):
        mm = lab == i
        px = int(mm.sum())
        if px < min_px:
            continue
        ys, xs = np.where(mm)
        if ys.mean() < a.shape[0] * 0.5:
            continue
        cells.append({
            "id": i,
            "px": px,
            "cx": float(xs.mean()),
            "cy": float(ys.mean()),
            "bbox": [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())],
        })
    cells.sort(key=lambda c: c["cx"])
    return cells


def expand_iris(src: str | Path, scale: float, out: str | Path,
                min_px: int = IRIS_MIN_PX, pad: int = 8) -> dict:
    """返回 JSON 可序列化元数据；scale≈1.0 时直接复制，保证逐字节不变。"""
    src_path = Path(src)
    out_path = Path(out)
    if abs(scale - 1.0) < 1e-9:
        out_path.write_bytes(src_path.read_bytes())
        return {"src": str(src_path), "out": str(out_path), "scale": scale,
                "cells": find_iris_cells(src_path, min_px), "shortcut": "1.0 copy"}

    im = Image.open(src_path).convert("RGB")
    a = np.asarray(im, dtype=np.float32) / 255.0
    m = iris_mask(a)
    lab, n = ndi.label(m)
    cells = find_iris_cells(src_path, min_px)
    meta_cells = []

    for cell in cells:
        i = cell["id"]
        ys, xs = np.where(lab == i)
        mm = ndi.binary_fill_holes(lab == i)
        mm = ndi.binary_dilation(mm, iterations=2)
        y0 = max(0, int(ys.min()) - pad)
        y1 = min(im.height, int(ys.max()) + 1 + pad)
        x0 = max(0, int(xs.min()) - pad)
        x1 = min(im.width, int(xs.max()) + 1 + pad)
        cm = mm[y0:y1, x0:x1]

        # 用 cell 内、虹膜 mask 之外的中位色填旧虹膜（眼白近似）
        cell_rgb = np.asarray(im.crop((x0, y0, x1, y1)), dtype=np.float32) / 255.0
        bgm = ~ndi.binary_dilation(cm, iterations=6)
        bg = np.median(cell_rgb[bgm], axis=0) if bgm.any() else np.array([0.95, 0.88, 0.82])
        base = np.asarray(im).copy()
        base[y0:y1, x0:x1][cm] = (bg * 255).astype(np.uint8)
        im = Image.fromarray(base)

        crop = Image.open(src_path).convert("RGB").crop((x0, y0, x1, y1))
        cmask = Image.fromarray((cm * 255).astype(np.uint8))
        nw = max(1, int(round(crop.width * scale)))
        nh = max(1, int(round(crop.height * scale)))
        sc = crop.resize((nw, nh), Image.LANCZOS)
        sm = cmask.resize((nw, nh), Image.LANCZOS)
        cx = (x0 + x1) // 2
        cy = (y0 + y1) // 2
        px = cx - nw // 2
        py = cy - nh // 2

        # 逐块记录目标 bbox；越出图像或贴到 crop 边缘只提示，不判失败
        target_bbox = [px, py, px + nw - 1, py + nh - 1]
        edge_touch = (px <= 0 or py <= 0 or px + nw >= im.width or py + nh >= im.height
                      or px <= x0 or py <= y0 or px + nw >= x1 or py + nh >= y1)
        im.paste(sc, (px, py), sm)
        meta_cells.append({
            "src_bbox": [x0, y0, x1 - 1, y1 - 1],
            "iris_bbox": cell["bbox"],
            "target_bbox": target_bbox,
            "scale_bbox": [round(nw / max(1, x1 - x0), 3), round(nh / max(1, y1 - y0), 3)],
            "edge_touch": bool(edge_touch),
        })

    im.save(out_path)
    meta = {"src": str(src_path), "out": str(out_path), "scale": scale,
            "mask": MASK, "cells": meta_cells}
    meta_path = out_path.with_suffix(out_path.suffix + ".json")
    write_json(meta_path, meta, indent=2)
    return meta


def main(argv=None):
    ap = argparse.ArgumentParser(description="expand iris inside B1 atlas cells without geometry")
    ap.add_argument("src")
    ap.add_argument("--scale", type=float, required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--min-px", type=int, default=IRIS_MIN_PX)
    ns = ap.parse_args(argv)
    print(json.dumps(expand_iris(ns.src, ns.scale, ns.out, ns.min_px),
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
