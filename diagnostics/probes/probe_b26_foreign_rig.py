"""批26：姿态空转（no-op pose）——门禁的 6 个姿态里，有几根真的动了肉？

起因是第三件资产 `常陆茉子-制服-绑定-v2.glb`（mixamo 34 骨、单壳）一直 `VERDICT REFUSED`，
想给它补一张骨名映射表。补表之前先量了一件事，量完就没必要补了：

  **rigify 导出件上，6 个姿态里 5 个（koharu 4 个）最大顶点位移 = 0.000mm。**

骨在、`rotation_euler` 也下了，但 glTF 导出把 rigify 的约束图烘焙掉了，`*_fk.*` 与 `DEF-*`
之间的驱动关系不复存在，于是 FK 骨转了个寂寞。旧读法把这种姿态记成 `ratio 1.0 / edges_gt_1_5 0`，
在人眼里就是"这个部位没问题"——**没测过被读成了通过**。

本探针只做三件可复算的事：
  1. 三件资产 × 6 姿态的最大顶点位移表（0.000mm 即空转）；
  2. `bind_audit` 新增的空转识别与这独立测量是否一致（同一套姿态、两路算法）；
  3. 第三件（唯一每根骨都真能带肉的）在单壳上跑一次拉伸，并检查它的 9.29× 是不是退化边造成的。
"""
import os
import sys

from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
_TOOL_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _TOOL_ROOT not in sys.path:
    sys.path.insert(0, _TOOL_ROOT)

import bpy  # noqa: E402
import numpy as np  # noqa: E402

import riglib  # noqa: E402
from bind import bind_audit as b    # noqa: E402
from paths_hash import VOLUME_BINDING, reports_root  # noqa: E402

_REPORTS = reports_root()
ASSETS = [
    ("matsuri_angles", str(_REPORTS / "weight_bind_2026-12-09" / "matsuri_angles.glb")),
    ("koharu_glb_classes", str(_REPORTS / "ruler_2026-12-09" / "koharu_glb_classes.glb")),
    ("matsuri_outfit_v2",
     str(Path(VOLUME_BINDING) / "千恋万花-常陆茉子" / "制服" / "绑定输出" / "常陆茉子-制服-绑定-v2.glb")),  # name-ok: 空转对照必须用这三件真资产
]

# 只在第三件上用：rigify 姿态表名 → mixamo 名（这套骨架没有手指）
ALIAS = {"hand_fk.R": "mixamorig:RightHand", "upper_arm_fk.R": "mixamorig:RightArm",
         "spine_fk.002": "mixamorig:Spine1", "neck": "mixamorig:Neck",
         "thigh_fk.L": "mixamorig:LeftUpLeg"}

FAILS = []


def check(name, ok, detail=""):
    print(("  ok   " if ok else "  FAIL ") + name + ("  " + detail if detail else ""))
    if not ok:
        FAILS.append(name)


def load(path):
    """选法与 bind_audit.main 完全一致（riglib.pick_armature + 带 Armature 修改器的网格）。

    第一版探针自己写 `next(ARMATURE)`：koharu 有两副骨架（29 骨 metarig / 222 骨 rigify），
    next() 抓到 metarig，于是"参照件 0/6 根骨可解"，整篇假红。选法必须复用被测入口。
    """
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=path)
    arm = riglib.pick_armature()
    meshes = [o for o in bpy.context.view_layer.objects
              if o.type == "MESH" and any(md.type == "ARMATURE" for md in o.modifiers)]
    try:
        riglib.fk_mode(arm)
    except Exception as exc:                   # 非 rigify 骨架没有 FK/IK 开关
        print("  fk_mode 跳过（%s）：%s" % (type(exc).__name__, exc))
    b._flush()
    return arm, meshes


def measure(arm, meshes, bone, axis, deg):
    """独立于 bind_audit 的第二路算法：求值后坐标的最大绝对位移（mm）。"""
    rest = {o.name: np.asarray(b._co(o), dtype=float) for o in meshes}
    ok = b._pose(arm, bone, axis, deg)
    cur = {o.name: np.asarray(b._co(o), dtype=float) for o in meshes}
    b._clear(arm)
    if not ok:
        return None
    return max(float(np.abs(cur[n] - rest[n]).max()) for n in rest) * 1000


