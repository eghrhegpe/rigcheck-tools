# -*- coding: utf-8 -*-
"""MeshScope 资产指纹：几何/拓扑/权重/骨架分项 + 合并 source_hash 的失效能力。"""
import copy
import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from core import mesh_scope as MS  # noqa: E402


class _Co:
    def __init__(self, x, y, z): self.x, self.y, self.z = x, y, z
    def __iter__(self): return iter((self.x, self.y, self.z))


class _Group:
    def __init__(self, group, weight): self.group, self.weight = group, weight


class _Vert:
    def __init__(self, co, groups):
        self.co = _Co(*co)
        self.groups = [_Group(g, w) for g, w in groups]


class _Edge:
    def __init__(self, a, b): self.vertices = (a, b)


class _Poly:
    def __init__(self, vs): self.vertices = tuple(vs)


class _Bone:
    def __init__(self, name, parent=None, head=(0, 0, 0), tail=(0, 0, 1)):
        self.name, self.parent = name, parent
        self.head_local, self.tail_local = _Co(*head), _Co(*tail)


class _Arm:
    def __init__(self, name, bones):
        self.name, self.type = name, "ARMATURE"
        self.data = type("D", (), {"bones": bones})()


class _Mod:
    def __init__(self, obj): self.type, self.object = "ARMATURE", obj


class _Mesh:
    def __init__(self, name, verts, arm, edges=(), polys=(), vgroups=("DEF-spine", "DEF-arm")):
        self.name, self.type = name, "MESH"
        self.matrix_world = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]
        self.data = type("D", (), {
            "vertices": [_Vert(co, gr) for co, gr in verts],
            "edges": [_Edge(*e) for e in edges],
            "polygons": [_Poly(p) for p in polys],
            "materials": [],
        })()
        self.vertex_groups = [type("VG", (), {"index": i, "name": n})()
                              for i, n in enumerate(vgroups)]
        self.modifiers = [_Mod(arm)]


def _fixture():
    root = _Bone("DEF-root", None)
    spine = _Bone("DEF-spine", root, (0, 0, 0.5), (0, 0, 0.8))
    arm = _Arm("RIG", [root, spine])
    verts = [((0, 0, 0.5), [(0, 1.0)]),
             ((0, 0.1, 0.5), [(1, 0.7), (0, 0.3)]),
             ((0, 0.2, 0.55), [(1, 1.0)])]
    mesh = _Mesh("body", verts, arm, edges=[(0, 1), (1, 2)], polys=[(0, 1, 2)])
    return arm, mesh


def test_fingerprint_components_present_and_cover_changes():
    arm, mesh = _fixture()
    base = MS.build_mesh_scope([arm, mesh], arm, mode=MS.MODE_ALL_BOUND)
    fp0 = base.to_dict()["fingerprint"]
    assert set(fp0) == {"scope_hash", "topology_hash", "geometry_hash",
                        "skeleton_hash", "weights_hash", "action_hash"}
    assert fp0["scope_hash"] == base.source_hash and len(base.source_hash) == 64

    # 改权重：weights_hash 与 source_hash 必须变，geometry/topology 不变
    arm2, mesh2 = _fixture()
    mesh2.data.vertices[1].groups[0].weight = 0.2
    mesh2.data.vertices[1].groups[1].weight = 0.8
    w = MS.build_mesh_scope([arm2, mesh2], arm2, mode=MS.MODE_ALL_BOUND)
    fp1 = w.to_dict()["fingerprint"]
    assert fp1["weights_hash"] != fp0["weights_hash"]
    assert fp1["geometry_hash"] == fp0["geometry_hash"]
    assert fp1["topology_hash"] == fp0["topology_hash"]
    assert w.source_hash != base.source_hash

    # 改拓扑：topology_hash 变化
    arm3, mesh3 = _fixture()
    mesh3.data.polygons = [_Poly((0, 1, 2)), _Poly((2, 1, 0))]
    t = MS.build_mesh_scope([arm3, mesh3], arm3, mode=MS.MODE_ALL_BOUND)
    assert t.fingerprint["topology_hash"] != fp0["topology_hash"]
    assert t.fingerprint["geometry_hash"] == fp0["geometry_hash"]

    # 改骨架：skeleton_hash 变化
    arm4, mesh4 = _fixture()
    arm4.data.bones[1].tail_local = _Co(0, 0, 0.9)
    mesh4.modifiers[0].object = arm4
    s = MS.build_mesh_scope([arm4, mesh4], arm4, mode=MS.MODE_ALL_BOUND)
    assert s.fingerprint["skeleton_hash"] != fp0["skeleton_hash"]


def test_fingerprint_order_independent():
    arm, mesh = _fixture()
    arm2, mesh2 = _fixture()
    arm2.data.bones = list(reversed(arm2.data.bones))
    mesh2.data.edges = list(reversed(mesh2.data.edges))
    mesh2.data.vertices[1].groups = list(reversed(mesh2.data.vertices[1].groups))
    a = MS.build_mesh_scope([arm, mesh], arm, mode=MS.MODE_ALL_BOUND)
    b = MS.build_mesh_scope([mesh2, arm2], arm2, mode=MS.MODE_ALL_BOUND)
    assert a.source_hash == b.source_hash
    assert a.fingerprint == b.fingerprint


