# -*- coding: utf-8 -*-
"""独立物理事实 Oracle：不导入 anim_action_eval / measure_edge_metrics。

单帧尖峰夹具的物理定义（见 anim/anim_defect_fixture.py）：
  - 目标边 rest = 100mm；
  - frame 3 posed = 120mm（+20mm，ratio 1.2），其余帧 100mm；
  - 该计算只用长度差与比值本身，作为检测器读数的独立真值。
"""
from __future__ import annotations

ORACLE_SPIKE_ACTION = "spike"
ORACLE_SPIKE_REST_MM = 100.0
ORACLE_SPIKE_POSED_MM = {1: 100.0, 2: 100.0, 3: 120.0, 4: 100.0, 5: 100.0}


from anim.anim_defect_protocol import oracle_edge_facts  # noqa: E402,F401
