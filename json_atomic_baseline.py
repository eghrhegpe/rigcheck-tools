# -*- coding: utf-8 -*-
"""规则 27 的冻结清单：`json.dump(obj, open(p,\"w\"))`，**按文件计数**（2026-12-12 首建）。

全仓 27 处（首建 122）。2026-12-12 大收敛：115 → 27，88 处改为 rigcheck_util.write_json
（tmp+fsync+replace）。收掉的都是 "ensure_ascii=False, indent=1" 或 indent=2 形态——
与 write_json 输出**逐字节一致**，所以是纯等价替换，不是改格式。

剩 27 处是**输出会变**的形态（默认 ensure_ascii=True / 无 indent 的紧凑写），
改完字节不同，需要逐个确认下游没有指纹比对再动。

手搓写的坏处不是慢，是半截：崩溃/断电时留下不完整 JSON，规则 16 会把整份读数判成「解析失败」
——能发现，救不回。清单只减不增；某文件降下来会提示收紧。
"""
from __future__ import annotations

FROZEN = {
    'anim_cycle_test.py': 1,
    'bpy_piece.py': 1,
    'clavicle_lab.py': 1,
    'cloth_bake_ssd.py': 1,
    'fix_joints_sym.py': 1,
    'foot_roll_probe.py': 1,
    'hair_spring_sweep.py': 1,
    'heat_dump.py': 1,
    'influence_matrix.py': 1,
    'intake_watch.py': 1,
    'neighbor_scan.py': 2,
    'part_join.py': 1,
    'part_scan.py': 1,
    'pose_transfer.py': 1,
    'puff_lab.py': 1,
    'rig_name_map.py': 1,
    'rig_snapshot.py': 1,
    'seam_budget.py': 1,
    'shape_gate.py': 1,
    'skirt_collide.py': 1,
    'skirt_flare_probe.py': 1,
    'skirt_follow_measure.py': 1,
    'skirt_schematic.py': 1,
    'skirt_swing_sim.py': 1,
    'skirt_vis.py': 1,
}
