# -*- coding: utf-8 -*-
"""core.bmesh_islands / edit_select / mesh_scan 小工具共享单测。"""
from __future__ import annotations
import sys, types
from pathlib import Path
from types import SimpleNamespace
HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


def test_bm_face_islands():
    from core.bmesh_islands import bm_face_islands
    def edge(a, b):
        return SimpleNamespace(link_faces=[])
    faces = [SimpleNamespace(index=i, edges=[]) for i in range(3)]
    e01 = edge(0, 1); e01.link_faces = [faces[0], faces[1]]
    e02 = edge(0, 2); e02.link_faces = [faces[0], faces[2]]
    faces[0].edges = [e01, e02]; faces[1].edges = [e01]; faces[2].edges = [e02]
    bm = SimpleNamespace(faces=faces)
    out = bm_face_islands(bm)
    assert len(out) == 1 and {f.index for f in out[0]} == {0, 1, 2}


def test_enter_edge_edit():
    calls = []
    mesh = SimpleNamespace(type="MESH", name="m", select_get=lambda: True,
                           select_set=lambda v: calls.append(("mesh_sel", v)))
    other = SimpleNamespace(type="MESH", name="o", select_get=lambda: True,
                            select_set=lambda v: calls.append(("other_sel", v)))
    fake_bpy = types.ModuleType("bpy")
    fake_bpy.data = SimpleNamespace(objects=[other, mesh])
    fake_bpy.context = SimpleNamespace(
        view_layer=SimpleNamespace(objects=SimpleNamespace(active=None)),
        tool_settings=SimpleNamespace(mesh_select_mode=None))
    fake_bpy.ops = SimpleNamespace(
        object=SimpleNamespace(mode_set=lambda mode: calls.append(("mode", mode))),
        mesh=SimpleNamespace(select_all=lambda action: calls.append(("all", action))))
    old = sys.modules.get("bpy"); sys.modules["bpy"] = fake_bpy
    try:
        from core.edit_select import enter_edge_edit
        enter_edge_edit(mesh)
        assert fake_bpy.context.view_layer.objects.active is mesh
        assert fake_bpy.context.tool_settings.mesh_select_mode == (False, True, False)
        assert ("other_sel", False) in calls and ("mesh_sel", True) in calls
        assert ("mode", "EDIT") in calls and ("all", "DESELECT") in calls
    finally:
        if old is None: sys.modules.pop("bpy", None)
        else: sys.modules["bpy"] = old


if __name__ == "__main__":
    bad = 0
    for fn in [test_bm_face_islands, test_enter_edge_edit]:
        try: fn(); print("  OK " + fn.__name__)
        except Exception as e: print("  FAIL %s: %s: %s" % (fn.__name__, type(e).__name__, e)); bad += 1
    print("mesh small 共享 %d 项%s" % (2, "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
