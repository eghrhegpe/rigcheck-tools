# -*- coding: utf-8 -*-
"""core.scene_boot 场景选择/rest 快照共享实现（假 bpy 纯 Python 测）。"""
from __future__ import annotations
import ast
import os
import sys
import types
import warnings
from pathlib import Path
from types import SimpleNamespace
HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


def _mod(typ, obj=None):
    return SimpleNamespace(type=typ, object=obj)


def test_scene_boot_helpers():
    import numpy as np
    a1 = SimpleNamespace(type="ARMATURE", name="a1", data=SimpleNamespace(bones=[1, 2]))
    a2 = SimpleNamespace(type="ARMATURE", name="a2", data=SimpleNamespace(bones=[1] * 5))
    m1 = SimpleNamespace(type="MESH", name="m1", data=SimpleNamespace(vertices=[1, 2, 3]),
                         modifiers=[_mod("ARMATURE", a2)])
    m2 = SimpleNamespace(type="MESH", name="m2", data=SimpleNamespace(vertices=[0] * 10),
                         modifiers=[_mod("ARMATURE", a1)])
    m3 = SimpleNamespace(type="MESH", name="m3", data=SimpleNamespace(vertices=[0]),
                         modifiers=[])
    fake_bpy = types.ModuleType("bpy")
    fake_bpy.data = SimpleNamespace(objects=[a1, a2, m1, m2, m3])
    old = sys.modules.get("bpy")
    sys.modules["bpy"] = fake_bpy
    try:
        from core.scene_boot import pick_largest_armature, pick_largest_skinned_mesh, rig_mesh_rest
        assert pick_largest_armature() is a2
        assert pick_largest_skinned_mesh() is m2
        assert pick_largest_skinned_mesh(a2) is m1
        # rest 快照：平移矩阵下顶点世界坐标与骨矩阵透传
        M = np.eye(4); M[0, 3] = 10.0; M[1, 3] = -2.0
        mesh = SimpleNamespace(matrix_world=M,
                               data=SimpleNamespace(vertices=[SimpleNamespace(co=(1, 2, 3)),
                                                              SimpleNamespace(co=(4, 5, 6))]))
        BM = np.eye(4); BM[2, 3] = 7.0
        rig = SimpleNamespace(matrix_world=np.eye(4),
                              data=SimpleNamespace(bones=[SimpleNamespace(name="B", matrix_local=BM)]))
        rv, rm = rig_mesh_rest(rig, mesh)
        assert rv.shape == (2, 3) and rv.dtype == np.float64
        assert np.allclose(rv, [[11.0, 0.0, 3.0], [14.0, 3.0, 6.0]])
        assert np.allclose(rm["B"], BM)
        from core.scene_boot import blend_exists, rig_meshes
        assert blend_exists("/nonexistent/__no_such__.blend") is False
        m4 = SimpleNamespace(type="MESH", data=SimpleNamespace(vertices=[0]*20), parent=a2, modifiers=[])
        fake_bpy.data.objects.append(m4)
        assert rig_meshes(a2, include_parent=True) == [m1, m4]
        assert rig_meshes(a2) == [m1]
        # 无候选时的口径：默认仍抛 ValueError（与 max([]) 一致），传 default 才返回缺省
        saved = fake_bpy.data.objects
        fake_bpy.data.objects = [m1, m2, m3]
        try:
            pick_largest_armature()
            raise AssertionError("空骨架表应抛 ValueError")
        except ValueError:
            pass
        assert pick_largest_armature(default=None) is None
        fake_bpy.data.objects = [a1, a2]
        try:
            pick_largest_skinned_mesh()
            raise AssertionError("空网格表应抛 ValueError")
        except ValueError:
            pass
        assert pick_largest_skinned_mesh(default=None) is None
        fake_bpy.data.objects = saved
    finally:
        if old is None: sys.modules.pop("bpy", None)
        else: sys.modules["bpy"] = old


