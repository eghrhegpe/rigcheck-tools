# -*- coding: utf-8 -*-
"""core.obj_import 共享实现（假 bpy 纯 Python 测）。"""
from __future__ import annotations
import sys, types
from pathlib import Path
from types import SimpleNamespace
HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


def test_import_obj_welded():
    calls = []
    mesh = SimpleNamespace(name="Body", selected=False)
    def select_set(v): mesh.selected = v
    mesh.select_set = select_set
    vl = SimpleNamespace(objects=SimpleNamespace(active=None))
    ctx = SimpleNamespace(selected_objects=[mesh], view_layer=vl)
    fake_bpy = types.ModuleType("bpy"); fake_bpy.context = ctx
    fake_bpy.ops = SimpleNamespace(
        wm=SimpleNamespace(read_factory_settings=lambda **kw: calls.append(("factory", kw)),
                           obj_import=lambda **kw: calls.append(("import", kw))),
        object=SimpleNamespace(
            select_all=lambda **kw: calls.append(("select_all", kw)),
            mode_set=lambda **kw: calls.append(("mode", kw))),
        mesh=SimpleNamespace(
            select_all=lambda **kw: calls.append(("msel", kw)),
            remove_doubles=lambda **kw: calls.append(("weld", kw)),
            normals_make_consistent=lambda **kw: calls.append(("normals", kw))))
    old = sys.modules.get("bpy"); sys.modules["bpy"] = fake_bpy
    try:
        from core.obj_import import import_obj_welded
        out = import_obj_welded("/in.obj", 1e-4, fix_normals=True)
        assert out is mesh and vl.objects.active is mesh and mesh.selected is True
        assert calls[0] == ("factory", {"use_empty": True})
        assert calls[1] == ("import", {"filepath": "/in.obj"})
        assert calls[2] == ("select_all", {"action": "DESELECT"})
        assert ("mode", {"mode": "EDIT"}) in calls and ("mode", {"mode": "OBJECT"}) in calls
        assert ("weld", {"threshold": 1e-4}) in calls
        assert ("normals", {"inside": False}) in calls
        calls.clear(); mesh.selected = False; vl.objects.active = None
        import_obj_welded("/b.obj", 2e-4)
        assert not any(c[0] == "normals" for c in calls)
    finally:
        if old is None: sys.modules.pop("bpy", None)
        else: sys.modules["bpy"] = old


CASES = [("空场景 OBJ 导入/焊接/法线", test_import_obj_welded)]
if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try: fn(); print("  OK " + name)
        except Exception as e: print("  FAIL %s: %s: %s" % (name, type(e).__name__, e)); bad += 1
    print("obj_import 共享 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
