"""姿势指纹：只哈希变形骨的世界矩阵，round 4 位，避免浮点抖动。

在 Blender 内运行：
  blender --background X.blend --python pose_hash.py -- [--armature NAME]
输出一行 JSON：{"pose_hash": "...", "bones": n, "armature": [...]}

姿势不变、只改权重 → hash 不变；姿势改变 → hash 变。权重/材质不进姿势指纹。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys

import bpy


def _round_list(seq, nd=4):
    return [round(float(x), nd) for x in seq]


def pose_hash(armature: str | None = None) -> dict:
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if armature:
        arms = [o for o in arms if o.name == armature]
    if not arms:
        raise SystemExit("没有 armature")
    payload = []
    for arm in sorted(arms, key=lambda o: o.name):
        rows = [arm.name, _round_list(sum((list(r) for r in arm.matrix_world), []))]
        for pb in sorted(arm.pose.bones, key=lambda b: b.name):
            rows.append([pb.name, _round_list(sum((list(r) for r in pb.matrix), []))])
        payload.append(rows)
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return {
        "pose_hash": hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16],
        "bones": sum(len(a.pose.bones) for a in arms),
        "armature": [a.name for a in arms],
    }


def main() -> int:
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--armature", default=None)
    a = ap.parse_args(argv)
    print("POSE_HASH " + json.dumps(pose_hash(a.armature), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
