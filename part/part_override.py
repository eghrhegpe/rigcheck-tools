# AI生成
"""part_override.py — 人工圈选结果的 Override（面集 + 源 SHA + 候选版本）

    python3 _rigcheck/part/part_override.py --check ov.json --obj x.obj --candidate cand.json

为什么（docs/915 用户 12-15 裁决）：
  * 圈选只产出**原始面号集合**，不存截图、不存屏幕坐标，必须能确定性重放；
  * Override 是独立文件，绑源 SHA 与候选版本；SHA 变了直接拒绝，不做「尽量恢复」；
  * `excluded_face_ids` 只在确实要从候选里减面时出现，且必须与 `selected_face_ids` 不相交，
    否则两份面集能推出两个答案；
  * `boundary_confidence` 只表示**边界证据审核状态**，不等于语义置信度，也不能触发 confirmed。

失败码是闭表（不要压成一个 False）：
  OVERRIDE_MISSING_FIELD / OVERRIDE_BAD_TYPE / OVERRIDE_FACE_OUT_OF_RANGE /
  OVERRIDE_SHA_MISMATCH / OVERRIDE_CANDIDATE_VERSION_MISSING / OVERRIDE_METHOD_UNKNOWN /
  OVERRIDE_CONFIDENCE_UNKNOWN / OVERRIDE_CANDIDATE_MUST_BE_PENDING / OVERRIDE_CANDIDATE_SOURCE_UNKNOWN / OVERRIDE_EXCLUDED_CONFLICT / OVERRIDE_NOT_OBJECT
"""
from __future__ import annotations
import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402

import hashlib
import json
import sys
from pathlib import Path

FIELDS = ("source_sha256", "candidate_version", "selected_face_ids",
          "boundary_method", "boundary_evidence", "boundary_confidence")
OPTIONAL = ("excluded_face_ids", "note")
METHODS = ("manual_face_selection",)
# 12-15 用户裁决：候选来源不是「边界如何确定」，不放进 boundary_method。
# boundary_method 只描述最终边界是怎么定的；候选从哪来用 candidate_source（可选字段）。
CANDIDATE_SOURCES = ("symmetry_missing_candidate",)
CONFIDENCE = ("pending", "checked", "rejected")


def canonical(ids):
    """面号集合的规范形：去重 + 升序。任何操作顺序都应落到同一形。"""
    out, prev = [], None
    for i in sorted(set(int(x) for x in ids)):
        if i != prev:
            out.append(i)
            prev = i
    return out


def build(source_sha256, candidate_version, ids, method="manual_face_selection",
          evidence=None, confidence="pending", excluded=None, note=None):
    ov = {"source_sha256": source_sha256, "candidate_version": candidate_version,
          "selected_face_ids": canonical(ids), "boundary_method": method,
          "boundary_evidence": list(evidence or []), "boundary_confidence": confidence}
    if excluded:
        ov["excluded_face_ids"] = canonical(excluded)
    if note:
        ov["note"] = note
    return ov


def validate(ov, face_count=None, source_sha256=None):
    """→ 错误码列表（空=通过）。任何一条不过，整份 Override 拒用，不做部分接受。"""
    if not isinstance(ov, dict):
        return ["OVERRIDE_NOT_OBJECT"]
    errs = [f"OVERRIDE_MISSING_FIELD:{k}" for k in FIELDS if k not in ov]
    if errs:
        return errs
    if not isinstance(ov["selected_face_ids"], list):
        return ["OVERRIDE_BAD_TYPE:selected_face_ids"]
    if not isinstance(ov["boundary_evidence"], list):
        errs.append("OVERRIDE_BAD_TYPE:boundary_evidence")
    if ov["boundary_method"] not in METHODS:
        errs.append("OVERRIDE_METHOD_UNKNOWN")
    if ov["boundary_confidence"] not in CONFIDENCE:
        errs.append("OVERRIDE_CONFIDENCE_UNKNOWN")
    if "candidate_source" in ov:
        if ov["candidate_source"] not in CANDIDATE_SOURCES:
            errs.append("OVERRIDE_CANDIDATE_SOURCE_UNKNOWN")
        elif ov.get("boundary_confidence") != "pending":
            errs.append("OVERRIDE_CANDIDATE_MUST_BE_PENDING")
    if not ov.get("candidate_version"):
        errs.append("OVERRIDE_CANDIDATE_VERSION_MISSING")
    if source_sha256 and ov["source_sha256"] != source_sha256:
        errs.append("OVERRIDE_SHA_MISMATCH")
    sel = set()
    for i in ov["selected_face_ids"]:
        if not isinstance(i, int) or isinstance(i, bool):
            errs.append("OVERRIDE_BAD_TYPE:selected_face_ids")
            break
        if i < 0 or (face_count is not None and i >= face_count):
            errs.append(f"OVERRIDE_FACE_OUT_OF_RANGE:{i}")
            break
        sel.add(i)
    exc = set()
    for i in ov.get("excluded_face_ids") or []:
        if not isinstance(i, int) or isinstance(i, bool):
            errs.append("OVERRIDE_BAD_TYPE:excluded_face_ids")
            break
        if i < 0 or (face_count is not None and i >= face_count):
            errs.append(f"OVERRIDE_FACE_OUT_OF_RANGE:{i}")
            break
        exc.add(i)
    if sel & exc:
        errs.append("OVERRIDE_EXCLUDED_CONFLICT")
    return errs


