"""pose_check.py — 指定动作帧，打印各骨的世界位置，判断姿态是否离谱

    blender -b x.blend --python pose_check.py -- --action Idle --frame 1 --bones upper_arm.R,forearm.R,hand.R
"""
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy

from riglib import bind_action  # noqa: E402


import os as _rcu_os, sys as _rcu_sys
from rigcheck_util import parse_kv_argv as opts  # noqa: E402  （R9-F2：CLI 解析唯一实现）


o = opts()
# R38-F18：裸 next() 在无骨架场景上抛 StopIteration（bpy -b 下是裸 traceback）；
# 对齐兄弟探针：找不到就明说缺什么、以错误码退出。
arm = next((ob for ob in bpy.data.objects if ob.type == "ARMATURE"), None)
if arm is None:
    print("没有 ARMATURE 对象——pose_check 要绑好骨架的件，别喂白模/空场景")
    sys.exit(2)
want = o.get("bones", "upper_arm.R,forearm.R,hand.R").split(",")

print("REST (armature space, m):")
for b in arm.data.bones:
    if b.name in want:
        print(f"  {b.name:<12} head={tuple(round(x, 3) for x in b.head_local)} tail={tuple(round(x, 3) for x in b.tail_local)}")

for act_name in o.get("action", "Idle").split(","):
    bind_action(arm, bpy.data.actions[act_name])
    for f in [int(x) for x in o.get("frame", "1").split(",")]:
        bpy.context.scene.frame_set(f)
        print(f"POSE {act_name} f{f}:")
        for pb in arm.pose.bones:
            if pb.name in want:
                h = pb.head
                t = pb.tail
                print(f"  {pb.name:<12} head=({h.x:+.3f},{h.y:+.3f},{h.z:+.3f}) "
                      f"tail=({t.x:+.3f},{t.y:+.3f},{t.z:+.3f})  rotEuler={tuple(round(x, 3) for x in pb.rotation_euler)}")
