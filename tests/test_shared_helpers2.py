# -*- coding: utf-8 -*-
"""ring_expand / region_patch / anim_tracks / weight.lbs_full / foot_pose 新共享实现单测。"""
from __future__ import annotations
import json, sys, tempfile, types
from pathlib import Path
from types import SimpleNamespace
import numpy as np
HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


def test_ring_ball():
    from core.ring_expand import ring_ball
    adj = {0: {1}, 1: {0, 2}, 2: {1, 3}, 3: {2}}
    assert ring_ball({0}, adj, 0) == {0}
    assert ring_ball({0}, adj, 2) == {0, 1, 2}
    assert ring_ball({0}, adj, 9) == {0, 1, 2, 3}


def test_load_patch_masks():
    from core.region_patch import load_patch_masks
    co = np.array([[0.1, 0.2, 0.3], [1.0, 1.0, 1.0]])
    assert load_patch_masks({}, co) == []
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump([{"name": "box", "box": [0, 0, 0, 0.5, 0.5, 0.5]}], f)
        path = f.name
    try:
        out = load_patch_masks({"patch": path}, co)
        assert len(out) == 1 and out[0][0]["name"] == "box"
        assert out[0][1].tolist() == [True, False]
    finally:
        Path(path).unlink()


def test_add_nla_tracks():
    from core.anim_tracks import add_nla_tracks
    made = []
    class Tracks:
        def new(self):
            t = SimpleNamespace(name=None, strips=None)
            t.strips = SimpleNamespace(new=lambda **kw: made.append(("strip", kw)) or SimpleNamespace())
            made.append(("track", t))
            return t
    arm = SimpleNamespace(animation_data=SimpleNamespace(nla_tracks=Tracks()))
    a1 = SimpleNamespace(name="A1"); a2 = SimpleNamespace(name="A2")
    add_nla_tracks(arm, ((a1, 120), (a2, 60)))
    tracks = [x[1] for x in made if x[0] == "track"]
    strips = [x[1] for x in made if x[0] == "strip"]
    assert [t.name for t in tracks] == ["A1", "A2"]
    assert strips[0]["start"] == 1 and strips[0]["action"] is a1
    assert len(strips) == 2


def test_lbs_full():
    from core.weight import lbs_full
    # 两个顶点，一个组；pose 平移 (1,2,3)，rest 单位；rest_v 0 → 结果即平移
    vgs = [SimpleNamespace(name="B")]
    v0 = SimpleNamespace(groups=[SimpleNamespace(group=0, weight=1.0)])
    me = SimpleNamespace(vertices=[v0])
    mesh = SimpleNamespace(data=me, vertex_groups=vgs)
    rest_m = {"B": np.eye(4)}
    pose_m = {"B": np.eye(4)}; pose_m["B"][:3, 3] = [1, 2, 3]
    out = lbs_full(mesh, [0], rest_m, pose_m, np.zeros((1, 3)))
    assert np.allclose(out, [[1.0, 2.0, 3.0]])


def test_foot_pose_helpers():
    from core.foot_pose import apply_split_foot_pose, restore_foot_pose
    calls = []
    class PB:
        def __init__(self): self.location = [0.0, 0.0, 0.0]
    bones = {"ik": PB(), "ik_o": PB()}
    rig = SimpleNamespace(pose=SimpleNamespace(bones=bones))
    apply_split_foot_pose(rig, "ik", "ik_o", "L", 1000.0, lambda: calls.append("s"))
    assert tuple(round(x, 6) for x in bones["ik"].location) == (0.0, 0.6, 0.15)
    assert tuple(round(x, 6) for x in bones["ik_o"].location) == (0.0, -0.6, 0.0)
    assert calls == ["s", "s"]
    restore_foot_pose(rig, "ik", "ik_o", [1, 0, 0], [0, 1, 0], lambda: calls.append("r"))
    assert bones["ik"].location == [1, 0, 0] and bones["ik_o"].location == [0, 1, 0]
    assert calls[-1] == "r"


def test_weight_count_helpers():
    from core.weight import weight_index_set, count_weighted
    vgs = [SimpleNamespace(name="A", index=0), SimpleNamespace(name="B", index=1),
           SimpleNamespace(name="C", index=2), SimpleNamespace(name="A", index=3)]
    ob = SimpleNamespace(vertex_groups=vgs)
    assert weight_index_set(ob, ("A", "B", "Z")) == {3, 1}
    me = SimpleNamespace(vertices=[
        SimpleNamespace(groups=[SimpleNamespace(group=3, weight=0.4), SimpleNamespace(group=1, weight=0.2)]),
        SimpleNamespace(groups=[SimpleNamespace(group=3, weight=0.6)]),
        SimpleNamespace(groups=[SimpleNamespace(group=2, weight=1.0)]),
    ])
    assert count_weighted(me, {3, 1}) == 2
    assert count_weighted(me, {3, 1}, threshold=0.7) == 0
    assert count_weighted(me, {2, 3, 1}) == 3
    assert count_weighted(me, set()) == 0


