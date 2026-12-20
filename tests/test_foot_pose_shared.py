# -*- coding: utf-8 -*-
"""core.foot_pose 共享实现（假 bpy/mathutils 纯 Python 测）。"""
from __future__ import annotations
import sys, types
from pathlib import Path
from types import SimpleNamespace
HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


class _PB(dict):
    def __init__(self, name, ik=0.3):
        super().__init__({"IK_FK": ik}); self.name = name; self.matrix_basis = "old"


def test_foot_pose_helpers():
    from core.foot_pose import zero_thigh_parent_ik_fk, reset_pose_basis, pick_leg_mesh
    class _Bones(dict):
        def __iter__(self): return iter(self.values())
    bones = _Bones({"thigh_parent.L": _PB("thigh_parent.L", 0.4), "thigh_parent.R": _PB("thigh_parent.R", 0.6),
                    "other": _PB("other", 0.9)})
    arm = SimpleNamespace(pose=SimpleNamespace(bones=bones))
    par, stored = zero_thigh_parent_ik_fk(arm)
    assert par == ["thigh_parent.L", "thigh_parent.R"]
    assert stored == {"thigh_parent.L": 0.4, "thigh_parent.R": 0.6}
    assert bones["thigh_parent.L"]["IK_FK"] == 0.0 and bones["thigh_parent.R"]["IK_FK"] == 0.0
    assert bones["other"]["IK_FK"] == 0.9

    updates = []
    fake_bpy = types.ModuleType("bpy")
    fake_bpy.context = SimpleNamespace(view_layer=SimpleNamespace(update=lambda: updates.append(1)))
    fm = types.ModuleType("mathutils"); fm.Matrix = SimpleNamespace(Identity=lambda n: ("I", n))
    old_b, old_m = sys.modules.get("bpy"), sys.modules.get("mathutils")
    sys.modules["bpy"], sys.modules["mathutils"] = fake_bpy, fm
    try:
        reset_pose_basis(arm)
    finally:
        if old_b is None: sys.modules.pop("bpy", None)
        else: sys.modules["bpy"] = old_b
        if old_m is None: sys.modules.pop("mathutils", None)
        else: sys.modules["mathutils"] = old_m
    assert updates == [1]
    assert all(pb.matrix_basis == ("I", 4) for pb in bones.values())

    def mesh(name, groups, verts):
        vgs = [SimpleNamespace(index=i, name=n) for i, n in enumerate(groups)]
        vv = [SimpleNamespace(groups=[SimpleNamespace(group=g, weight=w) for g, w in vs]) for vs in verts]
        return SimpleNamespace(name=name, vertex_groups=vgs, data=SimpleNamespace(vertices=vv))
    m1 = mesh("m1", ["DEF-foot.L"], [[(0, 0.5)]])           # 1 个有效点
    m2 = mesh("m2", ["DEF-foot.L", "DEF-shin.L"], [[(0, 0.3)], [(1, 0.8)], [(0, 0.1)]])  # 2 个有效点
    m3 = mesh("m3", ["DEF-foot.R"], [[(0, 0.9)]])           # 无本侧组
    assert pick_leg_mesh([m1, m2, m3], "L") is m2
    assert pick_leg_mesh([m1], "R") is None
    assert pick_leg_mesh([m3], "R") is m3


