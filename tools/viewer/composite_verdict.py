# -*- coding: utf-8 -*-
"""tools/viewer/composite_verdict.py — 把「截图」与「数值/闸门」合成一条判决（图像 + 人读报告）

    python3 _rigcheck/composite_verdict.py \
        --before a.png --after b.png \
        --readings-before rb.json --readings-after ra.json \
        --metric-part cloth_top --limit-p999 3.0 --limit-spike-rate 0.005 \
        --gate OK --out out_dir [--stamp png]

为什么要有（ADR-009 §十五）：
  `shot_diff` / `view_selfcheck` 明确「不进闸门、不产 PASS/FAIL」——这是有意的：画面好看
  不等于权重对，权重对也不等于画面没穿模。于是「截图 + 读数」此前只能靠人并排看，
  一轮下来没有可回放的复合判词（本轮 12-08 的取证图就是这种：图上有数字，但没有判决）。
  本工具只做**编排**：三层各自出「量到的数」，最后按固定规则合成一条判词，缺任何一层
  就只能 `UNTESTED`，不许当通过。

三层判据：
  V1 同帧     两图前景 bbox 四边差 ≤1px（不同帧的像素差无意义）→ 否则 INVALID
  V2 图像连通 前景连通块：≥0.2% 前景、且离主体 bbox ≥20px、且 ≤1% 主体的孤立块数 = 碎屑
              （与 `view_selfcheck` C4 同口径：飘带/袖子在单视图里本就会断开，只数「远端小块」）
  V3 数值     readings 里该件的 p99.9 与「尖刺/边」占比；阈值显式传入
  V4 闸门     外部给的 G6t/G6 判词（OK / FAIL / SKIP）
合成：任一层 FAIL → FAIL；任一层缺失/未测 → UNTESTED；全 OK → PASS。

边界：本工具不重算拉伸比（那是 pose_evidence / mesh_stats 的事），也不判「好看」；
      只保证「图上看到的」和「数出来的」被同一条判词绑在一起。
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/viewer)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

import argparse
import json
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from tools.part import pixlib as P
from shot import shot_diff as SD
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from proc_io import read_json, write_json  # noqa: E402
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

DEBRIS_MIN_FRAC = 0.002      # 孤立块至少占前景 0.2% 才算候选（噪点不算）
DEBRIS_MAX_FRAC = 0.010      # 且不超过主体 1%（更大的交人确认，不自动判死）
DEBRIS_NEAR_PX = 20          # 与主体 bbox 间隔 ≥ 20px 才算「远端」


def _load(path):
    return np.array(Image.open(path).convert("RGBA"))


def image_layers(before_png, after_png, same_frame_px=1, frame="check"):
    A, B = _load(before_png), _load(after_png)
    if A.shape != B.shape:
        return {"V1_same_frame": "FAIL", "reason": "SIZE_MISMATCH"}
    fa, fb = SD.fg_mask(A), SD.fg_mask(B)
    ba, bb = P.bbox(fa), P.bbox(fb)
    dmax = P.bbox_delta(ba, bb)
    same = (dmax is not None) and dmax <= same_frame_px
    if frame == "fixed":
        # 调用方声明：两图由同一正交相机参数渲出（center/ortho 都由 rest 包围盒算，权重改动不动几何）。
        # 这时 bbox 差是**形变本身**，不能当帧漂；所以 V1 记为 declared，并在报告里写明。
        layers = {"V1_same_frame": "OK", "frame": "declared_fixed", "bbox_delta": dmax}
    else:
        layers = {"V1_same_frame": "OK" if same else "FAIL", "bbox_delta": dmax}
    iou = P.iou_fg(fa, fb)
    layers["silhouette_iou"] = None if iou is None else round(float(iou), 4)

    def debris(mask):
        comp = P.components(mask, min_px=1)
        main = comp["components"][0] if comp["components"] else None
        if not main:
            return 0, 0
        main_bbox = main["bbox"]
        biggest = max(c["px"] for c in comp["components"])
        n = 0
        for c in comp["components"][1:]:
            frac = c["px"] / float(max(1, biggest))
            if frac < DEBRIS_MIN_FRAC or frac > DEBRIS_MAX_FRAC:
                continue
            gap = max(abs(c["bbox"][0] - main_bbox[2]), abs(main_bbox[0] - c["bbox"][2]),
                      abs(c["bbox"][1] - main_bbox[3]), abs(main_bbox[1] - c["bbox"][3]))
            if gap >= DEBRIS_NEAR_PX:
                n += 1
        return n, comp["n"]
    d_before, n_before = debris(fa)
    d_after, n_after = debris(fb)
    layers["components_before"] = n_before
    layers["components_after"] = n_after
    layers["debris_before"] = d_before
    layers["debris_after"] = d_after
    layers["V2_connectivity"] = "FAIL" if (n_after > n_before + 2 or d_after > 0) else "OK"
    return layers


def numeric_layers(readings_after, part, limit_p999, limit_spike_rate):
    rows = (readings_after or {}).get("rows", {})
    row = rows.get(part)
    if not row:
        return {"V3_numeric": "UNTESTED", "reason": "no-part"}
    p999 = float(row["p999"])
    edges = max(1, int(row.get("edges", 0)))
    share = float(row.get("spikes_gt10mm", 0)) / edges
    ok = p999 <= limit_p999 and share <= limit_spike_rate
    return {"V3_numeric": "OK" if ok else "FAIL", "p999": p999,
            "spike_share": round(share, 5), "edges": edges,
            "limits": [limit_p999, limit_spike_rate]}


def decide(layers, gate):
    hard = [k for k in ("V1_same_frame", "V2_connectivity", "V3_numeric")
            if layers.get(k) == "FAIL"]
    if gate == "FAIL":
        hard.append("V4_gate")
    missing = [k for k in ("V1_same_frame", "V2_connectivity") if layers.get(k) == "UNTESTED"]
    if layers.get("V3_numeric") == "UNTESTED":
        missing.append("V3_numeric")
    if gate in (None, "", "SKIP"):
        missing.append("V4_gate")
    if hard:
        return "FAIL", hard
    if missing:
        return "UNTESTED", missing
    return "PASS", []


def stamp_png(src, out_png, verdict, reasons, lines):
    im = Image.open(src).convert("RGB")
    d = ImageDraw.Draw(im)
    color = {"PASS": (20, 120, 40), "FAIL": (170, 20, 20), "UNTESTED": (150, 110, 0)}[verdict]
    d.rectangle([0, 0, im.width, 58], fill=(255, 255, 255))
    d.text((8, 6), f"VERDICT: {verdict}" + (f"  ({', '.join(reasons)})" if reasons else ""), fill=color)
    for i, ln in enumerate(lines[:3]):
        d.text((8, 22 + i * 12), ln, fill=(40, 40, 40))
    im.save(out_png)


def text(rep) -> str:
    L = rep["layers"]
    return "\n".join([
        f"COMPOSITE {rep['verdict']}"
        + (f"｜{', '.join(rep['reasons'])}" if rep["reasons"] else ""),
        f"  V1 same_frame {L['V1_same_frame']}（bbox Δ {L.get('bbox_delta')}px）｜"
        f"silhouette IoU {L.get('silhouette_iou')}",
        f"  V2 connectivity {L['V2_connectivity']}｜块数 {L.get('components_before')}→{L.get('components_after')}"
        f"｜远端碎屑 {L.get('debris_before')}→{L.get('debris_after')}",
        f"  V3 numeric {L['V3_numeric']}｜p99.9 {L.get('p999')}（限 {L.get('limits', ['-'])[0]}）"
        f"｜尖刺占比 {L.get('spike_share')}（限 {L.get('limits', ['-', '-'])[1]}）",
        f"  V4 gate {rep['gate']}",
    ])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--before", required=True)
    ap.add_argument("--after", required=True)
    ap.add_argument("--readings-after", default="")
    ap.add_argument("--metric-part", default="cloth_top")
    ap.add_argument("--limit-p999", type=float, default=3.0)
    ap.add_argument("--limit-spike-rate", type=float, default=0.005)
    ap.add_argument("--gate", default="SKIP")
    ap.add_argument("--frame", choices=["check", "fixed"], default="check",
                    help="fixed=调用方保证同相机（改前后只差权重，rest 几何与相机参数一致）")
    ap.add_argument("--out", default="")
    ap.add_argument("--stamp", default="")
    ap.add_argument("--json", default="")
    a = ap.parse_args(argv)
    layers = image_layers(a.before, a.after, frame=a.frame)
    rd = read_json(Path(a.readings_after)) if a.readings_after else None
    layers.update(numeric_layers(rd, a.metric_part, a.limit_p999, a.limit_spike_rate))
    verdict, reasons = decide(layers, a.gate)
    rep = {"schema": "composite_verdict/1", "verdict": verdict, "reasons": reasons,
           "gate": a.gate, "layers": layers, "metric_part": a.metric_part}
    print(text(rep))
    if a.json:
        Path(a.json).parent.mkdir(parents=True, exist_ok=True)
        write_json(Path(a.json), rep, indent=1)
    if a.stamp:
        lines = [f"p99.9 {layers.get('p999')}x / spike {layers.get('spike_share')} / gate {a.gate}",
                 f"blocks {layers.get('components_before')}->{layers.get('components_after')} "
                 f"debris {layers.get('debris_before')}->{layers.get('debris_after')}"]
        stamp_png(a.after, a.stamp, verdict, reasons, lines)
        print("STAMP", a.stamp)
    return 0 if verdict != "FAIL" else 1


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
