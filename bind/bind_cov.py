# -*- coding: utf-8 -*-
"""bind_cov.py — 绑定覆盖体检（任意 blend）：每骨 wsum/wmax + 未加权率 + BIND_RISK 判词

    blender -b <blend> -P _rigcheck/bind_cov.py -- [--json out.json]

白模阶段的绑定风险闸就调这里，避免每处各写一份"未加权率"统计。
"""
import json
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy

import bindlab  # noqa: E402
from rigcheck_util import parse_kv_argv  # noqa: E402

o = parse_kv_argv()
arm = max([x for x in bpy.data.objects if x.type == "ARMATURE"], key=lambda x: len(x.data.bones))
mesh = max([x for x in bpy.data.objects if x.type == "MESH" and
            any(m.type == "ARMATURE" for m in x.modifiers)], key=lambda x: len(x.data.vertices))
cov = bindlab.bone_coverage(mesh, arm)
g = bindlab.gate(cov)
out = dict(file=bpy.data.filepath.split("/")[-1], gate=g,
           verts=cov["verts"], unweighted_pct=cov["unweighted_pct"],
           thin_bones=cov["thin_bones"], weak_bones=cov["weak_bones"], per_bone=cov["per_bone"])
if o.get("json"):
    with open(o["json"], "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
print("BINDCOV " + json.dumps({k: out[k] for k in ("file", "gate", "verts", "unweighted_pct",
                                                   "thin_bones", "weak_bones")}, ensure_ascii=False))