def test_foot_contract_helpers():
    import numpy as np
    from core.foot_pose import (FOOT_IK_CANDS, FOOT_CHAIN_FAMS, FOOT_BONE_FAMS,
                                foot_region_vertices, region_diagonal_mm)
    assert FOOT_IK_CANDS == ("足ＩＫ", "foot_ik", "ik_foot")
    assert FOOT_CHAIN_FAMS == ("DEF-shin", "DEF-foot", "DEF-toe", "足", "足首", "つま先", "かかと")
    assert FOOT_BONE_FAMS == FOOT_CHAIN_FAMS + ("foot", "toe", "shin")
    from core.foot_pose import FOOT_GROUP_CANDS, side_candidates
    assert FOOT_GROUP_CANDS == ("足", "DEF-foot", "foot")
    assert side_candidates(FOOT_IK_CANDS, "L") == ("足ＩＫ.L", "foot_ik.L", "ik_foot.L")
    assert side_candidates(FOOT_GROUP_CANDS, "R") == ("足.R", "DEF-foot.R", "foot.R")
    vgs = [SimpleNamespace(name="DEF-foot.L"), SimpleNamespace(name="hand.R")]
    verts = [SimpleNamespace(groups=[SimpleNamespace(group=0, weight=0.2)]),
             SimpleNamespace(groups=[SimpleNamespace(group=0, weight=0.19)]),
             SimpleNamespace(groups=[SimpleNamespace(group=1, weight=0.9)])]
    mesh = SimpleNamespace(vertex_groups=vgs, data=SimpleNamespace(vertices=verts))
    assert foot_region_vertices(mesh, "DEF-foot.L") == [0]
    assert foot_region_vertices(mesh, "DEF-foot.L", min_weight=0.1) == [0, 1]
    rest_v = np.array([[0.0, 0.0, 0.0], [3.0, 4.0, 0.0], [9.0, 9.0, 9.0]])
    assert abs(region_diagonal_mm(rest_v, [0, 1]) - 5000.0) < 1e-9


def test_single_ik_reset_primitive():
    """唯一实现守卫：恢复姿态只走 core.foot_pose.reset_pose_basis，旧 riglib.reset_ik_fk_scalar 不得回潮。"""
    import core.foot_pose as fp
    assert hasattr(fp, "reset_pose_basis") and not hasattr(fp, "reset_pose")
    rig = (HERE / "riglib.py").read_text(encoding="utf-8")
    assert "def reset_ik_fk_scalar" not in rig
    bad = []
    skip = {".git", "__pycache__", "tests", "archive", "reports", "probes", "probe", "legacy", "papers", "b1probe"}
    for path in sorted(HERE.rglob("*.py")):
        rel = path.relative_to(HERE).as_posix()
        if set(rel.split("/")[:-1]) & skip or path.name.startswith("probe"):
            continue
        if "reset_ik_fk_scalar" in path.read_text(encoding="utf-8", errors="replace"):
            bad.append(rel)
    assert not bad, "旧 IK 复位入口仍在调用: %r" % bad[:8]


def test_no_inline_reset_pose_basis():
    """内联守卫：名为 reset_pose 的本地函数不得再自己遍历 pose.bones 清 matrix_basis。"""
    import ast, warnings
    bad = []
    skip = {".git", "__pycache__", "tests", "archive", "reports", "probes", "probe", "legacy", "papers", "b1probe"}
    for path in sorted(HERE.rglob("*.py")):
        rel = path.relative_to(HERE).as_posix()
        if set(rel.split("/")[:-1]) & skip or path.name.startswith("probe"):
            continue
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef) or node.name != "reset_pose":
                continue
            src = ast.unparse(node)
            if ("matrix_basis = Matrix.Identity(4)" in src and "pose.bones" in src
                    and "constraints" not in src):
                bad.append(f"{rel}:{node.lineno}")
    assert not bad, "reset_pose 内联姿态复位未收敛: %r" % bad[:8]


CASES = [("IK_FK 清零/姿态复位/选腿网格", test_foot_pose_helpers),
         ("足部语义常量/区域选择/包围盒对角线", test_foot_contract_helpers),
         ("IK 复位唯一实现守卫", test_single_ik_reset_primitive),
         ("reset_pose 内联守卫", test_no_inline_reset_pose_basis)]
if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try: fn(); print("  OK " + name)
        except Exception as e: print("  FAIL %s: %s: %s" % (name, type(e).__name__, e)); bad += 1
    print("foot_pose 共享 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
