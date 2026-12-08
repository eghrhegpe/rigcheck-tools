"""四宫格视觉回归（VRT）报告。

同一机位、同一视图的两次渲染并排：
  左上 基线  右上 当前
  左下 差异热力图  右下 指标与判级

判据与 C2 record-only 口径一致：
  地板 FLOOR_PX（默认 2px，抗锯齿/亚像素余量）
  连续超差行数 >= RUN_MIN（默认 3）才判红；单行发丝/边缘尖峰不判红。

用法：
  python3 vrt_report.py --baseline DIR --current DIR --out DIR [--view front]
  python3 vrt_report.py --selfcheck
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import view_selfcheck as V  # noqa: E402

FLOOR_PX = 2
RUN_MIN = 3


def longest_run(dev: np.ndarray, threshold: int) -> int:
    best = cur = 0
    for over in dev > threshold:
        cur = cur + 1 if over else 0
        best = max(best, cur)
    return best


def measure(baseline: Path, current: Path, view: str = "front") -> dict:
    b, _, _ = V.resolve_views(baseline)
    c, _, _ = V.resolve_views(current)
    if view not in b or view not in c:
        raise SystemExit(f"view {view} 不在 {baseline} / {current} 中")
    mb = V.load_mask(b[view])
    mc = V.load_mask(c[view])
    prof_b = V.row_profile(mb).astype(float)
    prof_c = V.row_profile(mc).astype(float)
    dev = np.abs(prof_b - prof_c)
    dev = np.where(np.isnan(dev), 0.0, dev)
    run = longest_run(dev, FLOOR_PX)
    verdict = "FAIL" if run >= RUN_MIN else "PASS"
    return {
        "view": view,
        "baseline": str(baseline),
        "current": str(current),
        "corr": float(np.corrcoef(prof_b, prof_c)[0, 1]) if prof_b.std() and prof_c.std() else 1.0,
        "max_px": int(dev.max()),
        "p95_px": round(float(np.percentile(dev, 95)), 2),
        "frac_over_floor": round(float((dev > FLOOR_PX).mean()), 4),
        "max_run_over_floor": run,
        "floor_px": FLOOR_PX,
        "run_min": RUN_MIN,
        "verdict": verdict,
    }


def make_panel(baseline: Path, current: Path, out: Path, view: str = "front") -> dict:
    b, _, _ = V.resolve_views(baseline)
    c, _, _ = V.resolve_views(current)
    metrics = measure(baseline, current, view)

    im_b = np.asarray(Image.open(b[view]).convert("RGB")).astype(np.int16)
    im_c = np.asarray(Image.open(c[view]).convert("RGB")).astype(np.int16)
    pix = np.abs(im_b - im_c).max(axis=2)

    out.mkdir(parents=True, exist_ok=True)
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(2, 2, figsize=(12, 12))
    ax[0, 0].imshow(im_b.astype(np.uint8)); ax[0, 0].set_title("baseline")
    ax[0, 1].imshow(im_c.astype(np.uint8)); ax[0, 1].set_title("current")
    heat = np.zeros((*pix.shape, 3), dtype=np.uint8)
    heat[..., 0] = np.clip(pix * 4, 0, 255)
    heat[..., 1] = np.clip(pix, 0, 255) // 2
    ax[1, 0].imshow(heat); ax[1, 0].set_title("pixel diff heatmap (red = changed)")
    for a in (ax[0, 0], ax[0, 1], ax[1, 0]):
        a.axis("off")

    ax[1, 1].axis("off")
    color = "#b00020" if metrics["verdict"] == "FAIL" else "#0a7a32"
    lines = [
        f"view        {metrics['view']}",
        f"verdict     {metrics['verdict']}",
        f"corr        {metrics['corr']:.4f}",
        f"max dev     {metrics['max_px']} px",
        f"p95 dev     {metrics['p95_px']} px",
        f"over floor  {metrics['frac_over_floor'] * 100:.1f}%",
        f"run > {FLOOR_PX}px   {metrics['max_run_over_floor']} rows (need >= {RUN_MIN})",
        "",
        "rule: max |width_current - width_baseline| per row;",
        "FAIL only when a contiguous run exceeds the floor.",
    ]
    ax[1, 1].text(0.02, 0.95, "\n".join(lines), va="top", fontsize=13, family="monospace",
                  color=color if metrics["verdict"] == "FAIL" else "black")
    fig.suptitle(f"VRT {view}: {Path(metrics['current']).name} vs {Path(metrics['baseline']).name}")
    fig.tight_layout()
    panel = out / f"{view}_panel.png"
    fig.savefig(panel, dpi=140)
    plt.close(fig)
    (out / "metrics.json").write_text(json.dumps(metrics, indent=2, ensure_ascii=False))
    metrics["panel"] = str(panel)
    return metrics


def selfcheck() -> int:
    base = Path("reports/visual_proof/pose_std_base")
    m = measure(base, base, "front")
    assert m["max_px"] == 0 and m["verdict"] == "PASS", m
    print("selfcheck ok", json.dumps(m, ensure_ascii=False))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline")
    ap.add_argument("--current")
    ap.add_argument("--out")
    ap.add_argument("--view", default="front")
    ap.add_argument("--selfcheck", action="store_true")
    a = ap.parse_args()
    if a.selfcheck:
        return selfcheck()
    if not (a.baseline and a.current and a.out):
        ap.error("需要 --baseline --current --out")
    m = make_panel(Path(a.baseline), Path(a.current), Path(a.out), a.view)
    print(json.dumps(m, ensure_ascii=False))
    return 0 if m["verdict"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
