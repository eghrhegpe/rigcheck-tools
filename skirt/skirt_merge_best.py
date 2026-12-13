"""两套解按切点融合：f<=CUT 用源版本，f>CUT 用当前文件。

用法:
  blender -b <fine.blend> --factory-startup -P skirt/skirt_merge_best.py -- <out.blend> <src.blend> [CUT=28]

做法：在源文件里打开它的 skirt_correction，采 f<=CUT 的姿态值；回到当前文件的动作，
逐帧写回并插入关键帧。只动键值，不动权重/几何/绑定/弹簧。
源动作加载后会自动改名为 skirt_correction.001，落盘前统一改回原名。
"""
import sys

import bpy

ARGS = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OUT, SRC = ARGS[0], ARGS[1]
CUT = int(ARGS[2]) if len(ARGS) > 2 else 28

arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
ad = arm.animation_data
dest = ad.action
print("MERGE dest", repr(dest.name), "src", SRC, "cut", CUT)

with bpy.data.libraries.load(SRC, link=False) as (df, dt):
    dt.actions = ["skirt_correction"]
src = [x for x in dt.actions if x]
if not src:
    raise SystemExit("MERGE no source action")
src = src[0]

bones = [pb.name for pb in arm.pose.bones]
props = ("rotation_quaternion", "location", "scale")
sc = bpy.context.scene

ad.action = src
samples = {}
for f in range(1, CUT + 1):
    sc.frame_set(f)
    bpy.context.view_layer.update()
    samples[f] = {b: {p: tuple(getattr(arm.pose.bones[b], p)) for p in props} for b in bones}
print("MERGE sampled", len(samples))

ad.action = dest
for f in range(1, CUT + 1):
    sc.frame_set(f)
    for b in bones:
        pb = arm.pose.bones[b]
        for p in props:
            setattr(pb, p, samples[f][b][p])
        pb.keyframe_insert("rotation_quaternion", frame=f, group=b)
        pb.keyframe_insert("location", frame=f, group=b)
        pb.keyframe_insert("scale", frame=f, group=b)
print("MERGE wrote", CUT, "frames x", len(bones), "bones")

for a in list(bpy.data.actions):
    if a is not dest and a.name.startswith("skirt_correction"):
        bpy.data.actions.remove(a)
if dest.name != "skirt_correction":
    dest.name = "skirt_correction"
print("MERGE action", dest.name)

bpy.ops.wm.save_as_mainfile(filepath=OUT)
print("MERGE_SAVED", OUT)
