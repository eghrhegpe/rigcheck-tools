# -*- coding: utf-8 -*-
"""test_bone_p0_pure.py — 审查 P0/P1 纯函数回归（不需要 Blender）。

  · bone_align_audit.inside_by_normal：朝外法线下体内点 (p-co)·n < 0 才是 inside（旧版判反）。
  · bone_geom_audit.expect_connected：只把骨链延续当「本应相接」；breast→spine / shoulder→spine 合法跳过。
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bone.bone_align_audit import inside_by_normal  # noqa: E402
from bone.bone_geom_audit import expect_connected  # noqa: E402
from bone.bone_inside_parity import BONES as PARITY_BONES, select_bones  # noqa: E402

FAIL = []


def check(name, got, want):
    if got != want:
        FAIL.append("%s: got %r want %r" % (name, got, want))


def main():
    # 表面顶点 (1,0,0)、法线 +x：原点在其内侧，x=2 在外侧
    co = np.array([1.0, 0.0, 0.0])
    n = np.array([1.0, 0.0, 0.0])
    check("体内点 dot<0 → inside", bool(inside_by_normal(np.array([0.0, 0.0, 0.0]), co, n)), True)
    check("体外点 dot>0 → outside", bool(inside_by_normal(np.array([2.0, 0.0, 0.0]), co, n)), False)
    check("表面点 dot==0 → outside", bool(inside_by_normal(co, co, n)), False)
    # 法线翻转（翻面壳）时结论随之翻转 —— 这正是「只能当局部启发式」的原因
    check("翻面壳符号翻转", bool(inside_by_normal(np.array([0.0, 0.0, 0.0]), co, -n)), False)

    # parity 选骨（第三轮）：Rigify 对照名优先；一个都不命中就退回全部 DEF- 骨（不再静默 0 行）
    class _B:
        def __init__(self, name):
            self.name = name

    class _Bones:
        def __init__(self, names):
            self._d = {n: _B(n) for n in names}

        def get(self, k):
            return self._d.get(k)

        def __iter__(self):
            return iter(self._d.values())

    class _Arm:
        def __init__(self, names):
            self.data = type("D", (), {"bones": _Bones(names)})()

    rigify = ["DEF-thigh.R", "DEF-spine", "Jaw", "DEF-extra"]
    check("parity 选骨：命中内置名只取内置交集", select_bones(_Arm(rigify)), ["DEF-spine", "DEF-thigh.R"])
    mixamo = ["mixamorig:Hips", "mixamorig:Spine", "DEF-a", "DEF-b"]
    check("parity 选骨：非 Rigify 骨架退回 DEF- 骨", select_bones(_Arm(mixamo)), ["DEF-a", "DEF-b"])
    check("parity 选骨：自动选骨受 limit 限制", select_bones(_Arm(mixamo), limit=1), ["DEF-a"])
    check("parity 选骨：完全无 DEF 骨给空表", select_bones(_Arm(["mixamorig:Hips"])), [])
    check("parity 内置名单仍 19 个", len(PARITY_BONES), 19)

    # 骨链延续才判 GAP
    for p, c in (("DEF-upper_arm.L", "DEF-forearm.L"), ("DEF-forearm.L", "DEF-hand.L"),
                 ("DEF-thigh.L", "DEF-shin.L"), ("DEF-shin.L", "DEF-foot.L"),
                 ("DEF-foot.L", "DEF-toe.L"), ("DEF-spine.001", "DEF-spine"),
                 ("DEF-shoulder.L", "DEF-upper_arm.L"), ("DEF-pelvis.L", "DEF-thigh.L"),
                 ("DEF-neck", "DEF-head")):
        check("链延续 %s→%s" % (p, c), expect_connected(p, c), True)
    for p, c in (("DEF-spine", "DEF-breast.L"), ("DEF-spine", "DEF-shoulder.L"),
                 ("DEF-spine", "DEF-upper_arm.L"), ("DEF-hair_01", "DEF-hair_02"),
                 ("DEF-spine", "DEF-thigh.L")):
        check("非连接骨 %s→%s" % (p, c), expect_connected(p, c), False)

    # 第四轮：骨族骨架选择口径统一（bone_geom.pick_armature），不再各写各的选法
    root = Path(__file__).resolve().parent.parent
    geom_src = (root / "bone" / "bone_geom.py").read_text(encoding="utf-8")
    check("bone_geom 暴露 pick_armature", "def pick_armature(default=None)" in geom_src, True)
    check("bone_geom pick_armature 导出", '"pick_armature"' in geom_src, True)
    for nm in ("inside", "cover", "solid", "align_audit", "extent", "geom_audit",
               "inside_parity", "liveness", "trim", "ledger"):
        src = (root / "bone" / ("bone_%s.py" % nm)).read_text(encoding="utf-8")
        check("%s 用统一 pick_armature" % nm, "pick_armature" in src, True)
        check("%s 不再 arms[0] 硬取" % nm, "arms[0]" not in src, True)
        check("%s 不再 next() 取场景第一个骨架" % nm, 'next(o for o in bpy.data.objects if o.type == "ARMATURE")' not in src, True)
        check("%s 不再自排 DEF- 骨选骨架" % nm,
              'key=lambda a: sum(1 for b in a.data.bones if b.name.startswith("DEF-"))' not in src, True)
        if nm not in ("liveness", "ledger"):
            check("%s 无骨架提前退出" % nm, "NO_ARMATURE" in src, True)

    # 第六轮：骨-皮证据统一走 bone_geom.skin_meshes（排除 WGT- 与隐藏件）
    check("bone_geom 暴露 skin_meshes", "def skin_meshes(arm" in geom_src, True)
    check("bone_geom skin_meshes 导出", '"skin_meshes"' in geom_src, True)
    for nm in ("inside", "cover", "solid", "align_audit", "inside_parity"):
        src = (root / "bone" / ("bone_%s.py" % nm)).read_text(encoding="utf-8")
        check("%s 皮肤网格走 skin_meshes" % nm, "skin_meshes(arm" in src, True)
        check("%s 不再裸吃 mesh_children(arm)" % nm, "mesh_children(arm)" not in src, True)

    # 第五轮：族职责登记表（bone/__init__.FAMILY）覆盖全部脚本且 kind 与源码一致
    from bone import FAMILY, CLI_KINDS
    root = Path(__file__).resolve().parent.parent
    files = sorted(x.stem[len("bone_"):] for x in (root / "bone").glob("bone_*.py"))
    check("FAMILY 覆盖全部 bone_*.py", sorted(FAMILY), files)
    kinds = {"lib", "gate", "verdict", "report", "edit", "render"}
    for k, v in FAMILY.items():
        check("FAMILY %s kind 合法" % k, v["kind"] in kinds, True)
        check("FAMILY %s 有 question" % k, bool(v.get("question")) and bool(v.get("layer")), True)
    for k, v in FAMILY.items():
        src = (root / "bone" / ("bone_%s.py" % k)).read_text(encoding="utf-8")
        if v["kind"] in CLI_KINDS:
            check("%s CLI 有 RESULT 出口" % k, "emit_rc(" in src, True)
        if v["kind"] == "gate":
            check("%s gate 支持 --strict" % k, '"strict"' in src, True)

    if FAIL:
        print("FAIL %d" % len(FAIL))
        for f in FAIL:
            print("  " + f)
        return 1
    print("OK bone_p0_pure 判据 %d 项" % 10)
    return 0


if __name__ == "__main__":
    sys.exit(main())