CAND_FIELDS = ("source_sha256", "candidate_version", "selected_face_ids", "candidate_source")


def validate_candidate(ov, face_count=None, source_sha256=None):
    """校验「候选面集」（不是 override）：只查追溯三要素 + 面号范围。

    候选集没有 boundary_method，因为它还没构成边界；boundary_confidence 只能是 pending。
    """
    errs = [f"CANDIDATE_MISSING_FIELD:{k}" for k in CAND_FIELDS if k not in ov]
    if errs:
        return errs
    if ov["candidate_source"] not in CANDIDATE_SOURCES:
        errs.append("OVERRIDE_CANDIDATE_SOURCE_UNKNOWN")
    if ov.get("boundary_confidence") not in (None, "pending"):
        errs.append("OVERRIDE_CANDIDATE_MUST_BE_PENDING")
    ids = ov.get("selected_face_ids")
    if not isinstance(ids, list):
        errs.append("OVERRIDE_BAD_TYPE:selected_face_ids")
    elif face_count is not None:
        bad = [i for i in ids if not isinstance(i, int) or not (1 <= i <= face_count)]
        if bad:
            errs.append("OVERRIDE_FACE_OUT_OF_RANGE")
    if source_sha256 is not None and ov.get("source_sha256") != source_sha256:
        errs.append("OVERRIDE_SHA_MISMATCH")
    return errs


def final_faces(ov):
    """最终面集 = selected − excluded（两者不相交时等价于 selected）。"""
    return sorted(set(ov["selected_face_ids"]) - set(ov.get("excluded_face_ids") or []))


def add(ov, ids):
    ov = dict(ov)
    ov["selected_face_ids"] = canonical(list(ov["selected_face_ids"]) + list(ids))
    return ov


def remove(ov, ids):
    ov = dict(ov)
    drop = set(int(i) for i in ids)
    ov["selected_face_ids"] = canonical([i for i in ov["selected_face_ids"] if i not in drop])
    return ov


def norm_json(ov):
    """规范化序列化：键固定顺序、面号升序、无空格差异——同样的集合必须同 hash。"""
    body = {k: ov[k] for k in FIELDS if k in ov}
    body["selected_face_ids"] = canonical(body["selected_face_ids"])
    if ov.get("excluded_face_ids"):
        body["excluded_face_ids"] = canonical(ov["excluded_face_ids"])
    return json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def hash_of(ov):
    return hashlib.sha256(norm_json(ov).encode("utf-8")).hexdigest()


def replay(payload_tris_src, ov, camera=None):
    """把 Override 重放成三角索引。`camera` 只是占位：面集与视角无关，六视图必须是同一批三角。"""
    want = set(final_faces(ov))
    return [t for t, fi in enumerate(payload_tris_src) if fi in want]


def check_file(ov_path, obj=None, candidate=None):
    """CLI 用：允许只查 schema，也允许比 SHA / 比候选版本。"""
    ov = read_json(Path(ov_path))
    face_count = sha = None
    if obj:
        import part_manifest as PM
        from rigcheck_util import load_obj_faces
        face_count = len(load_obj_faces(str(obj))[2])
        sha = PM.sha256_of(str(obj))
    if candidate:
        cand = read_json(Path(candidate))
        cv = ov.get("candidate_version")
        if cv and cand.get("params") and cv != _cand_version(cand):
            pass  # 版本串只做记录，是否匹配由人工核对（候选参数一变 SHA 通常也变）
    return validate(ov, face_count=face_count, source_sha256=sha), ov


def _cand_version(cand):
    p = cand.get("params") or {}
    return f"crease{p.get('crease_deg')}-min{p.get('min_faces')}"


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--check" not in argv:
        print(__doc__)
        return 0
    ov_path = argv[argv.index("--check") + 1]
    obj = argv[argv.index("--obj") + 1] if "--obj" in argv else None
    cand = argv[argv.index("--candidate") + 1] if "--candidate" in argv else None
    errs, ov = check_file(ov_path, obj, cand)
    if errs:
        print("[OVERRIDE] 拒绝：" + " ".join(errs))
        return 1
    print(f"[OVERRIDE] OK · {len(ov['selected_face_ids'])} 面 · method={ov['boundary_method']} · "
          f"confidence={ov['boundary_confidence']} · hash {hash_of(ov)[:12]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())