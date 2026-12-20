# AI生成
"""O-01…O-06：Override 的六条硬校验（用户 12-15 冻结）

O-01 拾取忠实性（数据级）：`part_viewer` 的 tri→原始面号映射必须逐三角对得上原始面表。
     屏幕点击的 ray_cast 对照另由 Blender 脚本做（见 reports/part/overrides/蕾娜_pick_parity.json）。
O-02 加减选可逆：A 加 B 再减 B，面集与 hash 精确回到 A。
O-03 跨视角重放：同一 Override 在六个视角下重放出完全相同的三角集合。
O-04 SHA 失效：源 OBJ SHA 变化 → 拒绝，并给出 OVERRIDE_SHA_MISMATCH。
O-05 面号越界：负数或 ≥ face_count → 整份拒绝。
O-06 确定性序列化：操作顺序不同、集合相同 → 规范化 JSON 与 hash 相同。
"""
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "tools" / "part"))

import part_override as OV  # noqa: E402

from rigcheck_util import default_asset_root

OBJ = default_asset_root() / Path("千恋万花-蕾娜/当地服饰/"  # noqa: cwd-relative
           "生成源（混元3d-3.0）/蕾娜-混元v1.obj")
SHA = "0" * 64


def ov_of(ids, sha=SHA):
    return OV.build(sha, "crease25-min60", ids, evidence=["unit"])


def test_o02_add_remove_reversible():
    a = ov_of([5, 1, 9, 3])
    b = OV.add(a, [7, 11])
    back = OV.remove(b, [7, 11])
    assert OV.final_faces(back) == OV.final_faces(a)
    assert OV.hash_of(back) == OV.hash_of(a)


def test_o03_replay_same_across_six_views():
    tris_src = [0, 1, 1, 2, 3, 3, 9]
    ov = ov_of([1, 3])
    views = ["+X", "-X", "+Z", "-Z", "+Y", "-Y"]
    got = [tuple(OV.replay(tris_src, ov, camera=v)) for v in views]
    assert len(set(got)) == 1 and got[0] == (1, 2, 4, 5)


def test_o04_sha_mismatch_rejected():
    ov = ov_of([1, 2])
    assert OV.validate(ov, source_sha256="f" * 64) == ["OVERRIDE_SHA_MISMATCH"]
    assert OV.validate(ov, source_sha256=SHA) == []


def test_o05_out_of_range_rejects_whole():
    ov = ov_of([0, 3, 999999])
    errs = OV.validate(ov, face_count=59854)
    assert any(e.startswith("OVERRIDE_FACE_OUT_OF_RANGE") for e in errs)
    neg = ov_of([-1])
    assert any("OUT_OF_RANGE" in e for e in OV.validate(neg, face_count=59854))


def test_o06_deterministic_serialization():
    ids = list(range(100))
    random.Random(7).shuffle(ids)
    a, b = ov_of(ids), ov_of(sorted(ids, reverse=True))
    assert OV.norm_json(a) == OV.norm_json(b)
    assert OV.hash_of(a) == OV.hash_of(b)
    assert OV.norm_json(OV.add(ov_of([]), ids)) == OV.norm_json(a)


def test_o07_excluded_conflict_rejected():
    ov = ov_of([1, 2, 3])
    ov["excluded_face_ids"] = [2]
    assert "OVERRIDE_EXCLUDED_CONFLICT" in OV.validate(ov)


def test_o01_pick_faithful_to_source_faces():
    """O-01 数据级：payload 的每个三角都必须是其 `S[t]` 原始面的顶点子集（面号不漂移）。"""
    import part_viewer as PV
    from rigcheck_util import load_obj_faces
    rec = json.loads((Path(__file__).resolve().parents[1] / "reports/part/"
                          "reconciled/蕾娜_当地服饰_v3.json").read_text(encoding="utf-8"))
    payload = PV.build_payload(str(OBJ), rec)
    import base64
    import struct
    raw_v = base64.b64decode(payload["V"])
    vv = struct.unpack("<%df" % (len(raw_v) // 4), raw_v)
    raw_t = base64.b64decode(payload["T"])
    tt = struct.unpack("<%dI" % (len(raw_t) // 4), raw_t)
    raw_s = base64.b64decode(payload["S"])
    ss = struct.unpack("<%dI" % (len(raw_s) // 4), raw_s)
    _nv, (xs, ys, zs), faces, _remap, _nq = load_obj_faces(str(OBJ))
    coords = [(x, y, z) for x, y, z in zip(xs, ys, zs)]
    assert payload["meta"]["sha256"]
    picks = random.Random(3).sample(range(len(ss)), 200)
    for t in picks:
        fi = ss[t]
        tri = {tuple(round(c, 6) for c in coords[tt[t * 3 + k]]) for k in range(3)}
        face = {tuple(round(c, 6) for c in coords[i - 1]) for i in faces[fi]}
        assert tri <= face, f"tri {t} 的顶点不属于面 {fi}"
    # 点击空处必须清空：模板里存在显式清空分支（不是留着上次面号）
    assert "此处没有面" in PV._TEMPLATE

def O_08_candidate_source_is_not_boundary_method():
    """boundary_method 不许出现 symmetry_missing_candidate（12-15 裁决：两个维度）。"""
    ov = OV.build(source_sha256="a"*64, candidate_version="v", ids=[1, 2],
                  method="symmetry_missing_candidate", evidence=[])
    errs = OV.validate(ov, face_count=10, source_sha256="a"*64)
    assert "OVERRIDE_METHOD_UNKNOWN" in errs, errs
    assert OV.METHODS == ("manual_face_selection",)


def O_09_candidate_source_must_be_pending():
    """带 candidate_source 的 override 只能 pending；候选集本身用 validate_candidate。"""
    base = dict(source_sha256="b"*64, candidate_version="v", selected_face_ids=[1, 2],
                candidate_source="symmetry_missing_candidate")
    assert OV.validate_candidate(base, face_count=10, source_sha256="b"*64) == []
    bad = dict(base, boundary_confidence="checked")
    assert "OVERRIDE_CANDIDATE_MUST_BE_PENDING" in OV.validate_candidate(bad, face_count=10)
    unknown = dict(base, candidate_source="手工挑的")
    assert "OVERRIDE_CANDIDATE_SOURCE_UNKNOWN" in OV.validate_candidate(unknown, face_count=10)


def O_10_candidate_set_needs_no_boundary_method():
    """候选集不带 boundary_method 也能过校验；面号越界 / sha 不符仍然拦。"""
    cand = dict(source_sha256="c"*64, candidate_version="v", selected_face_ids=[3, 1],
                candidate_source="symmetry_missing_candidate")
    assert "boundary_method" not in cand
    assert OV.validate_candidate(cand, face_count=5, source_sha256="c"*64) == []
    assert "OVERRIDE_FACE_OUT_OF_RANGE" in OV.validate_candidate(dict(cand, selected_face_ids=[9]), face_count=5)
    assert "OVERRIDE_SHA_MISMATCH" in OV.validate_candidate(cand, face_count=5, source_sha256="d"*64)