def test_action_change_invalidates_hash():
    class _Co:
        def __init__(self, x, y): self.x, self.y = x, y
        def __iter__(self): return iter((self.x, self.y))
        def __getitem__(self, i): return (self.x, self.y)[i]

    class _KP:
        def __init__(self, x, y): self.co = _Co(x, y)

    class _FCU:
        def __init__(self, path, kps):
            self.data_path, self.array_index, self.keyframe_points = path, 0, kps

    class _Act:
        def __init__(self, name, fcus):
            self.name, self.frame_range, self.fcurves = name, (1.0, 20.0), fcus

    fake = types.ModuleType("bpy")
    fake.data = types.SimpleNamespace(actions=[
        _Act("walk", [_FCU("pose.bones[\"DEF-thigh.L\"].rotation_quaternion", [_KP(1.0, 0.1)])])])
    old = sys.modules.get("bpy")
    sys.modules["bpy"] = fake
    try:
        arm, mesh = _fixture()
        a = MS.build_mesh_scope([arm, mesh], arm, mode=MS.MODE_ALL_BOUND)
        assert a.fingerprint["action_hash"]
        # 改动作关键帧：action_hash 与 source_hash 必须失效，其余分项保持不变
        fake.data.actions[0].fcurves[0].keyframe_points[0].co = _Co(1.0, 0.2)
        arm2, mesh2 = _fixture()
        b = MS.build_mesh_scope([arm2, mesh2], arm2, mode=MS.MODE_ALL_BOUND)
        assert b.fingerprint["action_hash"] != a.fingerprint["action_hash"]
        assert b.source_hash != a.source_hash
        for k in ("topology_hash", "geometry_hash", "skeleton_hash", "weights_hash"):
            assert b.fingerprint[k] == a.fingerprint[k]
    finally:
        if old is None:
            sys.modules.pop("bpy", None)
        else:
            sys.modules["bpy"] = old


def test_layered_action_change_invalidates_hash():
    """Blender 5.2 Action 没有 action.fcurves；必须走 layers/strips/channelbags 取 fcurve。"""
    class _Co:
        def __init__(self, x, y): self.x, self.y = x, y
        def __iter__(self): return iter((self.x, self.y))
        def __getitem__(self, i): return (self.x, self.y)[i]

    class _KP:
        def __init__(self, x, y): self.co = _Co(x, y)

    class _FCU:
        def __init__(self, path, kps):
            self.data_path, self.array_index, self.keyframe_points = path, 0, kps

    class _CB:
        slot_handle = 7
        def __init__(self, fcus): self.fcurves = fcus

    class _Strip:
        type = "KEYFRAME"
        def __init__(self, fcus): self.channelbags = [_CB(fcus)]

    class _Layer:
        def __init__(self, fcus): self.name, self.strips = "layer0", [_Strip(fcus)]

    class _LayeredAct:
        def __init__(self, name, fcus):
            self.name, self.frame_range, self.layers = name, (1.0, 20.0), [_Layer(fcus)]
            # 故意不提供 .fcurves，模拟 Blender 5.2

    fake = types.ModuleType("bpy")
    fake.data = types.SimpleNamespace(actions=[
        _LayeredAct("walk", [_FCU("pose.bones[\"DEF-thigh.L\"].rotation_quaternion",
                                  [_KP(1.0, 0.1)])])])
    old = sys.modules.get("bpy")
    sys.modules["bpy"] = fake
    try:
        arm, mesh = _fixture()
        a = MS.build_mesh_scope([arm, mesh], arm, mode=MS.MODE_ALL_BOUND)
        assert a.fingerprint["action_hash"]
        fake.data.actions[0].layers[0].strips[0].channelbags[0].fcurves[0].keyframe_points[0].co = _Co(1.0, 0.3)
        arm2, mesh2 = _fixture()
        b = MS.build_mesh_scope([arm2, mesh2], arm2, mode=MS.MODE_ALL_BOUND)
        assert b.fingerprint["action_hash"] != a.fingerprint["action_hash"]
        assert b.source_hash != a.source_hash
    finally:
        if old is None:
            sys.modules.pop("bpy", None)
        else:
            sys.modules["bpy"] = old


CASES = [("分项指纹覆盖权重/拓扑/骨架变化", test_fingerprint_components_present_and_cover_changes),
         ("对象与内部列出顺序无关", test_fingerprint_order_independent),
         ("动作关键帧变化使 source_hash 失效（action_hash）", test_action_change_invalidates_hash),
         ("Blender5.2 分层 Action 关键帧变化使指纹失效", test_layered_action_change_invalidates_hash)]


def main():
    bad = 0
    for name, fn in CASES:
        try:
            fn(); print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e)); bad += 1
    print("资产指纹 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
