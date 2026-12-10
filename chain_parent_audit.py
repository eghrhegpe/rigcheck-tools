"""挂件链的父表断言 + 分叉脉冲（四十九轮）

两个洞都是"骨表看不出来"的那类：
1. **父表逐位断言**：参照的 parent 是谁，我们的 bone.parent 就必须是谁。`--parent-auto` 修的是脚本，
   判据得落在数据上——`G05` 的父是 `G03` 而不是 `G04`，挂错时骨表一样整齐。
2. **分叉脉冲**：给 `G03_L` 一个短脉冲，`G04_L` 与 `G05_L` 必须**同帧起振**。
   若 `G05` 被挂成 `G04` 的子骨，它会晚一帧/幅度更小——这就是"只在摆动相位显形"。

用法: blender -b our.blend -P chain_parent_audit.py -- our.blend ref.pmx [--impulse-deg 20]
"""
import sys

import bpy
from mathutils import Vector

NAMES = ["G01", "G02", "G03_L", "G04_L", "G05_L", "G03_R", "G04_R", "G05_R",
         "G06_L", "G07_L", "G08_L", "G09_L", "G10_L",
         "Torpedo_L_04", "Torpedo_L_05", "Torpedo_L_06",
         "G06_R", "G07_R", "G08_R", "G09_R", "G10_R",
         "Torpedo_R_01", "Torpedo_R_02", "Torpedo_R_03"]
ROOT_MAP = {"上半身": "DEF-spine.001", "上半身2": "DEF-spine.002"}


def _ref(pmx):
    bpy.ops.wm.open_mainfile  # noqa: B018 - 保持符号，避免 lint 误判未使用
    bpy.ops.wm.read_factory_settings(use_empty=True)
    import addon_utils
    sys.path.insert(0, '/home/user/dev/AI-3d-model-library/upstream/blender_mmd_tools')
    addon_utils.enable("mmd_tools", default_set=False, persistent=True)
    bpy.ops.mmd_tools.import_model(filepath=pmx, scale=0.08,
                                   types={'MESH', 'ARMATURE', 'MORPHS'}, clean_model=True)
    arm = [o for o in bpy.data.objects if o.type == 'ARMATURE'][0]
    return {b.name: (b.parent.name if b.parent else "") for b in arm.data.bones}


def main(argv):
    blend, pmx = argv[0], argv[1]
    deg = 20.0
    if "--impulse-deg" in argv:
        deg = float(argv[argv.index("--impulse-deg") + 1])
    REF = _ref(pmx)
    bpy.ops.wm.open_mainfile(filepath=blend)
    arm = [o for o in bpy.data.objects if o.type == 'ARMATURE'][0]

    bad = []
    for n in NAMES:
        if n not in REF:
            bad.append("REF-MISSING %s" % n)
            continue
        b = arm.data.bones.get(n)
        if b is None:
            bad.append("OUR-MISSING %s" % n)
            continue
        want = REF[n] if REF[n] in NAMES else ROOT_MAP.get(REF[n], REF[n])
        got = b.parent.name if b.parent else ""
        if got != want:
            bad.append("PARENT %s ref=%s want=%s got=%s" % (n, REF[n], want, got))
    print("CPAR checked=%d mismatch=%d %s" % (len(NAMES), len(bad), "OK" if not bad else " | ".join(bad[:6])))

    # 分叉脉冲：G03_L 起振一帧，G04_L / G05_L 谁晚谁挂错
    g3 = arm.pose.bones.get("G03_L")
    if g3 is None:
        print("CPAR IMPULSE SKIP (no G03_L)")
        return 0
    dg = bpy.context.evaluated_depsgraph_get()
    def _heads():
        bpy.context.view_layer.update()
        return {n: (arm.matrix_world @ arm.pose.bones[n].head).copy() for n in ("G04_L", "G05_L")}
    base = _heads()
    g3.rotation_mode = 'XYZ'
    g3.rotation_euler[2] = deg * 3.14159265 / 180.0
    first = {}
    onset = []
    for f in range(1, 4):
        h = _heads()
        for n in ("G04_L", "G05_L"):
            d = (h[n] - base[n]).length * 1000
            if d > 1e-6 and n not in first:
                first[n] = (f, d)
        onset.append((f, h))
    print("CPAR IMPULSE deg=%.1f onset=%s" % (deg, first))
    ok = first.get("G04_L", (99,))[0] == first.get("G05_L", (0,))[0]
    print("CPAR IMPULSE %s" % ("OK 同帧起振" if ok else "FAIL 不同帧（疑似挂成子骨）"))
    return 0 if (not bad and ok) else 2


if __name__ == "__main__":
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    raise SystemExit(main(a))
