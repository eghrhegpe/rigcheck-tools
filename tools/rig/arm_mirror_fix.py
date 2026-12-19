# -*- coding: utf-8 -*-
"""arm_mirror_fix.py — 用左臂镜像修复右臂 DEF 骨（Rigify DEF 层）

    blender -b asset.blend --python arm_mirror_fix.py -- --out fixed.blend [--json r.json] [--dry-run]

为什么：
  Tripo 系绑定偶见右臂链长度/位置建坏（实测茉子 upper_arm.L 59.8 mm vs R 14.2 mm，
  两侧肘部高度差约 100 mm）。权重怎么修都救不回来，因为旋转支点本身就错位。
  本脚本以左臂为真值，把右臂 DEF 骨的 head/tail 镜像到 -X，并同步镜像 roll。

边界：
  - 只动 DEF-* 且 base 属于肩/臂/手链的 .R 骨；不碰 ORG/MCH 与躯干；
  - 只改**静置骨架**（rest），不改姿态、不改权重；权重需另跑 region_rebind 重建；
  - 改完必须重新导出 glb 再测形变（.blend 内 DEF 骨受约束驱动，直接摆 pose 读不出真值）。
"""
from __future__ import annotations
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from proc_io import write_json  # noqa: E402

import json
import sys
from pathlib import Path

import bpy
from mathutils import Vector

ARM_BASES = {"shoulder", "upper_arm", "forearm", "hand", "palm", "thumb",
             "f_index", "f_middle", "f_ring", "f_pinky"}


def _args():
    from core.cli import spec   # 本地导入：脚本自举顺序不受影响
    o = spec(defaults={'out': '', 'json': '', 'dry': False}, options={'out': 'out', 'json': 'json'}, flags={'dry-run': ('dry', True)})
    return o["out"], o["json"], o["dry"]


def main() -> int:
    out, json_out, dry = _args()
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    arm = max(arms, key=lambda a: sum(1 for b in a.data.bones if b.name.startswith("DEF-")))
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm.data.edit_bones

    rows = []
    for name in [b.name for b in eb]:
        if not name.startswith("DEF-") or not name.endswith(".R"):
            continue
        base = name[4:-2]
        if base not in ARM_BASES:
            continue
        left = eb.get(f"DEF-{base}.L")
        if left is None:
            continue
        b = eb[name]
        before = (round(b.length * 1000, 1), tuple(round(v, 3) for v in b.head))
        b.head = Vector((-left.head.x, left.head.y, left.head.z))
        b.tail = Vector((-left.tail.x, left.tail.y, left.tail.z))
        b.roll = -left.roll
        rows.append({"bone": name, "len_before_mm": before[0],
                     "len_after_mm": round(b.length * 1000, 1),
                     "head_before": before[1]})
    bpy.ops.object.mode_set(mode="OBJECT")

    rep = {"asset": Path(bpy.data.filepath).name, "fixed": rows, "dry_run": dry}
    print("MIRROR fixed=%d dry=%s" % (len(rows), dry))
    for r in rows:
        print("  %-18s %6.1f -> %6.1f mm" % (r["bone"], r["len_before_mm"], r["len_after_mm"]))
    if json_out:
        write_json(Path(json_out), rep, indent=1)
    if not dry and out:
        bpy.ops.wm.save_as_mainfile(filepath=out)
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