def test_open_rig_scene():
    from core.scene_boot import open_rig_scene
    calls = []
    class Obj:
        def __init__(self, typ, name, mods=None, nv=0, parent=None):
            self.type, self.name = typ, name
            self.modifiers = mods or []; self.parent = parent
            self.data = SimpleNamespace(bones=[0] * (2 if name == "a1" else 1),
                                        vertices=[0] * nv)
            self.hide_viewport = True
        def hide_set(self, v): calls.append((self.name, v))
    arm = Obj("ARMATURE", "a1")
    other = Obj("ARMATURE", "a2")
    m1 = Obj("MESH", "m1", [_mod("ARMATURE", arm)], 3)
    m2 = Obj("MESH", "m2", [], 2, parent=other)
    m3 = Obj("MESH", "m3", [], 2, parent=arm)
    fake_bpy = types.ModuleType("bpy")
    opened = []
    fake_bpy.ops = SimpleNamespace(wm=SimpleNamespace(open_mainfile=lambda **kw: opened.append(kw)))
    fake_bpy.data = SimpleNamespace(objects=[arm, other, m1, m2, m3])
    old = sys.modules.get("bpy"); sys.modules["bpy"] = fake_bpy
    try:
        got_arm, ms = open_rig_scene("/tmp/a.blend", include_parent=True, unhide=True)
        assert got_arm is arm and ms == [m1, m3]
        assert opened == [{"filepath": "/tmp/a.blend"}]
        assert calls == [(n, False) for n in ("a1", "a2", "m1", "m2", "m3")]
        assert all(not o.hide_viewport for o in fake_bpy.data.objects)
        got_arm2, ms2 = open_rig_scene("/tmp/b.blend", include_parent=False, unhide=False)
        assert got_arm2 is arm and ms2 == [m1]
    finally:
        if old is None: sys.modules.pop("bpy", None)
        else: sys.modules["bpy"] = old


def test_open_rig_pair():
    from core.scene_boot import open_rig_pair
    class Obj:
        def __init__(self, typ, name, mods=None, nv=0):
            self.type, self.name = typ, name
            self.modifiers = mods or []
            self.data = SimpleNamespace(bones=[0] * (2 if name == "a1" else 1), vertices=[0] * nv)
    a1, a2 = Obj("ARMATURE", "a1"), Obj("ARMATURE", "a2")
    m1 = Obj("MESH", "m1", [_mod("ARMATURE", a2)], 100)
    m2 = Obj("MESH", "m2", [], 49)
    m3 = Obj("MESH", "m3", [_mod("ARMATURE", a1)], 9)
    fake_bpy = types.ModuleType("bpy")
    opened = []
    fake_bpy.ops = SimpleNamespace(wm=SimpleNamespace(open_mainfile=lambda **kw: opened.append(kw)))
    fake_bpy.data = SimpleNamespace(objects=[a1, a2, m1, m2, m3])
    old = sys.modules.get("bpy"); sys.modules["bpy"] = fake_bpy
    try:
        arm, mesh = open_rig_pair("/tmp/c.blend")
        assert arm is a1 and mesh is m1
        assert opened == [{"filepath": "/tmp/c.blend"}]
    finally:
        if old is None: sys.modules.pop("bpy", None)
        else: sys.modules["bpy"] = old


SKIP_DIRS = {".git", "__pycache__", "archive", "probes", "probe", "reports", "tests",
             ".gate_cache", "node_modules", "legacy", "papers", "b1probe"}


def _is_arm_max(node):
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id == "max" and len(node.args) >= 1
            and isinstance(node.args[0], (ast.ListComp, ast.GeneratorExp))):
        return False
    comp = node.args[0]
    key = next((k.value for k in node.keywords if k.arg == "key"), None)
    if key is None or ".data.bones" not in ast.unparse(key) or not comp.generators:
        return False
    test_src = " ".join(ast.unparse(x) for x in comp.generators[0].ifs)
    return ("ARMATURE" in test_src and "MESH" not in test_src
            and "bpy.data.objects" in ast.unparse(comp.generators[0].iter))


def _is_mesh_max(node):
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id == "max" and len(node.args) >= 1
            and isinstance(node.args[0], (ast.ListComp, ast.GeneratorExp))):
        return False
    comp = node.args[0]
    key = next((k.value for k in node.keywords if k.arg == "key"), None)
    if key is None or ".data.vertices" not in ast.unparse(key) or not comp.generators:
        return False
    test_src = " ".join(ast.unparse(x) for x in comp.generators[0].ifs)
    return ("MESH" in test_src and "ARMATURE" in test_src and "modifiers" in test_src
            and "bpy.data.objects" in ast.unparse(comp.generators[0].iter))


def _is_unhide_loop(node):
    """`for o in bpy.data.objects: o.hide_set(False); o.hide_viewport = False` 的整段。"""
    if not (isinstance(node, ast.For) and isinstance(node.target, ast.Name)
            and isinstance(node.iter, ast.Attribute) and node.iter.attr == "objects"
            and "bpy.data.objects" in ast.unparse(node.iter)):
        return False
    if not node.body:
        return False
    hid = 0
    for st in node.body:
        src = ast.unparse(st)
        if src in (f"{node.target.id}.hide_set(False)", f"{node.target.id}.hide_viewport = False"):
            hid += 1
        else:
            return False
    return hid == 2


def _is_zero_thigh_ik_loop(node):
    """内联清零 thigh_parent.L/R 的 IK_FK（不带属性存在性检查）的循环。"""
    if not isinstance(node, ast.For):
        return False
    it = ast.unparse(node.iter)
    if "thigh_parent.L" not in it or "thigh_parent.R" not in it:
        return False
    src = "; ".join(ast.unparse(x) for x in node.body)
    if '"IK_FK" in' in src or "'IK_FK' in" in src:
        return False
    return "IK_FK" in src and ("= 0.0" in src or "= 0" in src)


