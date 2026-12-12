# -*- coding: utf-8 -*-
"""weight_report.py — fix_weights 的诊断报告载荷（纯函数，不 import bpy）。

起因（2026-12-12 实测）：fix_weights 在 NOTHING_TO_FIX 分支提前 return，
`--report` 根本不落盘 → 下游判词只能判 UNKNOWN。报告是证据，不是副作用，
无事可修也必须留证据（nothing_to_fix=true + 各项读数）。
"""
from __future__ import annotations

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from datetime import datetime


def payload(*, mesh, verts, deform_bones, pairs, conflict_edges, conflict_verts,
            alpha, modified_verts=0, by_bone=None, nothing_to_fix=False):
    return {
        "generated": datetime.now().astimezone().isoformat(timespec="seconds"),
        "mesh": mesh, "verts": int(verts), "deform_bones": int(deform_bones),
        "conflict_edges": int(conflict_edges), "conflict_verts": int(conflict_verts),
        "modified_verts": int(modified_verts), "alpha": float(alpha),
        "pairs": sorted(pairs),
        "modified_by_dominant_bone": dict(sorted((by_bone or {}).items(), key=lambda kv: -kv[1])),
        "nothing_to_fix": bool(nothing_to_fix),
    }


def write(path, doc):
    import json
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    return path
