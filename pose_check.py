"""pose_check.py — 指定动作帧，打印各骨的世界位置，判断姿态是否离谱

    blender -b x.blend --python pose_check.py -- --action Idle --frame 1 --bones upper_arm.R,forearm.R,hand.R
"""
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from riglib import bind_action  # noqa: E402


def opts():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    kv = {}
    for i in range(0, len(a) - 1, 2):
        kv[a[i].lstrip("-")] = a[i + 1]
    return kv


o = opts()
arm = next(ob for ob in bpy.data.objects if ob.type == "ARMATURE")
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
