"""姿态传递：把参照骨架解算后的**每根骨的世界矩阵**搬到我们的骨上，再比顶点（2026-12-10 四十三轮）

用法（两段，各跑一次 Blender）：
  ... -- <pmx|blend> dump <out.json> <verts.npy> --op 足ＩＫ.L:loc:0,0,0.12 [--op ...] [--constraints keep|mute]
  ... -- <our.blend> apply <bones.json> <out.npy> [--out-blend file.blend]

为什么要有它：直接"转某根骨"在参照上常常量不到东西——凌波转 `足.L` 60°，大腿/小腿/靴位移
**0.0mm**，因为真实变形走 `足D/ひざD/足首D` 平行链 + `足ＩＫ`，不归 `足.L` 管。这时任何"我们动了
多少"都是自己跟自己比。姿态传递绕开驱动方式：参照怎么解算都行（IK、约束、物理），
只把它**解算后的骨矩阵**拿过来，两边的骨姿态因此严格相同，剩下的差异才是权重问题。

映射只走 `bone_map_check` 那套别名（DEF-* ↔ MMD 名），不猜。未映射的骨不传，打印计数。
"""
import json
import math
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy

from rigcheck_util import write_json, read_json  # noqa: E402

# DEF ↔ MMD（只列有确定对应关系的；两侧各一组）
PAIRS = {
    "DEF-thigh.L": "足.L", "DEF-shin.L": "ひざ.L", "DEF-foot.L": "足首.L", "DEF-toe.L": "つま先.L",
    "DEF-thigh.R": "足.R", "DEF-shin.R": "ひざ.R", "DEF-foot.R": "足首.R", "DEF-toe.R": "つま先.R",
    "DEF-upper_arm.L": "腕.L", "DEF-forearm.L": "ひじ.L", "DEF-hand.L": "手首.L",
    "DEF-upper_arm.R": "腕.R", "DEF-forearm.R": "ひじ.R", "DEF-hand.R": "手首.R",
    "DEF-shoulder.L": "肩.L", "DEF-shoulder.R": "肩.R",
    "DEF-spine": "下半身", "DEF-spine.001": "上半身", "DEF-spine.002": "上半身2",
    "DEF-spine.004": "首", "DEF-spine.005": "頭",
}


def _import_ref(path):
    if path.lower().endswith(".pmx"):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        import addon_utils
        addon_utils.enable("mmd_tools", default_set=False, persistent=True)
        bpy.ops.mmd_tools.import_model(filepath=path, scale=0.08,
                                       types={'MESH', 'ARMATURE', 'MORPHS'}, clean_model=True)
    else:
        bpy.ops.wm.open_mainfile(filepath=path)
    return [o for o in bpy.data.objects if o.type == 'ARMATURE'][0]


def _apply_ops(arm, ops, constraints):
    for pb in arm.pose.bones:
        if constraints == "mute":
            for c in pb.constraints:
                c.mute = True
        pb.rotation_mode = 'QUATERNION'
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.location = (0, 0, 0)
    for op in ops:
        name, kind, rest = op.split(":", 2)
        pb = arm.pose.bones[name]
        if kind == "rot":
            axis, deg = rest.split(":")
            M = pb.bone.matrix_local.to_3x3()
            R = __import__("mathutils").Matrix.Rotation(math.radians(float(deg)), 3, axis)
            pb.rotation_quaternion = (M.inverted() @ R @ M).to_quaternion()
        elif kind == "loc":
            pb.location = tuple(float(x) for x in rest.split(","))
    bpy.context.view_layer.update()


def _verts(out_npy):
    dg = bpy.context.evaluated_depsgraph_get()
    pts = []
    for o in bpy.data.objects:
        if o.type != 'MESH' or not len(o.data.vertices):
            continue
        ev = o.evaluated_get(dg)
        for v in ev.data.vertices:
            pts.append(tuple(ev.matrix_world @ v.co))
    import numpy as np
    np.save(out_npy, np.array(pts, dtype=np.float64))
    print("PT verts=%d -> %s" % (len(pts), out_npy))


