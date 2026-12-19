# -*- coding: utf-8 -*-
"""独立物理事实 Oracle：不导入 anim_action_eval / measure_edge_metrics。

单帧尖峰夹具的物理定义（见 tests/blender_anim_oracle_fixture.py）：
  - 目标边 rest = 100mm；
  - frame 3 posed = 120mm（+20mm，ratio 1.2），其余帧 100mm；
  - 该计算只用长度差与比值本身，作为检测器读数的独立真值。
"""
from __future__ import annotations

ORACLE_SPIKE_ACTION = "spike"
ORACLE_SPIKE_REST_MM = 100.0
ORACLE_SPIKE_POSED_MM = {1: 100.0, 2: 100.0, 3: 120.0, 4: 100.0, 5: 100.0}


def oracle_edge_facts(rest_mm, posed_by_frame):
    rows = []
    for frame, posed_mm in sorted(posed_by_frame.items()):
        delta = abs(float(posed_mm) - float(rest_mm))
        rows.append({
            "frame": int(frame),
            "delta_mm": delta,
            "signed_delta_mm": float(posed_mm) - float(rest_mm),
            "ratio": float(posed_mm) / float(rest_mm),
        })
    worst = max(rows, key=lambda r: r["delta_mm"]) if rows else None
    return {
        "worst_action_frame": worst["frame"] if worst else None,
        "max_delta_mm": worst["delta_mm"] if worst else 0.0,
        "max_ratio": max((r["ratio"] for r in rows), default=1.0),
        "per_frame": rows,
    }
