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

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy


class NoArmature(RuntimeError):
    """没有骨架是**常见输入**（未绑定的 GLB 本来就没有），不是致命错误。

    2026-12-09 实测：这里原是 `raise SystemExit`，而 shot_turnaround 用
    `except Exception` 兜——SystemExit 属 BaseException，捕不到，于是整只 Blender
    进程在四视图渲完后直接退出：rc=1、无 POSE_SIDECAR、无 SHOTS_DONE，
    看着像「渲染失败」，其实图全在。改成可捕获异常，调用方自己决定降级。
    """


def _round_list(seq, nd=4):
    return [round(float(x), nd) for x in seq]


def pose_hash(armature: str | None = None) -> dict:
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if armature:
        arms = [o for o in arms if o.name == armature]
    if not arms:
        raise NoArmature("没有 armature")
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
    try:
        print("POSE_HASH " + json.dumps(pose_hash(a.armature), ensure_ascii=False))
    except NoArmature as e:
        print("POSE_HASH_SKIP " + str(e), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
