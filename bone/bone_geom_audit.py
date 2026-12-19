# -*- coding: utf-8 -*-
"""bone_geom_audit.py — 骨架几何体检：左右骨长不对称 + 骨链断开

    blender -b asset.blend --python bone_geom_audit.py -- [--json r.json] [--mm 3] [--strict]

    --strict：有 ASYM 或 GAP 即返 1（asset_fail）；不给时只报数返 0。

为什么：
  权重修好了形变还是一团，先要看骨本身对不对。Tripo 系绑定常出现「左右骨长不一致」
  与「子骨 head 不接父骨 tail」，前者让同一动作左右两侧摆幅不同，后者让旋转支点错位，
  两者都会表现成「肩/肘突然塌陷或拉长」，且不会体现在 glb_gate 的权重检查里。

判据：
  1. 对称：同名 base 的 .L/.R 骨长，取两长之比，> 1.15 或 < 0.87 记为 ASYM；
  2. 衔接：子骨 head 与父骨 tail 的距离，> mm 毫米记为 GAP——**只对骨链延续判**
     （upper_arm→forearm→hand、thigh→shin→foot→toe、spine 分段、neck→head…）。
     2026-12-19 修：原来把**所有** DEF 父子骨都当「本应相接」，把 breast→spine、
     shoulder→spine 这类合法非连接骨也记成 GAP。现在非链骨跳过并计数 `gaps_skipped`。
"""
from __future__ import annotations

import json
import sys

import numpy as np
from pathlib import Path

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import write_json  # noqa: E402
from bone_geom import pick_armature, world_seg  # noqa: E402
try:                      # 纯函数（expect_connected）给 selftest 用
    import bpy            # noqa: F401
except ModuleNotFoundError:  # pragma: no cover
    bpy = None

# (子骨名片段, 父骨名片段)：骨链延续，期望 child.head == parent.tail
CHAIN_HINTS = (
    ("forearm", "upper_arm"),
    ("hand", "forearm"),
    ("shin", "thigh"),
    ("foot", "shin"),
    ("toe", "foot"),
    ("upper_arm", "shoulder"),
    ("thigh", "pelvis"),
    ("neck", "spine"),
    ("head", "neck"),
)


def expect_connected(parent_name, child_name):
    """父子骨名是否属于「本应端点相接」的骨链延续（否则是非连接骨，间隙合法）。"""
    p = parent_name.replace("DEF-", "")
    c = child_name.replace("DEF-", "")
    for ck, pk in CHAIN_HINTS:
        if ck in c and pk in p:
            return True
    if p.startswith("spine") and c.startswith("spine"):
        return True
    return False


def _args():
    from core.cli import spec   # 本地导入：脚本自举顺序不受影响
    o = spec(defaults={'json': '', 'mm': 3.0, 'strict': False},
             options={'json': 'json', 'mm': 'mm'}, flags={'strict': ('strict', True)},
             casts={'mm': float})
    return o["json"], o["mm"], bool(o["strict"])


def main() -> int:
    json_out, gap_mm, strict = _args()
    arm = pick_armature(default=None)  # 空场景 max() 会抛 ValueError；统一选骨架口径
    if arm is None:
        print("NO_ARMATURE", file=sys.stderr)
        return 2
    bones = {b.name: b for b in arm.data.bones if b.name.startswith("DEF-")}

    asym, gaps, gaps_skipped = [], [], 0
    for name, b in bones.items():
        if not name.endswith(".L"):
            continue
        r = bones.get(name[:-2] + ".R")
        if not r:
            continue
        lo, hi = sorted((b.length, r.length))
        ratio = hi / lo if lo > 1e-9 else float("inf")
        if ratio > 1.15:
            asym.append({"pair": name[:-2], "len_L_mm": round(b.length * 1000, 1),
                         "len_R_mm": round(r.length * 1000, 1), "ratio": round(ratio, 2)})

    for name, b in bones.items():
        if not b.parent or not b.parent.name.startswith("DEF-"):
            continue
        if not expect_connected(b.parent.name, name):
            gaps_skipped += 1          # 合法非连接骨（breast/shoulder/附加链…）不判 GAP
            continue
        _h, _ = world_seg(arm, b)          # 骨端世界坐标（bone_geom 唯一口径）
        _, _t = world_seg(arm, b.parent)
        gap = float(np.linalg.norm(_h - _t)) * 1000.0
        if gap > gap_mm:
            gaps.append({"bone": name, "parent": b.parent.name, "gap_mm": round(gap, 1)})

    rep = {"asset": Path(bpy.data.filepath).name, "bones": len(bones),
           "asym": sorted(asym, key=lambda x: -x["ratio"]), "gaps": sorted(gaps, key=lambda x: -x["gap_mm"]),
           "gap_threshold_mm": gap_mm, "gaps_skipped": gaps_skipped}
    print("GEOM " + json.dumps({k: rep[k] for k in ("asset", "bones", "gap_threshold_mm", "gaps_skipped")},
                               ensure_ascii=False))
    print("ASYM_COUNT %d  GAP_COUNT %d  GAP_SKIPPED %d" % (len(asym), len(gaps), gaps_skipped))
    for a in rep["asym"][:10]:
        print("  ASYM %-18s L=%5.1fmm R=%5.1fmm x%.2f" % (a["pair"], a["len_L_mm"], a["len_R_mm"], a["ratio"]))
    for g in rep["gaps"][:10]:
        print("  GAP  %-20s <- %-18s %5.1fmm" % (g["bone"], g["parent"], g["gap_mm"]))
    if json_out:
        write_json(Path(json_out), rep, indent=1)
    return 1 if (strict and (asym or gaps)) else 0


if __name__ == "__main__":
    from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）
    raise SystemExit(emit_rc(main() or 0))
