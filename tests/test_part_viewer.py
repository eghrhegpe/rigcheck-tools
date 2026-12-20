"""part_viewer 的载荷契约：三角→原始面、面→region、UNKNOWN 槽位、边界边。"""
import json
import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "tools" / "part"))
import part_manifest as PM  # noqa: E402
import part_viewer as VW  # noqa: E402
from rigcheck_util import load_obj_faces  # noqa: E402

OBJ = """# 两片四边面，上下各一片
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
"""


def _obj():
    d = tempfile.NamedTemporaryFile("w", suffix=".obj", delete=False, encoding="utf-8")
    d.write(OBJ)
    d.close()
    return d.name


def _rec(claimed):
    regions, unk = [], []
    for rid, sem, face in claimed:
        regions.append({"region_id": rid, "semantic": sem, "face_count": 1,
                        "shells": ["shell_0001"], "source_faces": PM.encode_runs([face]),
                        "evidence": {"review_status": "draft"}})
    f2r = {f for _, _, f in claimed}
    rest = [i for i in range(2) if i not in f2r]
    if rest:
        regions.append({"region_id": "region_unknown", "semantic": "unknown",
                        "face_count": len(rest), "shells": ["shell_0001"],
                        "source_faces": PM.encode_runs(rest),
                        "evidence": {"review_status": "draft"}})
    return {"asset": {"source_path": "x.obj"}, "regions": regions}


def _u16(b64):
    raw = __import__("base64").b64decode(b64)
    return list(struct.unpack("<%dH" % (len(raw) // 2), raw))


def _u32(b64):
    raw = __import__("base64").b64decode(b64)
    return list(struct.unpack("<%dI" % (len(raw) // 4), raw))


def test_tri_maps_back_to_its_source_face():
    o = _obj()
    p = VW.build_payload(o, _rec([("region_0001", "body_ring", 0)]))
    nv, _c, faces, _r, _q = load_obj_faces(o)
    T = _u32(p["T"])
    S = _u32(p["S"])
    assert len(T) % 3 == 0
    for t in range(len(T) // 3):
        src = set(v - 1 for v in faces[S[t]])
        tri = T[t * 3:t * 3 + 3]
        assert all(v in src for v in tri), (S[t], tri)
        assert len(set(tri)) == 3  # 不退化


def test_tri_source_is_monotonic_over_faces():
    o = _obj()
    p = VW.build_payload(o, _rec([("region_0001", "body_ring", 0), ("region_0002", "hem_trim", 1)]))
    S = _u32(p["S"])
    assert S == sorted(S), S


def test_region_table_length_and_unknown_slot():
    o = _obj()
    p = VW.build_payload(o, _rec([("region_0001", "body_ring", 0)]))
    nv, _c, faces, _r, _q = load_obj_faces(o)
    R = _u16(p["R"])
    assert len(R) == len(faces) == 2
    assert R[0] == 0 and R[1] == 0xffff, R           # 认领→索引，未认领→0xffff
    assert p["meta"]["unknown"] == 1
    assert p["meta"]["attributed"] == 1


def test_unknown_region_object_still_maps_to_ffff():
    o = _obj()
    p = VW.build_payload(o, _rec([]))
    R = _u16(p["R"])
    assert R == [0xffff, 0xffff], R
    assert p["meta"]["unknown"] == 2 and p["meta"]["attributed"] == 0
    assert any(r.get("unknown_slot") for r in p["meta"]["regions"])


def test_border_edges_sit_between_different_regions():
    o = _obj()
    p = VW.build_payload(o, _rec([("region_0001", "body_ring", 0), ("region_0002", "hem_trim", 1)]))
    B = _u32(p["B"])
    assert len(B) % 2 == 0
    # 两片四边面不共边 → 边界边 0；HUD 读数一致
    assert p["meta"]["border_edges"] == len(B) // 2 == 0


def test_html_is_single_file_and_substitutions_clean():
    o = _obj()
    p = VW.build_payload(o, _rec([("region_0001", "body_ring", 0)]))
    html = VW.render_html(p)
    assert "<script>" in html and "http://" not in html and "https://" not in html
    for tok in ("__META__", "__V__", "__T__", "__S__", "__R__", "__B__"):
        assert tok not in html
    assert json.loads(html.split("const META = ", 1)[1].split(";\n", 1)[0])["faces"] == 2
