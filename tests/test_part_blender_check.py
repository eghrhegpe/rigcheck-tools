"""P0-b 契约：Blender 面序核验的判据本身必须能被篡改打红（不做 Blender 也能跑）。"""
import json
import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "tools" / "part"))
import part_blender_check as BC  # noqa: E402
from rigcheck_util import load_obj_faces  # noqa: E402

OBJ = """# 两片四边面 + 一个三角形
v 0 0 0
v 10 0 0
v 10 10 0
v 0 10 0
v 0 0 10
v 10 0 10
v 10 10 10
v 0 10 10
f 1 2 3 4
f 5 6 7 8
f 1 2 6
"""


def _obj():
    d = tempfile.NamedTemporaryFile("w", suffix=".obj", delete=False, encoding="utf-8")
    d.write(OBJ)
    d.close()
    return d.name


def _fake_dump(obj, **over):
    """伪造一份「Blender 正常导入」的结果：与文件逐面一致。"""
    nv, (xs, ys, zs), faces, _r, _q = load_obj_faces(obj)
    h = __import__("hashlib").sha256()
    for x, y, z in zip(xs, ys, zs):
        h.update(struct.pack("<3f", x, y, z))
    d = {
        "file": obj, "blender": "5.2.5", "n_objects": 1, "nverts": nv,
        "npolys": len(faces), "verts_f32_sha": h.hexdigest()[:16],
        "bbox": [min(xs), min(ys), min(zs), max(xs), max(ys), max(zs)],
        "polys": [[v - 1 for v in f] for f in faces],
        "shells": {"count": 1, "weld_mm": 0.1, "merged_verts": nv, "top": [nv]},
    }
    d.update(over)
    return d


def _codes(checks):
    return {c["code"]: c["ok"] for c in checks}


def test_clean_dump_passes_every_check():
    o = _obj()
    man = {"components": [{"face_count": 3}]}
    got = _codes(BC.compare(o, _fake_dump(o), man, sample=3, seed=1))
    assert all(got.values()), got
    assert set(got) >= {"VERT_COUNT", "POLY_COUNT", "POLY_INDEX_BLENDER",
                        "POLY_INDEX_TEXT", "VERT_BITS", "BBOX", "SHELL_COUNT", "SAMPLE"}


def test_swapped_polygon_turns_poly_index_red():
    """核心反例：Blender 若把两面顺序换了，面号就整体错位，必须判红。"""
    o = _obj()
    d = _fake_dump(o)
    d["polys"][1], d["polys"][2] = d["polys"][2], d["polys"][1]
    got = _codes(BC.compare(o, d, None, sample=3, seed=1))
    assert got["POLY_INDEX_BLENDER"] is False
    assert got["POLY_INDEX_TEXT"] is True   # 文本/加载器没被动过


def test_triangulated_dump_turns_count_red():
    """Blender 若把四边面三角化，面数变多，POLY_COUNT 必须红。"""
    o = _obj()
    d = _fake_dump(o, npolys=4)
    got = _codes(BC.compare(o, d, None, sample=0))
    assert got["POLY_COUNT"] is False


def test_vertex_merge_turns_vert_count_red():
    o = _obj()
    d = _fake_dump(o, nverts=7)
    got = _codes(BC.compare(o, d, None, sample=0))
    assert got["VERT_COUNT"] is False


def test_vertex_bits_half_float_shift_turns_red():
    """坐标被写窄/量化（典型 float16 或 6 位小数截断）也要红。"""
    o = _obj()
    d = _fake_dump(o, verts_f32_sha="deadbeefdeadbeef")
    got = _codes(BC.compare(o, d, None, sample=0))
    assert got["VERT_BITS"] is False


def test_shell_count_mismatch_turns_red():
    o = _obj()
    man = {"components": [{"face_count": 3}, {"face_count": 1}]}
    got = _codes(BC.compare(o, _fake_dump(o), man, sample=0))
    assert got["SHELL_COUNT"] is False


def test_bbox_shift_turns_red():
    o = _obj()
    d = _fake_dump(o)
    d["bbox"][0] += 0.01     # 10 μm
    got = _codes(BC.compare(o, d, None, sample=0))
    assert got["BBOX"] is False


def test_sample_faces_are_deterministic():
    o = _obj()
    a = BC.compare(o, _fake_dump(o), None, sample=2, seed=7)
    b = BC.compare(o, _fake_dump(o), None, sample=2, seed=7)
    fa = [c for c in a if c["code"] == "SAMPLE"][0]["detail"]["faces"]
    fb = [c for c in b if c["code"] == "SAMPLE"][0]["detail"]["faces"]
    assert fa == fb and len(fa) == 2