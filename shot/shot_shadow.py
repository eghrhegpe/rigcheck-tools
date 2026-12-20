# -*- coding: utf-8 -*-
"""shot_shadow.py — 非方形画幅影子对照（T2 前置 fixture 的执行器，纯 python 驱动）

    python3 _rigcheck/shot_shadow.py --assets 丛雨,芳乃 --aspects 4:5,3:4,16:9 [--lying] [--json]

只回答一件事：**同一资产、同一机位口径，换画幅后引擎会不会裁、legacy 会不会裁**。
- 引擎：真渲（blender 二进制），量四边 margin（px）；
- legacy：不重渲（shot_turnaround 只吃方形），用它的公式 `ortho_scale = max(dx,dz)×1.15`
  与可见宽 = span×aspect 反推裁切百分比，记作「预测」而不是读数。
判词两档（docs/2026-12-08-shot_code_convergence_plan §9）：
  PASS  = 引擎四边 margin ≥1px；
  DIFF  = 引擎不裁但 legacy 预测裁 ≥5%（结构差异，记录，不阻断）；
  FAIL  = 引擎自己裁（fixture 抓到了引擎的 bug）。
"""
from __future__ import annotations
import os, tempfile
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import read_json, write_json, run_capture  # noqa: E402
from core.blender_path import blender_argv  # noqa: E402
import riglib

import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import yaml
from PIL import Image
from rigcheck_util import ensure_utf8_stdio
from core import limits as LIM
from paths_hash import REPO_ROOT, TOOL_REPO_ROOT, dist_path, reports_root, repo_rel  # noqa: E402  仓库根/工具仓根/成品区/报告根唯一事实源

HERE = Path(__file__).resolve().parent
ROOT = REPO_ROOT
ENGINE = HERE / "shot_engine.py"
OUT = Path(os.path.join(tempfile.gettempdir(), "shot_shadow"))
MULT = 1.15


blender = riglib.blender_bin


def find_source(asset: str) -> Path:
    hits = [p for p in dist_path("").rglob("*.glb")
            if asset in str(p) and ".work" not in str(p)]
    if not hits:
        raise SystemExit(f"找不到 {asset} 的 glb")
    return max(hits, key=lambda p: p.stat().st_size)


def res_for(aspect: str, base: int) -> tuple[int, int]:
    w, h = (int(x) for x in aspect.split(":"))
    if w >= h:
        return base, max(1, round(base * h / w))
    return max(1, round(base * w / h)), base


def margins(path: Path) -> tuple[int, float]:
    a = np.asarray(Image.open(path).convert("RGB"), dtype=np.float32) / 255.0
    corners = np.concatenate([a[:4, :4].reshape(-1, 3), a[:4, -4:].reshape(-1, 3),
                              a[-4:, :4].reshape(-1, 3), a[-4:, -4:].reshape(-1, 3)])
    bg = np.median(corners, axis=0)
    m = np.abs(a - bg).max(axis=2) > 0.06
    ys, xs = np.where(m)
    if len(ys) == 0:
        return 0, 0.0
    h, w = m.shape
    edge = min(int(xs.min()), int(ys.min()), int(w - 1 - xs.max()), int(h - 1 - ys.max()))
    return edge, float(m.mean())