def test_best_weighted_mesh():
    from core.weight import best_weighted_mesh
    def mk(name, weights):
        vgs=[SimpleNamespace(name=n, index=i) for i,n in enumerate(weights)]
        me=SimpleNamespace(vertices=[SimpleNamespace(groups=[SimpleNamespace(group=i, weight=w)
                                                             for i,w in enumerate(weights.values())])])
        return SimpleNamespace(name=name, vertex_groups=vgs, data=me)
    a=mk("a", {"A": 0.0}); b=mk("b", {"A": 0.6, "B": 0.7}); c=mk("c", {"A": 0.9, "B": 0.5})
    best, n = best_weighted_mesh([a,b,c], ("A","B"))
    assert best.name == "b" and n == 1
    z=mk("z", {"Z": 1.0})
    best2, n2 = best_weighted_mesh([z], ("A",))
    assert best2 is None and n2 == -1


def test_vertex_weight_dict():
    from core.weight import vertex_weight_dict
    v = SimpleNamespace(groups=[SimpleNamespace(group=0, weight=0.1234),
                                SimpleNamespace(group=1, weight=0.0),
                                SimpleNamespace(group=2, weight=0.5)])
    groups = [SimpleNamespace(name="A"), SimpleNamespace(name="B"), SimpleNamespace(name="C")]
    assert vertex_weight_dict(v, groups) == {"A": 0.1234, "C": 0.5}
    assert vertex_weight_dict(v, {0: "A", 1: "B", 2: "C"}, 0.1, 2) == {"A": 0.12, "C": 0.5}
    assert vertex_weight_dict(v, {0: "A", 1: "B", 2: "C"}, 0.5) == {}


def test_ensure_group():
    from core.weight import ensure_group
    made = []
    class VGs:
        def __init__(self): self.existing = SimpleNamespace(name="A")
        def get(self, name): return self.existing if name == "A" else None
        def new(self, name):
            g = SimpleNamespace(name=name); made.append(name)
            return g
    vgs = VGs(); ob = SimpleNamespace(vertex_groups=vgs)
    assert ensure_group(ob, "A") is vgs.existing and made == []
    g = ensure_group(ob, "B")
    assert g.name == "B" and made == ["B"]


def test_build_kdtree_helper():
    import sys, types
    from core.geom import build_kdtree
    events = []
    class KD:
        def __init__(self, n): events.append(("init", n))
        def insert(self, p, i): events.append(("insert", tuple(p), i))
        def balance(self): events.append("balance")
    mod = types.ModuleType("mathutils"); sub = types.ModuleType("mathutils.kdtree")
    sub.KDTree = KD; mod.kdtree = sub
    old = sys.modules.get("mathutils"); old_sub = sys.modules.get("mathutils.kdtree")
    sys.modules["mathutils"] = mod; sys.modules["mathutils.kdtree"] = sub
    try:
        kd = build_kdtree((x for x in [(1, 2, 3), (4, 5, 6)]))
        assert isinstance(kd, KD)
        assert events == [("init", 2), ("insert", (1, 2, 3), 0), ("insert", (4, 5, 6), 1), "balance"]
    finally:
        if old is None: sys.modules.pop("mathutils", None)
        else: sys.modules["mathutils"] = old
        if old_sub is None: sys.modules.pop("mathutils.kdtree", None)
        else: sys.modules["mathutils.kdtree"] = old_sub


def test_group_maps():
    from core.weight import group_name_map, group_index_map
    ob = SimpleNamespace(vertex_groups=[
        SimpleNamespace(name="A", index=0), SimpleNamespace(name="B", index=1),
        SimpleNamespace(name="A", index=2)])
    assert group_name_map(ob) == {0: "A", 1: "B", 2: "A"}
    assert group_index_map(ob) == {"A": 2, "B": 1}


def test_smoothstep_array_and_range():
    import numpy as np
    from core.geom import smoothstep, smoothstep_array, smoothstep_range
    assert smoothstep(0.0) == 0.0 and smoothstep(1.0) == 1.0 and abs(smoothstep(0.5) - 0.5) < 1e-12
    assert np.allclose(smoothstep_array([-1.0, 0.0, 0.5, 1.0, 2.0]), [0.0, 0.0, 0.5, 1.0, 1.0])
    assert np.allclose(smoothstep_range(2.0, 4.0, [1.0, 2.0, 3.0, 4.0, 5.0]), [0.0, 0.0, 0.5, 1.0, 1.0])
    # a == b 不除零，退化为阶跃
    assert np.allclose(smoothstep_range(1.0, 1.0, [0.0, 1.0, 2.0]), [0.0, 0.0, 1.0])


