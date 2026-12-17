# -*- coding: utf-8 -*-
"""core.vrm_spring 共享实现（假 bpy/addon_utils 纯 Python 测）。"""
from __future__ import annotations
import sys, types
from pathlib import Path
from types import SimpleNamespace
HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


def test_vrm_spring_helpers():
    calls = []
    c1 = SimpleNamespace(name="coll_a", uuid="u1")
    c2 = SimpleNamespace(name="coll_b", uuid="u2")
    refs = [SimpleNamespace(name="coll_a", collider_uuid="old"),
            SimpleNamespace(name="coll_b", collider_uuid="u2"),
            SimpleNamespace(name="gone", collider_uuid="zz")]
    group = SimpleNamespace(colliders=refs)
    sb = SimpleNamespace(colliders=[c1, c2], collider_groups=[group])
    arm = SimpleNamespace(type="ARMATURE", data=SimpleNamespace(
        vrm_addon_extension=SimpleNamespace(spring_bone1=sb)))
    fake_bpy = types.ModuleType("bpy")
    fake_bpy.data = SimpleNamespace(objects=[SimpleNamespace(type="MESH"), arm])
    fake_bpy.ops = SimpleNamespace(
        wm=SimpleNamespace(open_mainfile=lambda filepath: calls.append(("open", filepath)),
                           save_as_mainfile=lambda filepath: calls.append(("save", filepath))))
    fake_addon = types.ModuleType("addon_utils")
    fake_addon.enable = lambda *a, **kw: calls.append(("enable", a, kw))
    old_a, old_u = sys.modules.get("bpy"), sys.modules.get("addon_utils")
    sys.modules["bpy"], sys.modules["addon_utils"] = fake_bpy, fake_addon
    try:
        from core.vrm_spring import enable_vrm_addon, spring_bone1, relink_collider_uuids
        enable_vrm_addon()
        assert calls[-1] == ("enable", ("bl_ext.user_default.vrm",),
                             {"default_set": True, "persistent": True})
        assert spring_bone1() is sb
        calls.clear()
        relink_collider_uuids("/tmp/x.blend")
        assert calls[0] == ("open", "/tmp/x.blend") and calls[-1] == ("save", "/tmp/x.blend")
        assert refs[0].collider_uuid == "u1" and refs[1].collider_uuid == "u2"
        assert refs[2].collider_uuid == "zz"
    finally:
        if old_a is None: sys.modules.pop("bpy", None)
        else: sys.modules["bpy"] = old_a
        if old_u is None: sys.modules.pop("addon_utils", None)
        else: sys.modules["addon_utils"] = old_u


CASES = [("VRM 插件启用/spring_bone1/uuid 回填", test_vrm_spring_helpers)]
if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try: fn(); print("  OK " + name)
        except Exception as e: print("  FAIL %s: %s: %s" % (name, type(e).__name__, e)); bad += 1
    print("vrm_spring 共享 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
