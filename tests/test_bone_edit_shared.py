# -*- coding: utf-8 -*-
"""core.bone_edit 共享实现（假 bpy 纯 Python 测）。"""
from __future__ import annotations
import sys, types
from pathlib import Path
from types import SimpleNamespace
HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


def test_edit_bone_heads():
    calls = []
    class Head:
        def __init__(self, x, y, z): self.x, self.y, self.z = x, y, z
        def copy(self): return Head(self.x, self.y, self.z)
    eb1 = SimpleNamespace(head=Head(1.0, 2.0, 3.0))
    eb2 = SimpleNamespace(head=Head(-1.0, 5.0, 6.0))
    arm = SimpleNamespace(data=SimpleNamespace(edit_bones={"A": eb1, "B": eb2}))
    fake_bpy = types.ModuleType("bpy")
    fake_bpy.context = SimpleNamespace(
        view_layer=SimpleNamespace(objects=SimpleNamespace(active=None), update=lambda: calls.append("update")))
    fake_bpy.ops = SimpleNamespace(object=SimpleNamespace(mode_set=lambda mode: calls.append(mode)))
    old = sys.modules.get("bpy"); sys.modules["bpy"] = fake_bpy
    try:
        from core.bone_edit import edit_bone_heads
        edit_bone_heads(arm, ("A", "B"), lambda h: (h.x, h.y + 10.0, 0.0))
        assert fake_bpy.context.view_layer.objects.active is arm
        assert calls == ["EDIT", "OBJECT", "update"]
        assert eb1.head == (1.0, 12.0, 0.0) and eb2.head == (-1.0, 15.0, 0.0)
    finally:
        if old is None: sys.modules.pop("bpy", None)
        else: sys.modules["bpy"] = old


if __name__ == "__main__":
    bad = 0
    for fn in [test_edit_bone_heads]:
        try: fn(); print("  OK " + fn.__name__)
        except Exception as e: print("  FAIL %s: %s: %s" % (fn.__name__, type(e).__name__, e)); bad += 1
    print("bone_edit 共享 %d 项%s" % (1, "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