def test_load_obj_tri():
    import tempfile
    from pathlib import Path as _P
    from core.mesh_io import load_obj_tri
    with tempfile.NamedTemporaryFile("w", suffix=".obj", delete=False, encoding="utf-8") as f:
        f.write("v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\n")
        f.write("f 1/1 2/2 3/3 4/4\n")
        path = f.name
    try:
        V, F = load_obj_tri(path)
        assert V.shape == (4, 3) and F.tolist() == [[0, 1, 2], [0, 2, 3]]
    finally:
        _P(path).unlink()


def test_write_json_newline():
    import tempfile
    from pathlib import Path as _P
    from proc_io import write_json
    with tempfile.TemporaryDirectory() as td:
        p = _P(td) / "x.json"
        write_json(p, {"a": 1}, indent=2, newline=True)
        raw = p.read_text(encoding="utf-8")
        assert raw.endswith("\n") and raw.startswith("{\n  \"a\"")
        write_json(p, {"a": 1}, indent=2)
        assert not p.read_text(encoding="utf-8").endswith("\n")


def test_count_welded_shells():
    import numpy as np
    from core.mesh_scan import count_welded_shells
    lab = np.array([0, 0, 0, 1, 1, 2, 2])
    sizes = [3, 2, 2]
    d = np.array([0.01, 0.3, 0.5, 0.0, 0.9, 0.4, 0.1])
    assert count_welded_shells(lab, sizes, d, min_vertices=2) == 2
    assert count_welded_shells(lab, sizes, d, min_vertices=3) == 1
    assert count_welded_shells(lab, sizes, d, min_vertices=4) == 0


def test_load_glb_largest_geometry():
    import sys as _s, types
    from core.mesh_io import load_glb_largest_geometry
    class G:
        def __init__(self, n): self.faces = [0] * n
    class Scene:
        geometry = {"a": G(2), "b": G(5), "c": G(1)}
    old = _s.modules.get("trimesh")
    _s.modules["trimesh"] = types.SimpleNamespace(load=lambda p, process=False: Scene())
    try:
        geo = load_glb_largest_geometry("x.glb")
        assert len(geo.faces) == 5
    finally:
        if old is None: _s.modules.pop("trimesh", None)
        else: _s.modules["trimesh"] = old


def test_write_json_sort_keys_and_default():
    import tempfile
    from pathlib import Path as _P
    from proc_io import write_json
    with tempfile.TemporaryDirectory() as td:
        p = _P(td) / "x.json"
        write_json(p, {"b": {1, 2}, "a": 1}, indent=1, sort_keys=True, default=str, newline=True)
        raw = p.read_text(encoding="utf-8")
        assert raw.index('"a"') < raw.index('"b"') and raw.endswith("\n")
        assert json.dumps(str({1, 2})) in raw


def test_write_json_ensure_ascii():
    import tempfile
    from pathlib import Path as _P
    from proc_io import write_json
    with tempfile.TemporaryDirectory() as td:
        p = _P(td) / "x.json"
        write_json(p, {"name": "裙摆"}, ensure_ascii=True)
        assert "\\u88d9" in p.read_text(encoding="utf-8")
        write_json(p, {"name": "裙摆"})
        assert "裙摆" in p.read_text(encoding="utf-8")


def test_eval_mesh_world_array():
    import numpy as np
    from core.eval import eval_mesh_world_array
    class _Verts:
        def __len__(self):
            return 2
        def foreach_get(self, attr, out):
            assert attr == "co"
            out[:] = [1.0, 2.0, 3.0, 0.0, 0.0, 0.0]
    class _Mesh:
        vertices = _Verts()
    M = [[1.0, 0.0, 0.0, 10.0], [0.0, 1.0, 0.0, 20.0], [0.0, 0.0, 1.0, 30.0]]
    got = eval_mesh_world_array(_Mesh(), M)
    assert got.shape == (2, 3) and got.dtype == np.float64
    assert np.allclose(got, [[11, 22, 33], [10, 20, 30]])


