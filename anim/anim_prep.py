"""anim_prep.py — Tripo 线 blend 的动画前置清理（装 clip 之前跑）

    blender -b --factory-startup --python _rigcheck/anim_prep.py -- <in.blend> <out.blend>

做两件事，都是 `135` 实测踩出来的：

1. **删掉未重定向的原始动作**（`Armature|angry_01.001` 这类）。
   Tripo 动作 zip 里带进来的 FBX 动作会以 `Armature|<clip>` 命名留在 blend 里，且
   **带 fake_user**。glTF 导出器按「活动动作 + NLA 轨道 + 有 fake_user 的动作」取动画，
   于是它会被当成额外一段导出——而它键的是源骨架的名字，在本骨架上一条都对不上，
   导出结果是 **222 个通道全 2 帧的常量**。形状完全合法（有 animation/sampler/时长），
   引擎里播起来不动。闸门 `ANIM_CONSTANT`（`133`）会逮住它，但那时已经导完一遍。
   **别用 `redo_idlewalk --clean-fbx` 代替本步**：它按 `Armature|` 前缀删，
   把要保留的 `Armature|angry_01.001_retarget` 一起删了。

2. **动作名归一**：去 `Armature|` 前缀、`xxx.001_retarget` → `xxx_retarget`。
   名字会原样变成 NLA 轨道名与 GLB 动画名，`|` 和 `.001` 带到引擎里没有任何好处，
   且与自家四件的 `afraid_retarget` / `angry_01_retarget` 写法不一致。

实测（`135`）：战舰 `Armature|angry_01.001` 与碧蓝同名件都是这条；莲、小春没有（Rigify 线）。
跑完接 `animlib_apply`（装 clip）→ `redo_idlewalk`（idle/walk + NLA + 导出）。
"""
from __future__ import annotations

import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy

def main():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if len(a) < 2:
        print("用法: -- <in.blend> <out.blend>", file=sys.stderr)
        raise SystemExit(2)   # rc=1 会被 run.py 当"软失败"放过（R19-F4）
    SRC, OUT = a[0], a[1]

    bpy.ops.wm.open_mainfile(filepath=SRC)

    dropped, renamed = [], []
    # 1) 未重定向的原始动作：Armature|xxx 且不带 _retarget
    for act in list(bpy.data.actions):
        if act.name.startswith("Armature|") and not act.name.endswith("_retarget"):
            dropped.append(act.name)
            bpy.data.actions.remove(act)

    # 2) 归一命名
    for act in list(bpy.data.actions):
        new = act.name.split("|", 1)[-1].replace(".001_retarget", "_retarget")
        if new != act.name:
            old = act.name
            act.name = new
            renamed.append(f"{old} -> {new}")

    print(f"DROP|{len(dropped)} 条原始动作：{dropped}")
    print(f"RENAME|{len(renamed)} 条：{renamed}")
    print("REMAIN|", [x.name for x in bpy.data.actions])

    bpy.ops.wm.save_as_mainfile(filepath=OUT)
    print("DONE|", OUT)


if __name__ == "__main__":
    main()
