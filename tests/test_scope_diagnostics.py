# -*- coding: utf-8 -*-
"""严格作用域：退化原因显式判词，不静默回退首个网格。"""
import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
if str(HERE / "tests") not in sys.path:
    sys.path.insert(0, str(HERE / "tests"))

from core import mesh_scope as MS  # noqa: E402
from test_mesh_scope import _Arm, _mesh  # noqa: E402


def _codes(sc, objs):
    return [i["code"] for i in MS.diagnose_scope(sc, objs)]


def test_diagnose_scope_codes():
    arm = _Arm("RIG", 2)
    bound = _mesh("body", 10, "DEF-spine.L", arm)
    sc = MS.build_mesh_scope([arm, bound], arm, mode=MS.MODE_ALL_BOUND)
    assert _codes(sc, [arm, bound]) == []

    empty = MS.build_mesh_scope([arm], arm, mode=MS.MODE_ALL_BOUND)
    assert _codes(empty, [arm]) == ["EMPTY_SCOPE"]

    loose = _mesh("body", 10, "DEF-spine.L", arm, mods=False)
    mesh_only = MS.build_mesh_scope([loose], None, mode=MS.MODE_ALL_BOUND)
    assert _codes(mesh_only, [loose]) == ["NO_BOUND_MESH"]

    legacy = _mesh("body", 10, "DEF-spine.L", arm, mods=False)
    sc_legacy = MS.build_mesh_scope([arm, legacy], arm, mode=MS.MODE_ALL_BOUND)
    assert _codes(sc_legacy, [arm, legacy]) == ["LEGACY_FALLBACK"]

    other = _Arm("OTHER", 2)
    hat = _mesh("hat", 5, "DEF-head", other)
    sc_multi = MS.build_mesh_scope([arm, bound, other, hat], None, mode=MS.MODE_ALL_BOUND)
    assert "AMBIGUOUS_RIG" in _codes(sc_multi, [arm, bound, other, hat])


def test_load_rig_scope_strict_raises_and_records():
    saved = sys.modules.get("bpy")
    if saved is None:
        sys.modules["bpy"] = types.ModuleType("bpy")
    try:
        from core import io as IO
        arm = _Arm("RIG", 2)
        unbound = _mesh("body", 10, "DEF-spine.L", arm, mods=False)
        old = IO._import_scene
        IO._import_scene = lambda path, **kw: [arm, unbound]
        try:
            sc, a = IO.load_rig_scope("x.glb")
            assert sc.meshes == [] and a is None
            assert sc.to_dict()["diagnostics"][0]["code"] == "LEGACY_FALLBACK"
            try:
                IO.load_rig_scope("x.glb", strict=True, allow_legacy_fallback=False)
                raise AssertionError("strict 模式应抛 LEGACY_FALLBACK")
            except MS.RigScopeError as e:
                assert e.code == "LEGACY_FALLBACK" and e.issues
            sc2, _ = IO.load_rig_scope("x.glb", strict=True, allow_legacy_fallback=True)
            assert sc2.meshes == []
        finally:
            IO._import_scene = old
    finally:
        if saved is None:
            sys.modules.pop("bpy", None)


CASES = [("四类作用域判词", test_diagnose_scope_codes),
         ("load_rig_scope strict 抛错并记录 diagnostics", test_load_rig_scope_strict_raises_and_records)]


def main():
    bad = 0
    for name, fn in CASES:
        try:
            fn(); print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e)); bad += 1
    print("严格作用域 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