def test_glbchunk_encode_bytes_roundtrip():
    from tools.glb.glbchunk import encode_bytes, iter_chunks, CHUNK_JSON, CHUNK_BIN
    js = {"asset": {"version": "2.0"}, "name": "测试"}
    raw = encode_bytes(js, b"\x01\x02\x03", ensure_ascii=False, pad_bin=True)
    assert len(raw) % 4 == 0 and len(raw) >= 20
    chunks = list(iter_chunks(raw))
    assert [c[0] for c in chunks] == [CHUNK_JSON, CHUNK_BIN]
    assert json.loads(chunks[0][1].decode("utf-8")) == js
    assert chunks[0][1].endswith(b" " * ((-len(chunks[0][1])) % 4))
    assert chunks[1][1] == b"\x01\x02\x03\x00"
    raw_empty = encode_bytes({"a": 1}, b"", always_bin=True)
    assert [c[0] for c in iter_chunks(raw_empty)] == [CHUNK_JSON, CHUNK_BIN]


def test_riglib_world_co_clears_mesh():
    import numpy as np
    import riglib
    class _Verts:
        def __len__(self):
            return 2
        def foreach_get(self, attr, out):
            assert attr == "co"
            out[:] = [1.0, 2.0, 3.0, 0.0, 0.0, 0.0]
    class _Mesh:
        vertices = _Verts()
    class _Eval:
        calls = 0
        def to_mesh(self):
            return _Mesh()
        def to_mesh_clear(self):
            self.calls += 1
    class _Ob:
        matrix_world = [[1, 0, 0, 10], [0, 1, 0, 20], [0, 0, 1, 30], [0, 0, 0, 1]]
        ev = _Eval()
        def evaluated_get(self, dg):
            return self.ev
    ob = _Ob()
    got = riglib.world_co(ob, None)
    assert np.allclose(got, [[11, 22, 33], [10, 20, 30]])
    assert ob.ev.calls == 1


def test_glbchunk_read_stream_json():
    import io
    from tools.glb.glbchunk import (encode_bytes, read_stream_json, GlbStreamError,
                          CHUNK_JSON, CHUNK_BIN, MAGIC)
    raw = encode_bytes({"asset": {"version": "2.0"}, "skins": [{"name": "A"}]},
                       b"\x01\x02\x03\x04", ensure_ascii=False)
    f = io.BytesIO(raw)
    doc, ver, total = read_stream_json(f)
    assert doc["skins"][0]["name"] == "A" and ver == 2 and total == len(raw)
    assert f.tell() == 12 + 8 + (len(raw) - 12 - 8 - 8 - 4)
    for bad, code in (
        (b"NOPE" + raw[4:], "bad_magic"),
        (raw[:12] + (8).to_bytes(4, "little") + CHUNK_BIN.to_bytes(4, "little") + b"0000" + b"\x00" * 8,
         "first_chunk_not_json"),
        (raw[:12], "short_chunk_header"),
        (b"glTF", "short_header"),
    ):
        try:
            read_stream_json(io.BytesIO(bad))
            assert False
        except GlbStreamError as e:
            assert e.code == code, (e.code, code)
    try:
        read_stream_json(io.BytesIO(raw), max_json_bytes=8)
        assert False
    except GlbStreamError as e:
        assert e.code == "json_too_large"
    small = encode_bytes({"a": 1})
    cut = small[:-4]
    try:
        read_stream_json(io.BytesIO(cut))
        assert False
    except GlbStreamError as e:
        assert e.code == "truncated_json"


if __name__ == "__main__":
    bad = 0
    for fn in [test_ring_ball, test_load_patch_masks, test_add_nla_tracks, test_lbs_full, test_foot_pose_helpers, test_weight_count_helpers, test_vertex_weight_dict, test_group_maps, test_ensure_group, test_best_weighted_mesh, test_build_kdtree_helper, test_smoothstep_array_and_range, test_load_obj_tri, test_write_json_newline, test_count_welded_shells, test_load_glb_largest_geometry, test_write_json_sort_keys_and_default, test_write_json_ensure_ascii, test_eval_mesh_world_array, test_glbchunk_encode_bytes_roundtrip, test_riglib_world_co_clears_mesh, test_glbchunk_read_stream_json]:
        try: fn(); print("  OK " + fn.__name__)
        except Exception as e: print("  FAIL %s: %s: %s" % (fn.__name__, type(e).__name__, e)); bad += 1
    print("shared helpers2 %d 项%s" % (len([test_ring_ball, test_load_patch_masks, test_add_nla_tracks, test_lbs_full, test_foot_pose_helpers, test_weight_count_helpers, test_vertex_weight_dict, test_group_maps, test_ensure_group, test_best_weighted_mesh, test_build_kdtree_helper, test_smoothstep_array_and_range, test_load_obj_tri, test_write_json_newline, test_count_welded_shells, test_load_glb_largest_geometry, test_write_json_sort_keys_and_default, test_write_json_ensure_ascii, test_eval_mesh_world_array, test_glbchunk_encode_bytes_roundtrip, test_riglib_world_co_clears_mesh, test_glbchunk_read_stream_json]), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
