"""anim_rot_probe.py — 量动作里每个骨的实际峰值旋转角（相对 rest）

用法：
  blender -b <blend> --python _rigcheck/anim_rot_probe.py -- <out.json>

逐动作逐骨量四元数与 rest 的夹角，取峰值。输出 {bone: {action: peak_deg}}，
供 attribute_deform.py 把 rest ±45° 形变按幅度折算成动作里的估计形变。
"""
import bpy, sys, json, math
from mathutils import Quaternion

ARGS = sys.argv[sys.argv.index("--") + 1:]
BLEND, OUT = ARGS[0], ARGS[1]
bpy.ops.wm.open_mainfile(filepath=BLEND)

arm = next(o for o in bpy.data.objects
           if o.type == "ARMATURE" and "Metarig" not in o.name)

# 静音所有 NLA，逐条挂 action（同 anim_probe 的静音策略）
acts = list(bpy.data.actions)
print("ACTIONS:", [a.name for a in acts])

# rest 四元数
rest = {b.name: b.rotation_quaternion.copy() for b in arm.pose.bones}
for pb in arm.pose.bones:
    pb.rotation_mode = "QUATERNION"

nla_map = {}
for t in getattr(arm.animation_data, "nla_tracks", []) or []:
    for st in t.strips:
        if st.action is not None:
            nla_map[st.action.name] = t.name

out = {}   # bone -> {action: peak_deg}
for act in acts:
    arm.animation_data.action = None
    for t in arm.animation_data.nla_tracks:
        t.mute = (t.name != nla_map.get(act.name, "__none__"))
    arm.animation_data.action = act
    f0, f1 = (int(round(x)) for x in act.frame_range)
    step = max(1, (f1 - f0) // 24)
    peak = {}   # bone -> deg
    for f in range(f0, f1 + 1, step):
        bpy.context.scene.frame_set(f)
        bpy.context.view_layer.update()
        for pb in arm.pose.bones:
            q = pb.rotation_quaternion
            ang = 2 * math.acos(max(-1.0, min(1.0, rest[pb.name].rotation_difference(q).w)))
            deg = math.degrees(ang)
            if deg > peak.get(pb.name, 0):
                peak[pb.name] = deg
    for b, d in peak.items():
        out.setdefault(b, {})[act.name] = round(d, 1)
    print(f"  ROT {act.name:<18} frames={f0}..{f1} 骨数={len(peak)} 峰值max={max(peak.values()):.1f}deg")

for t in getattr(arm.animation_data, "nla_tracks", []) or []:
    t.mute = False

json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("SAVED", OUT)
