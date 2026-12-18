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


def test_mesh_edges():
    from core.mesh_scan import mesh_edges
    class Edges:
        def __len__(self): return 3
        def foreach_get(self, attr, buf):
            assert attr == "vertices"
            buf[:] = [0, 1, 1, 2, 2, 0]
    e = mesh_edges(SimpleNamespace(edges=Edges()))
    assert e.dtype.name == "int64" and e.shape == (3, 2) and e.tolist() == [[0, 1], [1, 2], [2, 0]]
    class Empty:
        def __len__(self): return 0
        def foreach_get(self, attr, buf): pass
    e0 = mesh_edges(SimpleNamespace(edges=Empty()))
    assert e0.shape == (0, 2) and e0.dtype.name == "int64"


def test_edge_adjacency():
    from core.mesh_scan import edge_adjacency
    E = [[0, 1], [1, 2]]
    assert edge_adjacency(E) == {0: [1], 1: [0, 2], 2: [1]}
    assert edge_adjacency(E, as_set=True) == {0: {1}, 1: {0, 2}, 2: {1}}
    assert edge_adjacency(E, n=3) == [[1], [0, 2], [1]]
    assert edge_adjacency(E, n=4) == [[1], [0, 2], [1], []]


def test_weighted_edge_adjacency():
    from core.mesh_scan import weighted_edge_adjacency
    E = [[0, 1], [1, 2]]
    W = [1.5, 2.0]
    assert weighted_edge_adjacency(E, W) == {0: [(1, 1.5)], 1: [(0, 1.5), (2, 2.0)], 2: [(1, 2.0)]}
    assert weighted_edge_adjacency(E, W, n=3) == [[(1, 1.5)], [(0, 1.5), (2, 2.0)], [(1, 2.0)]]


def test_weighted_dijkstra():
    from core.mesh_scan import dijkstra, weighted_edge_adjacency
    adj = weighted_edge_adjacency([[0, 1], [1, 2], [0, 2]], [1.0, 2.0, 5.0])
    d, par = dijkstra(adj, [0], 3)
    assert abs(d[0]) < 1e-12 and abs(d[1] - 1.0) < 1e-12 and abs(d[2] - 3.0) < 1e-12
    assert par[1] == 0 and par[2] == 1
    d2, par2 = dijkstra(adj, [0], 3, allowed={0, 1})
    assert abs(d2[1] - 1.0) < 1e-12 and d2[2] > 1e8 and par2[2] == -1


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


def test_setup_vertex_color_ortho():
    linked = []
    cam_obj = SimpleNamespace()
    scene = SimpleNamespace(
        collection=SimpleNamespace(objects=SimpleNamespace(link=lambda o: linked.append(o))),
        camera=None,
        render=SimpleNamespace(engine=None, resolution_x=0, resolution_y=0,
                               image_settings=SimpleNamespace(file_format=None)),
        display=SimpleNamespace(shading=SimpleNamespace(light=None, show_cavity=True)))
    fake_bpy = types.ModuleType("bpy")
    called = []
    fake_bpy.data = SimpleNamespace(
        cameras=SimpleNamespace(new=lambda n: SimpleNamespace(name=n, type=None, ortho_scale=0)),
        objects=SimpleNamespace(new=lambda n, d: cam_obj))
    old_bpy = sys.modules.get("bpy"); sys.modules["bpy"] = fake_bpy
    fake_mesh = types.ModuleType("mesh"); fake_mesh.__path__ = []
    fake_tint = types.ModuleType("mesh.mesh_tint")
    fake_tint.use_vertex_color = lambda sc, flat=False: called.append((sc, flat))
    old_mesh = sys.modules.get("mesh"); old_tint = sys.modules.get("mesh.mesh_tint")
    sys.modules["mesh"] = fake_mesh; sys.modules["mesh.mesh_tint"] = fake_tint
    try:
        from core.workbench import setup_vertex_color_ortho
        cam = setup_vertex_color_ortho(scene, 2.5, name="O")
        assert cam is cam_obj and linked == [cam_obj] and scene.camera is cam_obj
        assert scene.render.engine == "BLENDER_WORKBENCH"
        assert scene.display.shading.light == "STUDIO" and scene.display.shading.show_cavity is False
        assert (scene.render.resolution_x, scene.render.resolution_y) == (900, 900)
        assert scene.render.image_settings.file_format == "PNG"
        assert called == [(scene, True)]
        from core.workbench import ortho_views
        views = ortho_views()
        assert list(views) == ["front", "back", "left", "right"]
        assert views["front"][0] == (0.0, -3.0, 0.0)
        assert len(ortho_views(("front", "back", "left"))) == 3
    finally:
        for k, old in [("bpy", old_bpy), ("mesh", old_mesh), ("mesh.mesh_tint", old_tint)]:
            if old is None: sys.modules.pop(k, None)
            else: sys.modules[k] = old


def test_activate_only():
    from core.edit_select import activate_only
    calls = []
    class Obj:
        def __init__(self, name): self.name = name; self.selected = True
        def select_set(self, v): self.selected = v; calls.append((self.name, v))
    class _ObjList(list):
        active = None
    a, b, c = Obj("a"), Obj("b"), Obj("c")
    objs = _ObjList([a, b, c])
    vl = SimpleNamespace(objects=objs)
    fake_bpy = types.ModuleType("bpy")
    fake_bpy.context = SimpleNamespace(view_layer=vl)
    old = sys.modules.get("bpy"); sys.modules["bpy"] = fake_bpy
    try:
        activate_only(b)
        assert objs.active is b
        assert a.selected is False and b.selected is True and c.selected is False
        assert calls == [("a", False), ("b", True), ("c", False)]
    finally:
        if old is None: sys.modules.pop("bpy", None)
        else: sys.modules["bpy"] = old


if __name__ == "__main__":
    bad = 0
    for fn in [test_bm_face_islands, test_enter_edge_edit, test_setup_vertex_color_ortho, test_activate_only, test_mesh_edges, test_edge_adjacency, test_weighted_edge_adjacency, test_weighted_dijkstra]:
        try: fn(); print("  OK " + fn.__name__)
        except Exception as e: print("  FAIL %s: %s: %s" % (fn.__name__, type(e).__name__, e)); bad += 1
    print("mesh small 共享 %d 项%s" % (8, "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