def render(asset: str, src: Path, aspect: str, lying: bool, base: int) -> dict:
    w, h = res_for(aspect, base)
    name = f"shadow_{src.stem}_{aspect.replace(':', 'x')}{'_lying' if lying else ''}"
    spec = {
        "name": name, "asset": asset, "source": repo_rel(src),
        "views": ["front"], "shading": "gray", "framing": "body", "mult": MULT,
        "res": [w, h], "output": str(OUT / name), "gates": ["crop"], "lying": lying,
    }
    if lying:
        spec["gates"] = []          # 横躺位故意不出整身构图，只量 margin，不跑裁边守门
    reg = yaml.safe_load((TOOL_REPO_ROOT / "shots" / "front_axis_registry.yaml").read_text(encoding="utf-8"))
    ax = (reg.get("assets") or {}).get(asset) or (reg.get("series") or {}).get(asset.split("-")[0])
    if not ax:
        raise SystemExit(f"FRONT_AXIS_UNREGISTERED {asset}")
    spec["front_axis"] = ax
    tmp = OUT / f"{name}.json"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    write_json(tmp, spec)
    p = run_capture(blender_argv(blender(), str(ENGINE), str(tmp), factory_startup=True, exit_code="2"))
    if p.returncode != 0:
        return {"asset": asset, "aspect": aspect, "lying": lying, "error": (p.stdout or p.stderr)[-300:]}
    meta = read_json(OUT / name / f"{name}_meta.json")
    png = OUT / name / f"{name}_front.png"
    edge, cover = margins(png)
    dx, dz = meta["subject_span_m"][0], meta["subject_span_m"][2]
    a = w / h
    span_legacy = MULT * max(dx, dz)
    # legacy 没设 sensor_fit（默认 AUTO）：横幅时 ortho_scale 映射到横向，
    # 竖向可见高 = span/aspect；竖幅时映射到竖向。
    if a >= 1.0:
        visible_w, visible_h = span_legacy, span_legacy / a
    else:
        visible_w, visible_h = span_legacy * a, span_legacy
    crop = max(0.0, (dx - visible_w) / max(dx, 1e-6), (dz - visible_h) / max(dz, 1e-6))
    span_engine = meta["cameras"]["front"]["ortho_scale"]
    return {
        "asset": asset, "source": src.name, "aspect": aspect, "res": [w, h],
        "lying": lying, "span_m": [dx, dz], "aspect_v": round(a, 3),
        "span_engine": round(float(span_engine), 3), "span_legacy": round(span_legacy, 3),
        "span_delta_pct": round((span_engine - span_legacy) / span_legacy * 100, 1),
        "legacy_crop_pct": round(crop * 100, 1),
        "min_margin_px": edge, "cover": round(cover, 4),
        "sensor_fit": meta["cameras"]["front"].get("sensor_fit", ""),
    }


def verdict(r: dict) -> str:
    if "error" in r:
        return "ERROR"
    if LIM.over("shot_shadow", "margin_px", r["min_margin_px"]) or r.get("sensor_fit") != "VERTICAL":
        return "FAIL"
    if LIM.over("shot_shadow", "legacy_crop_pct", r["legacy_crop_pct"]):
        return "DIFF"
    return "PASS"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--assets", required=True)
    ap.add_argument("--aspects", default="4:5,3:4,16:9")
    ap.add_argument("--base", type=int, default=512)
    ap.add_argument("--lying", action="store_true")
    ap.add_argument("--json", default=str(reports_root() / "shadow.json"))
    a = ap.parse_args()
    rows = []
    for asset in [x for x in a.assets.split(",") if x]:
        src = find_source(asset)
        for aspect in [x for x in a.aspects.split(",") if x]:
            r = render(asset, src, aspect, a.lying, a.base)
            r["verdict"] = verdict(r)
            rows.append(r)
            print(f"{r['verdict']:<6} {asset:<14} {aspect:<6} lying={int(a.lying)} "
                  f"span {r.get('span_legacy', '?')}→{r.get('span_engine', '?')} "
                  f"Δ{r.get('span_delta_pct', '?')}% legacy裁{r.get('legacy_crop_pct', '?')}% "
                  f"margin={r.get('min_margin_px', '?')}px", flush=True)
    Path(a.json).parent.mkdir(parents=True, exist_ok=True)
    write_json(Path(a.json), rows, indent=1)
    bad = [r for r in rows if r["verdict"] in ("FAIL", "ERROR")]
    diff = [r for r in rows if r["verdict"] == "DIFF"]
    print(f"\n合计 {len(rows)}：PASS {len(rows) - len(bad) - len(diff)} / DIFF {len(diff)} / "
          f"FAIL+ERROR {len(bad)} → {a.json}")
    return 1 if bad else 0


if __name__ == "__main__":
    ensure_utf8_stdio()
    sys.exit(main())