def main(argv):
    src, mode = argv[0], argv[1]
    ops = []
    constraints = "keep"
    i = 2
    out_blend = ""
    pos = []
    while i < len(argv):
        if argv[i] == "--op":
            ops.append(argv[i + 1])
            i += 2
        elif argv[i] == "--constraints":
            constraints = argv[i + 1]
            i += 2
        elif argv[i] == "--out-blend":
            out_blend = argv[i + 1]
            i += 2
        else:
            pos.append(argv[i])
            i += 1
    if mode == "dump":
        out_json, out_npy = pos[0], pos[1]
        arm = _import_ref(src)
        _apply_ops(arm, ops, constraints)
        bones = {"__arm_world__": [round(float(x), 7) for row in arm.matrix_world for x in row],
                 "__rest__": {b.name: [round(float(x), 7) for row in b.matrix_local.to_3x3() for x in row]
                              for b in arm.data.bones}}
        for pb in arm.pose.bones:
            bones[pb.name] = [round(float(x), 7) for row in pb.matrix for x in row]
        write_json(out_json, bones)
        _verts(out_npy)
        print("PT dumped bones=%d ops=%s constraints=%s" % (len(bones), ops, constraints))
        return 0
    # apply
    bones_json, out_npy = pos[0], pos[1]
    B = read_json(bones_json)
    bpy.ops.wm.open_mainfile(filepath=src)
    arm = [o for o in bpy.data.objects if o.type == 'ARMATURE'][0]
    for pb in arm.pose.bones:
        pb.rotation_mode = 'QUATERNION'
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.location = (0, 0, 0)
    order = sorted([b for b in arm.data.bones], key=lambda b: len(b.parent_recursive))
    done, missing = 0, []
    from mathutils import Matrix
    # 两边的**骨架物体变换**可以不同（本仓交付件 rest 朝 −Z，MMD 导入朝 +Y 之类），
    # 所以必须经世界空间换算，不能直接拿 armature-space 矩阵对拷：直接拷会把整套姿态
    # 拧 180°，控制用例（无操作）就能差出 20,000 顶点。
    AW = Matrix([B["__arm_world__"][0:4], B["__arm_world__"][4:8],
                 B["__arm_world__"][8:12], B["__arm_world__"][12:16]])
    to_ours = arm.matrix_world.inverted() @ AW
    for b in order:
        mmd = PAIRS.get(b.name)
        if not mmd:
            continue
        if mmd not in B:
            missing.append((b.name, mmd))
            continue
        m = B[mmd]
        pb = arm.pose.bones[b.name]
        # 传「姿态增量」而不是「绝对矩阵」：两边 rest 长度/朝向本就不同
        # （我们的 DEF-spine 链是重建的，MMD 是 下半身/上半身/上半身2）。
        # 绝对矩阵对拷会把整具骨架按参照的脊椎比例重排，控制用例（无操作）就差 20,000 顶点。
        R_ref_rest = Matrix([B["__rest__"][mmd][0:3], B["__rest__"][mmd][3:6],
                             B["__rest__"][mmd][6:9]])
        W_ref = Matrix([m[0:4], m[4:8], m[8:12], m[12:16]])
        delta = W_ref.to_3x3() @ R_ref_rest.inverted()
        R_our_rest = b.matrix_local.to_3x3()
        bpy.context.view_layer.update()
        head = pb.head.copy()
        pb.matrix = Matrix.Translation(head) @ (delta @ R_our_rest).to_4x4()
        bpy.context.view_layer.update()
        done += 1
    print("PT applied=%d missing=%s" % (done, missing[:6]))
    _verts(out_npy)
    if out_blend:
        bpy.ops.wm.save_as_mainfile(filepath=out_blend)
        print("PT saved", out_blend)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]))
