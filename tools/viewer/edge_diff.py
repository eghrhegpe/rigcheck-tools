"""同帧左右边缘差：替代 128 段「行宽包络」。

- 不做 bbox 高度重采样；基线/当前必须同分辨率同画布，高度不一致直接判失配。
- 每行存 x_left(y)、x_right(y)，比较两条边缘；横向平移、单侧凸出、左右不对称都能测到。
- 连续超差按**图像像素行**计：run_min = max(3, H // 256)。
- 只记录质心平移，不做自动对齐；同机位下整体平移本身就是需要报警的变化。

用法：
  python3 tools/viewer/edge_diff.py --baseline DIR --current DIR [--view front] [--floor 2]
  python3 tools/viewer/edge_diff.py --selfcheck
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/viewer)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -P 不把脚本目录放进 sys.path

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from view.view_io import resolve_views as _resolve_views  # noqa: E402  底层：认视角
from tools.gate.image_metrics import load_mask as _load_mask  # noqa: E402  底层：读掩膜
import os, sys
from core.geom import longest_run as core_longest_run

FLOOR_PX = 2  # 兼容旧调用；新代码用 floor_for(H) 自适应


def floor_for(height: int) -> int:
    """地板随分辨率缩放：1024→2、2048→4、4K→8。"""
    return max(2, int(round(height / 512.0)))


def band_fg(mask: np.ndarray, band_rows: int = 16) -> list[int]:
    """固定高度分带前景像素数；用于抓外沿不变的内洞/间隙。"""
    m = np.asarray(mask, bool)
    h = m.shape[0]
    return [int(m[y:y + band_rows].sum()) for y in range(0, h, band_rows)]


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


def _centroid_from_rows(left_b, right_b, left_c, right_c) -> tuple[float, float]:
    """只由左右边缘估算质心：每行中心 = (l+r)/2，行存在按宽度加权。"""
    def one(l, r):
        ok = ~np.isnan(l)
        w = np.where(ok, r - l + 1, 0.0)
        if not ok.any() or w.sum() == 0:
            return 0.0, 0.0
        ys = np.arange(len(l))[ok]
        cx = float(np.nansum((l + r) / 2 * w) / w.sum())
        cy = float((ys * w[ok]).sum() / w.sum())
        return cx, cy
    bx, by = one(left_b, right_b)
    cx, cy = one(left_c, right_c)
    return cx - bx, cy - by


def longest_run(dev: np.ndarray, floor: int) -> int:
    return core_longest_run(dev, floor)   # 唯一实现：core.geom.longest_run


def compare_arrays(left_b: np.ndarray, right_b: np.ndarray, mask_c: np.ndarray,
                   floor: int | None = None, band_fg_base: list | None = None) -> dict:
    """用已存基线左右边缘数组 vs 当前 mask；高度必须一致。"""
    if len(left_b) != mask_c.shape[0]:
        raise SystemExit(f"基线行数 {len(left_b)} != 当前 {mask_c.shape[0]}，请重建基线")
    left_c, right_c = row_edges(mask_c)
    h = int(mask_c.shape[0])
    f = floor_for(h) if floor is None else int(floor)
    return _compare_core(left_b, right_b, left_c, right_c, h, f,
                         fg_ref=float(np.asarray(mask_c, bool).sum()),
                         mask_c=mask_c, band_fg_base=band_fg_base)


def compare_masks(mask_b: np.ndarray, mask_c: np.ndarray, floor: int | None = None) -> dict:
    if mask_b.shape != mask_c.shape:
        raise SystemExit(f"画布不一致 {mask_b.shape} vs {mask_c.shape}，请重建基线")
    left_b, right_b = row_edges(mask_b)
    left_c, right_c = row_edges(mask_c)
    h = int(mask_b.shape[0])
    f = floor_for(h) if floor is None else int(floor)
    return _compare_core(left_b, right_b, left_c, right_c, h, f,
                         fg_ref=float(np.asarray(mask_b, bool).sum()),
                         mask_b=mask_b, mask_c=mask_c)


def _compare_core(left_b, right_b, left_c, right_c, h: int, floor: int, fg_ref: float,
                  mask_b=None, mask_c=None, band_fg_base=None) -> dict:
    if len(left_b) != len(left_c):
        raise SystemExit(f"基线行数 {len(left_b)} != 当前 {len(left_c)}，请重建基线")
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
    dx, dy = _centroid_from_rows(left_b, right_b, left_c, right_c)
    shift_over = max(abs(dx), abs(dy)) > floor
    fg = float(np.nansum(w_b)) or (fg_ref or 1.0)
    band_vals = None
    if band_fg_base is not None and mask_c is not None:
        bfg = np.array([float(x) for x in band_fg_base], dtype=float)
        cfg = np.array([float(x) for x in band_fg(mask_c)], dtype=float)
        if len(bfg) == len(cfg) and len(bfg):
            rel = np.abs(cfg - bfg) / np.maximum(bfg, 50.0)
            band_vals = {
                "band_fg_delta_max_frac": round(float(rel.max()), 4),
                "band_fg_delta_bands": [int(i) for i in np.where(rel > 0.03)[0]],
                "band_rows": 16,
            }
    elif mask_b is not None and mask_c is not None:
        bfg = np.array(band_fg(mask_b), dtype=float)
        cfg = np.array(band_fg(mask_c), dtype=float)
        if len(bfg) == len(cfg) and len(bfg):
            rel = np.abs(cfg - bfg) / np.maximum(bfg, 50.0)
            band_vals = {
                "band_fg_delta_max_frac": round(float(rel.max()), 4),
                "band_fg_delta_bands": [int(i) for i in np.where(rel > 0.03)[0]],
                "band_rows": 16,
            }
    return {
        "height": int(h),
        "floor_px": int(floor),
        "run_min": int(run_min),
        "max_edge_dev_px": int(dev.max()),
        "max_dev_row": int(np.argmax(dev)),
        "max_dev_side": ("left" if np.abs(left_c - left_b)[np.argmax(dev)] >=
                         np.abs(right_c - right_b)[np.argmax(dev)] else "right"),
        "p95_edge_dev_px": round(float(np.percentile(dev, 95)), 2),
        "frac_rows_over_floor": round(float((dev > floor).mean()), 4),
        "max_run_over_floor": int(run),
        "shrink_area_px": round(shrink, 1),
        "expand_area_px": round(expand, 1),
        "shrink_area_frac": round(shrink / fg, 4),
        "expand_area_frac": round(expand / fg, 4),
        "centroid_shift_px": [round(dx, 2), round(dy, 2)],
        "shift_over_floor": bool(shift_over),
        **(band_vals or {}),
        "verdict": "FAIL" if (run >= run_min or shift_over) else "PASS",
    }




def aggregate_views(detail: dict, shrink_warn: float = 0.01) -> dict:
    """三视图聚合：back 主视角一票否决；front/right 双边互证；大面积/位移单票抬级。

    - back FAIL → FAIL
    - 非 back 单视图 FAIL：若 shrink>1% 或 shift>floor → WARN；否则记 flagged，等另一边
    - front 与 right 同时 FAIL → WARN
    - 其余 PASS（flagged 仍记录，便于人工看）
    """
    if not detail:
        return {"verdict": None, "flagged_views": [], "reason": "no_baseline_views"}
    back = detail.get("back")
    if back and back["verdict"] == "FAIL":
        return {"verdict": "FAIL", "flagged_views": ["back"], "reason": "back_veto"}
    flagged, strong = [], []
    for v in ("front", "right"):
        m = detail.get(v)
        if not m or m["verdict"] != "FAIL":
            continue
        flagged.append(v)
        if m["shrink_area_frac"] > shrink_warn or m.get("shift_over_floor"):
            strong.append(v)
    if strong:
        return {"verdict": "WARN", "flagged_views": flagged, "reason": "single_view_area_or_shift:" + ",".join(strong)}
    if len(flagged) >= 2:
        return {"verdict": "WARN", "flagged_views": flagged, "reason": "front_right_both_fail"}
    if flagged and not back:
        return {"verdict": "WARN", "flagged_views": flagged, "reason": "partial_views_no_back"}
    return {"verdict": "PASS", "flagged_views": flagged, "reason": "ok"}


def compare_dirs(baseline: Path, current: Path, view: str = "front", floor: int = FLOOR_PX) -> dict:
    b, _, _ = _resolve_views(baseline)
    c, _, _ = _resolve_views(current)
    if view not in b or view not in c:
        raise SystemExit(f"view {view} 不在 {baseline} / {current} 中")
    m = compare_masks(_load_mask(b[view]), _load_mask(c[view]), floor)
    m.update({"view": view, "baseline": str(baseline), "current": str(current)})
    return m


def selfcheck() -> int:
    import paths
    base = paths.fixture_root("pose_std_base")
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
