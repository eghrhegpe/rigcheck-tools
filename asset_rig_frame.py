"""交付件体检：网格肢体轴 vs 骨架肢体轴 是否一致（+ 朝向）。

判据（从 koharu 缺陷反推出来的通用判据）：
  - 骨架的臂链沿哪条水平轴：取 DEF-upper_arm.* 首骨 head→tail 的水平主轴；
  - 网格的臂沿哪条水平轴：取手臂高度带内顶点的 |x|max vs |y|max；
  - 两者必须同轴，否则「骨不在肢体里」；
  - 另外比 骨架自报朝向(脚趾骨) 与 网格实际面朝（需外部确认，这里只输出骨架侧）。

用法：blender -b --python asset_rig_mesh_frame.py -- <root> <glb 相对路径> [...]
"""
import bpy, os, sys, json
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from riglib import pick_biggest_mesh, xform  # noqa: E402  （主网格挑选唯一实现）

ROOT = sys.argv[sys.argv.index("--") + 1:][0]
FILES = sys.argv[sys.argv.index("--") + 2:]


def analyze(rel):
    path = os.path.join(ROOT, rel)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=path)
    objs = list(bpy.context.scene.objects)
    meshes = [o for o in objs if o.type == "MESH" and len(o.data.vertices) > 100]
    arms = [o for o in objs if o.type == "ARMATURE"]
    out = {"file": rel}
    if not meshes or not arms:
        out["error"] = "no rig/body"
        return out
    mesh = pick_biggest_mesh(meshes)
    arm = arms[0]
    mat = arm.matrix_world

    co = np.empty(len(mesh.data.vertices) * 3)
    mesh.data.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    # R14：批量变换走 riglib.xform（原先逐顶点 Python 循环；bbox 只留 4 位，float32/64 差异不可见）
    W = xform(np.array(mesh.matrix_world), co)
    out["mesh_bbox_min"] = [round(float(x), 4) for x in W.min(axis=0)]
    out["mesh_bbox_max"] = [round(float(x), 4) for x in W.max(axis=0)]
    zmax = float(W[:, 2].max())
    band = W[(W[:, 2] > 0.62 * zmax) & (W[:, 2] < 0.92 * zmax)]
    ax, ay = float(np.abs(band[:, 0]).max()), float(np.abs(band[:, 1]).max())
    out["mesh_arm_axis"] = "X" if ax > ay else "Y"
    out["mesh_arm_absmax"] = {"x": round(ax, 4), "y": round(ay, 4)}

    # 骨架：臂链首骨、趾骨
    bones = {b.name: b for b in arm.data.bones}
    ua = None
    for n in bones:
        if n.startswith("DEF-upper_arm"):
            b = bones[n]
            h = mat @ b.head_local
            t = mat @ b.tail_local
            if ua is None or (h.z + t.z) / 2 > (ua[2].z + ua[3].z) / 2:
                ua = (n, h, t, (h + t) / 2)
    if ua:
        out["rig_arm_bone"] = ua[0]
        out["rig_arm_axis"] = "X" if abs((ua[3] - ua[1]).x) > abs((ua[3] - ua[1]).y) else "Y"
        out["rig_arm_head"] = [round(float(x), 4) for x in ua[1]]
    # 手指骨最大 |x| / |y|（手在骨架里的位置）
    fx, fy = 0.0, 0.0
    for n, b in bones.items():
        if n.startswith("DEF-f_") or n.startswith("DEF-hand"):
            h = mat @ b.head_local
            fx = max(fx, abs(h.x))
            fy = max(fy, abs(h.y))
    out["rig_hand_absmax"] = {"x": round(fx, 4), "y": round(fy, 4)}
    for side in (".L", ".R"):
        t = bones.get("DEF-toe" + side)
        f = bones.get("DEF-foot" + side)
        if t and f:
            d = (mat @ t.head_local) - (mat @ f.head_local)
            out["rig_toe_dir"] = [round(float(x), 4) for x in d]
            break
    out["same_axis"] = (out.get("mesh_arm_axis") == out.get("rig_arm_axis"))
    return out


rep = [analyze(f) for f in FILES]
for r in rep:
    print(json.dumps(r, ensure_ascii=False))
outp = os.path.join(ROOT, ".work/asset_rig_frame_check.json")
with open(outp, "w", encoding="utf-8") as fh:
    json.dump(rep, fh, ensure_ascii=False, indent=1)
print("WROTE", outp)