def main():
    tables = {}
    for tag, path in ASSETS:
        if not os.path.exists(path):
            print("缺资产", path)
            continue
        arm, meshes = load(path)
        print("\n=== %s  （%s / %d 骨 / %d 网格）"
              % (tag, arm.name, len(arm.pose.bones), len(meshes)))
        rows = []
        for name, axis, deg in b.TESTS:
            alt = ALIAS.get(name)
            bone = b.resolve_pose_bone(arm, name) or (alt if alt and alt in arm.pose.bones else None)
            if bone is None:
                print("  %-14s 无此骨" % name)
                rows.append((name, None, None))
                continue
            mm = measure(arm, meshes, bone, axis, deg)
            print("  %-14s -> %-22s 最大顶点位移 %9.3f mm%s"
                  % (name, bone, mm, "" if mm >= b.POSE_MIN_MM else "   ← 空转"))
            rows.append((name, bone, mm))
        tables[tag] = rows

    rig = [(t,) + row for t in ("matsuri_angles", "koharu_glb_classes") for row in tables.get(t, [])]
    moved = [r for r in rig if r[3] is not None and r[3] >= b.POSE_MIN_MM]
    total = [r for r in rig if r[3] is not None]
    print("\n=== 结论 1：rigify 导出件上真正生效的姿态 %d/%d" % (len(moved), len(total)))
    check("rigify 件空转姿态 ≥7/11（0.000mm 的居多）", len(total) - len(moved) >= 7,
          "%d/%d 空转" % (len(total) - len(moved), len(total)))
    check("唯一真动的姿态是 spine_fk.002",
          {r[1] for r in moved} == {"spine_fk.002"}, str({r[1] for r in moved}))

    # 结论 2：bind_audit 自己的空转识别必须与独立测量一致
    print("\n=== 结论 2：bind_audit 的空转识别与独立测量是否一致")
    arm, meshes = load(ASSETS[0][1])
    b.NOOP.clear()
    b.SKIPPED.clear()
    b.audit_stretch(arm, meshes)
    noop_bones = {n[0] for n in b.NOOP}
    indep = {r[0] for r in tables["matsuri_angles"] if r[2] is not None and r[2] < b.POSE_MIN_MM}
    print("  bind_audit NOOP :", sorted(noop_bones))
    print("  独立测量空转    :", sorted(indep))
    check("两路判定逐骨相同", noop_bones == indep, "%d vs %d" % (len(noop_bones), len(indep)))

    # 结论 3：第三件是唯一"每根能对上的骨都真带肉"的件；拉伸数不许被当成可以直接和 rigify 比
    print("\n=== 结论 3：第三件（mixamo 单壳）")
    rows = tables.get("matsuri_outfit_v2", [])
    ok_rows = [r for r in rows if r[2] is not None]
    check("第三件对得上的骨都真带肉（无空转）", ok_rows and all(r[2] >= b.POSE_MIN_MM for r in ok_rows),
          "%d 根" % len(ok_rows))
    check("第三件无手指骨（f_pinky.03.R 缺席）",
          any(r[0] == "f_pinky.03.R" and r[1] is None for r in rows))
    arm, meshes = load(ASSETS[2][1])
    for o in meshes:
        E = np.array([e.vertices[:] for e in o.data.edges])
        co = np.asarray(b._co(o), dtype=float)
        base = np.linalg.norm(co[E[:, 0]] - co[E[:, 1]], axis=1) * 1000
        print("  %-10s 边 %6d  最短 %.3fmm  中位 %.3fmm  <0.2mm %d 条"
              % (o.name, len(base), base.min(), np.median(base), int((base < 0.2).sum())))
        check("%s 无 <0.2mm 退化边（9× 不是分母造成）" % o.name,
              int((base < 0.2).sum()) == 0, "%d 条" % int((base < 0.2).sum()))
    orig = list(b.TESTS)
    b.TESTS = [(ALIAS.get(n) or n, a, d) for n, a, d in orig]
    b.TESTS = [(n, a, d) for n, a, d in b.TESTS if n in arm.pose.bones]
    b.NOOP.clear()
    try:
        srows, worst = b.audit_stretch(arm, meshes)
    finally:
        b.TESTS = orig
    for r in srows:
        print("  %-26s %s" % (r["bone"], r["worst"]))
    print("  worst", worst)
    check("单壳件落 cloth 桶且跑出读数", worst["cloth"]["part"] == "outfit" and srows)
    print("  注：这些数换的是同号轴、未做方位校验（参照件本身空转，无从校验），只作量级参考")

    print("\nFAILS %d" % len(FAILS))
    for f in FAILS:
        print("  -", f)
    print("RESULT " + ("PASS" if not FAILS else "FAIL"))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    raise SystemExit(main())