def _scene_script_paths(root):
    """只遍历会参与检查的子树，保留原有路径排序和 probe 排除。"""
    paths = []
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        paths.extend(Path(base) / name for name in files
                     if name.endswith(".py") and not name.startswith("probe"))
    return sorted(paths)


def _inline_scene_sites(root):
    """一份当前源码快照，同时核对三个原语；不跨调用缓存。"""
    hits = {"largest": [], "unhide": [], "thigh_ik": []}
    for path in _scene_script_paths(root):
        rel = path.relative_to(root).as_posix()
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)
                tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        except (OSError, SyntaxError):
            continue
        from_shared_scene = rel == "core/scene_boot.py"
        from_shared_foot = rel == "core/foot_pose.py"
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and not from_shared_scene:
                if _is_arm_max(node) or _is_mesh_max(node):
                    hits["largest"].append(f"{rel}:{node.lineno}")
            elif isinstance(node, ast.For):
                if not from_shared_scene and _is_unhide_loop(node):
                    hits["unhide"].append(f"{rel}:{node.lineno}")
                if not from_shared_foot and _is_zero_thigh_ik_loop(node):
                    hits["thigh_ik"].append(f"{rel}:{node.lineno}")
    return hits


def test_inline_scene_predicates_detect_old_patterns():
    assert _is_arm_max(ast.parse(
        'max([o for o in bpy.data.objects if o.type == "ARMATURE"], key=lambda o: len(o.data.bones))',
        mode="eval").body)
    assert _is_mesh_max(ast.parse(
        'max([o for o in bpy.data.objects if o.type == "MESH" and any(m.type == "ARMATURE" '
        'for m in o.modifiers)], key=lambda o: len(o.data.vertices))', mode="eval").body)
    assert _is_unhide_loop(ast.parse(
        'for o in bpy.data.objects:\n o.hide_set(False)\n o.hide_viewport = False\n').body[0])
    assert _is_zero_thigh_ik_loop(ast.parse(
        'for n in ("thigh_parent.L", "thigh_parent.R"):\n if arm.pose.bones.get(n):\n'
        '  arm.pose.bones[n]["IK_FK"] = 0.0\n').body[0])


def test_no_inline_scene_patterns():
    hits = _inline_scene_sites(HERE)
    errors = [
        f"{label}内联未收敛: {hits[key][:8]!r}"
        for key, label in (("largest", "最大骨架/蒙皮网格选择"),
                           ("unhide", "全场景取消隐藏"), ("thigh_ik", "thigh_parent IK_FK 清零"))
        if hits[key]
    ]
    assert not errors, "\n".join(errors)


def test_inline_scene_scan_preserves_scope_and_rule_exceptions():
    import tempfile
    from unittest import mock

    src = (
        'a = max([o for o in bpy.data.objects if o.type == "ARMATURE"], key=lambda o: len(o.data.bones))\n'
        'for o in bpy.data.objects:\n o.hide_set(False)\n o.hide_viewport = False\n'
        'for n in ("thigh_parent.L", "thigh_parent.R"):\n arm.pose.bones[n]["IK_FK"] = 0.0\n'
    )
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        rels = ("tools/active.py", "core/scene_boot.py", "core/foot_pose.py",
                "tools/probe_ignored.py", "tools/archive/ignored.py")
        for rel in rels:
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(src, encoding="utf-8")
        with mock.patch.object(ast, "parse", wraps=ast.parse) as parse:
            hits = _inline_scene_sites(root)
        assert parse.call_count == 3, parse.call_count
        assert hits == {
            "largest": ["core/foot_pose.py:1", "tools/active.py:1"],
            "unhide": ["core/foot_pose.py:2", "tools/active.py:2"],
            "thigh_ik": ["core/scene_boot.py:5", "tools/active.py:5"],
        }, hits


CASES = [
    ("骨架/蒙皮网格最大者与 rest 快照", test_scene_boot_helpers),
    ("打开场景/网格列表/取消隐藏", test_open_rig_scene),
    ("最大骨架/网格配对", test_open_rig_pair),
    ("内联原语负控", test_inline_scene_predicates_detect_old_patterns),
    ("活跃脚本范围与原语例外", test_inline_scene_scan_preserves_scope_and_rule_exceptions),
    ("三个内联原语全树守卫", test_no_inline_scene_patterns),
]
if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try: fn(); print("  OK " + name)
        except Exception as e: print("  FAIL %s: %s: %s" % (name, type(e).__name__, e)); bad += 1
    print("scene_boot 共享 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
