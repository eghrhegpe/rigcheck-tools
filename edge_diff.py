"""同帧左右边缘差：替代 128 段「行宽包络」。

- 不做 bbox 高度重采样；基线/当前必须同分辨率同画布，高度不一致直接判失配。
- 每行存 x_left(y)、x_right(y)，比较两条边缘；横向平移、单侧凸出、左右不对称都能测到。
- 连续超差按**图像像素行**计：run_min = max(3, H // 256)。
- 只记录质心平移，不做自动对齐；同机位下整体平移本身就是需要报警的变化。

用法：
  python3 edge_diff.py --baseline DIR --current DIR [--view front] [--floor 2]
  python3 edge_diff.py --selfcheck
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import view_selfcheck as V  # noqa: E402

FLOOR_PX = 2


def row_edges(mask: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """返回每行最左、最右前景 x；空行填 nan。"""
    m = np.asarray(mask, bool)
    h = m.shape[0]
    left = np.full(h, np.nan)
    right = np.full(h, np.nan)
    for y in range(h):
        xs = np.where(m[y])[0]
        if len(xs):
            left[y] = xs.min()
            right[y] = xs.max()
    return left, right


def centroid_shift(mask_a: np.ndarray, mask_b: np.ndarray) -> tuple[float, float]:
    a = np.argwhere(mask_a)
    b = np.argwhere(mask_b)
    if len(a) == 0 or len(b) == 0:
        return 0.0, 0.0
    return float(b[:, 1].mean() - a[:, 1].mean()), float(b[:, 0].mean() - a[:, 0].mean())


def longest_run(dev: np.ndarray, floor: int) -> int:
    best = cur = 0
    for over in dev > floor:
        cur = cur + 1 if over else 0
        best = max(best, cur)
    return best


def compare_masks(mask_b: np.ndarray, mask_c: np.ndarray, floor: int = FLOOR_PX) -> dict:
    if mask_b.shape != mask_c.shape:
        raise SystemExit(f"画布不一致 {mask_b.shape} vs {mask_c.shape}，请重建基线")
    left_b, right_b = row_edges(mask_b)
    left_c, right_c = row_edges(mask_c)
    h = mask_b.shape[0]
    run_min = max(3, h // 256)

    both = ~np.isnan(left_b) & ~np.isnan(left_c)
    only_one = np.isnan(left_b) != np.isnan(left_c)
    dev = np.full(h, np.nan)
    dev[both] = np.maximum(np.abs(left_b[both] - left_c[both]),
                           np.abs(right_b[both] - right_c[both]))
    dev[only_one] = 999.0
    dev = np.where(np.isnan(dev), 0.0, dev)

    w_b = np.where(np.isnan(left_b), 0, right_b - left_b + 1)
    w_c = np.where(np.isnan(left_c), 0, right_c - left_c + 1)
    shrink = float(np.maximum(0.0, w_b - w_c).sum())
    expand = float(np.maximum(0.0, w_c - w_b).sum())

    run = longest_run(dev, floor)
    dx, dy = centroid_shift(mask_b, mask_c)
    shift_over = max(abs(dx), abs(dy)) > floor
    fg = float(np.asarray(mask_b, bool).sum()) or 1.0
    return {
        "height": int(h),
        "floor_px": int(floor),
        "run_min": int(run_min),
        "max_edge_dev_px": int(dev.max()),
        "p95_edge_dev_px": round(float(np.percentile(dev, 95)), 2),
        "frac_rows_over_floor": round(float((dev > floor).mean()), 4),
        "max_run_over_floor": int(run),
        "shrink_area_px": round(shrink, 1),
        "expand_area_px": round(expand, 1),
        "shrink_area_frac": round(shrink / fg, 4),
        "expand_area_frac": round(expand / fg, 4),
        "centroid_shift_px": [round(dx, 2), round(dy, 2)],
        "shift_over_floor": bool(shift_over),
        "verdict": "FAIL" if (run >= run_min or shift_over) else "PASS",
    }


def compare_dirs(baseline: Path, current: Path, view: str = "front", floor: int = FLOOR_PX) -> dict:
    b, _, _ = V.resolve_views(baseline)
    c, _, _ = V.resolve_views(current)
    if view not in b or view not in c:
        raise SystemExit(f"view {view} 不在 {baseline} / {current} 中")
    m = compare_masks(V.load_mask(b[view]), V.load_mask(c[view]), floor)
    m.update({"view": view, "baseline": str(baseline), "current": str(current)})
    return m


def selfcheck() -> int:
    base = Path("reports/visual_proof/pose_std_base")
    m = compare_dirs(base, base, "front")
    assert m["max_edge_dev_px"] == 0 and m["verdict"] == "PASS", m
    print("selfcheck ok", json.dumps(m, ensure_ascii=False))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline")
    ap.add_argument("--current")
    ap.add_argument("--view", default="front")
    ap.add_argument("--floor", type=int, default=FLOOR_PX)
    ap.add_argument("--selfcheck", action="store_true")
    ap.add_argument("--json-out")
    a = ap.parse_args()
    if a.selfcheck:
        return selfcheck()
    if not (a.baseline and a.current):
        ap.error("需要 --baseline --current")
    m = compare_dirs(Path(a.baseline), Path(a.current), a.view, a.floor)
    text = json.dumps(m, ensure_ascii=False, indent=2)
    if a.json_out:
        Path(a.json_out).write_text(text)
    print(text)
    return 0 if m["verdict"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
