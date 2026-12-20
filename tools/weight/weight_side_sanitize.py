# -*- coding: utf-8 -*-
"""weight_side_sanitize.py — 清掉「分侧件」里的**对侧骨权重**（跨侧串权）

    blender -b x.blend --python tools/weight/weight_side_sanitize.py -- --out y.blend [--parts arm_L,arm_R] \
        [--min-w 0.02] [--json j.json]

为什么要有（ADR-009 §二十.37）：
  koharu 的 `arm_R` 在袖–胸切缝那一圈装着 `DEF-shoulder.L`（单点占比 7.8/总共 2.2 万），
  摆脊柱 70° 时左肩被带着往反方向走、右袖却跟 `upper_arm.R`，切缝上的边被拉到
  **p99.9 7.41×**（同件远离切缝处 0 条热边）。这不是过渡带太窄，是**对侧骨串进来**：
  右袖不该有左肩的权重。

边界：
  - 只清 `*.L` / `*.R` 结尾的骨，且只在件名分侧（`_L` / `_R`）时清对侧；中央骨不动；
  - 默认只清 ≥`--min-w`（0.02）的对侧权重，避免把浮点残渣当成缺陷；
  - 清完逐点归一（Armature 本来也会归，但归一后四同对照才读得干净）；
  - 不改几何、不改骨架、不新增骨。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
from proc_io import write_json  # noqa: E402
from core.weight import group_name_map  # noqa: E402
from rigcheck_util import ensure_utf8_stdio, parse_kv_argv  # noqa: E402

ensure_utf8_stdio()

DEFAULT_MIN_W = 0.02   # 对侧权重清到这个量级；再小的是浮点残渣
SIDE_PART = re.compile(r"_(L|R)(?:_|$)")
SIDE_BONE = re.compile(r"\.(L|R)(?:\.\d+)?$", re.IGNORECASE)


def part_side(name: str):
    m = SIDE_PART.search(name)
    return m.group(1).upper() if m else None


def bone_side(name: str):
    m = SIDE_BONE.search(name)
    return m.group(1).upper() if m else None


def opposite(bone: str, part: str) -> bool:
    s = bone_side(bone)
    return bool(s) and s != part


def clean_objects(min_w=0.02, want_parts=None):
    """清「分侧件」里的对侧骨权重，逐点归一。返回每个件的清账行。

    抽成函数（批28）是为了让"修复"与"量效果"用同一份实现：探针要先量串权造成的形变、
    再调这里清掉、再量一次——如果探针自己再写一遍清除逻辑，就成了第 2 份实现，
    哪天这边改了阈值，探针会继续按旧口径证明"修好了"。
    """
    rows = []
    for ob in bpy.data.objects:
        if ob.type != "MESH" or len(ob.data.vertices) < 50:
            continue
        if not any(md.type == "ARMATURE" and md.object for md in ob.modifiers):
            continue
        if want_parts and ob.name not in want_parts:
            continue
        ps = part_side(ob.name)
        if not ps:
            continue
        idx = group_name_map(ob)
        groups = {g.index: g for g in ob.vertex_groups}
        cleared = touched = 0.0
        removed_w = 0.0
        for v in ob.data.vertices:
            hits = [g for g in v.groups if opposite(idx.get(g.group, ""), ps) and g.weight >= min_w]
            if not hits:
                continue
            for g in hits:
                removed_w += g.weight
                groups[g.group].remove([v.index])
                cleared += 1
            touched += 1
        # 清完归一（逐点）
        if touched:
            for v in ob.data.vertices:
                pairs = [(g.group, g.weight) for g in v.groups]
                tot = sum(w for _gi, w in pairs) or 1.0
                for gi, w in pairs:
                    groups[gi].add([v.index], w / tot, "REPLACE")
        rows.append({"part": ob.name, "side": ps, "verts_touched": int(touched),
                     "weights_cleared": int(cleared), "weight_sum_removed": round(removed_w, 4)})
        print("SIDE %-12s 侧 %s｜清 %d 条（%.2f 权重）｜涉 %d 顶点"
              % (ob.name, ps, cleared, removed_w, touched))
    return rows


def main(argv=None):
    o = parse_kv_argv()
    out = o.get("out")
    if not out:
        print("--out 必填", file=sys.stderr)
        return 2
    want_parts = [p.strip() for p in str(o.get("parts", "")).split(",") if p.strip()]
    rows = clean_objects(float(o.get("min-w", DEFAULT_MIN_W)), want_parts)
    if o.get("json"):
        write_json(Path(o["json"]), {"parts": rows}, indent=1)
    bpy.ops.wm.save_as_mainfile(filepath=str(out))
    print("→ %s" % out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
