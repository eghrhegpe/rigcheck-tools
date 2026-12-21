# -*- coding: utf-8 -*-
"""evidence_sha_closure.py — 资产/源件/几何/证据/缺陷报告的完整 SHA256 身份闭环审计。

  python3 tools/viewer/evidence_sha_closure.py \
      --manifest raw/asset_manifest.json \
      --evidence-dir raw/evidence_all \
      --reports-root /home/user/dev/rigcheck-reports \
      --library-root /home/user/dev/AI-3d-model-library/rigcheck-dist \
      --out closure.json

只读审计，不改文件：
  1. 源件实际 SHA256 == evidence.source_sha256 == defect.src_sha256（三者均完整 64 位）；
  2. 缺陷报告 source 文件名 / 坐标空间 / MeshScope / 单网格摘要 / 最终三角序摘要与定位 target 一致；
  3. 逐资产输出统一 identity_graph，不再把各层哈希当作彼此无关字段；
  4. 逐资产输出 registration_readiness，未正式登记资产只报告真实缺口，不伪造资产身份。
"""
import argparse
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from core.pose_localization import validate_target  # noqa: E402
from paths_hash import sha256_file  # noqa: E402
from proc_io import read_json_dict  # noqa: E402
from rigcheck_util import write_json  # noqa: E402

FULL_SHA_RE = re.compile(r"^[0-9a-f]{64}$")


def is_full_sha(value):
    return isinstance(value, str) and bool(FULL_SHA_RE.match(value))


def resolve_source_path(source, library_root, manifest_path=""):
    """按 defect.source 相对库仓根解析源件路径；再退回 manifest 记录路径。"""
    library_root = os.path.abspath(library_root) if library_root else ""
    repo_root = os.path.dirname(library_root) if library_root else ""
    cands = []
    if isinstance(source, str) and source:
        if os.path.isabs(source):
            cands.append(source)
        else:
            if repo_root:
                cands.append(os.path.join(repo_root, source))
            if library_root:
                cands.append(os.path.join(library_root, source))
                head = os.path.basename(library_root) + "/"
                if source.startswith(head):
                    cands.append(os.path.join(library_root, source[len(head):]))
    if manifest_path:
        cands.append(manifest_path)
    for p in cands:
        if os.path.isfile(p):
            return os.path.abspath(p), True
    return (os.path.abspath(cands[0]) if cands else ""), False


def defect_binding(evidence, defect):
    """逐定位行核对 Viewer 同版绑定关键项；返回 (rows_total, rows_with_target, binding_ok, problems)。"""
    loc = evidence.get("localization") if isinstance(evidence, dict) else None
    if not isinstance(loc, list):
        return 0, 0, 0, ["evidence_localization_missing"]
    problems = []
    with_target = 0
    ok_rows = 0
    for i, row in enumerate(loc):
        target = row.get("target") if isinstance(row, dict) else None
        if not isinstance(target, dict):
            problems.append("row[%d]:target_missing" % i)
            continue
        with_target += 1
        row_problems = []
        mid = target.get("mesh_id")
        if target.get("space") != defect.get("space") or not target.get("space"):
            row_problems.append("space_mismatch")
        if not isinstance(target.get("mesh_scope_source_hash"), str) or not target.get("mesh_scope_source_hash"):
            row_problems.append("target_mesh_scope_source_hash_missing")
        elif target.get("mesh_scope_source_hash") != defect.get("mesh_scope_source_hash"):
            row_problems.append("mesh_scope_source_hash_mismatch")
        if not isinstance(target.get("mesh_source_hash"), str) or not target.get("mesh_source_hash"):
            row_problems.append("target_mesh_source_hash_missing")
        elif (defect.get("mesh_source_hashes") or {}).get(mid) != target.get("mesh_source_hash"):
            row_problems.append("mesh_source_hash_mismatch")
        if not isinstance(target.get("face_order_hash"), str) or not target.get("face_order_hash"):
            row_problems.append("target_face_order_hash_missing")
        elif (defect.get("mesh_face_order_hashes") or {}).get(mid) != target.get("face_order_hash"):
            row_problems.append("face_order_hash_mismatch")
        ms = {
            "source_hash": defect.get("mesh_scope_source_hash") or "",
            "mesh_source_hashes": defect.get("mesh_source_hashes") or {},
            "face_order_hashes": defect.get("mesh_face_order_hashes") or {},
        }
        # defect 报告不存 gate 的 mesh_part 归属表；结构/边界/哈希由 validate_target 核验，
        # mesh_part 本身由证据侧契约校验（pose_evidence_check），此处不拿空 parts 误判。
        target_for_bounds = dict(target)
        target_for_bounds.pop("mesh_part", None)
        for issue in validate_target(target_for_bounds, defect=defect, mesh_scope=ms):
            row_problems.append("contract:" + issue)
        if not row_problems:
            ok_rows += 1
        else:
            problems.extend("row[%d]:%s" % (i, x) for x in sorted(set(row_problems)))
    return len(loc), with_target, ok_rows, problems


def _closure_context(manifest_row, evidence, reports_root, library_root):
    """收集单资产闭环审计所需的清单、证据、报告与源件事实。"""
    row = manifest_row or {}
    aid = row.get("asset_id") or ""
    asset = (evidence or {}).get("asset") or {}
    ver = asset.get("version") or {}
    adir = asset.get("dir") or row.get("dir") or ""
    defect_path = os.path.join(reports_root, "defect", adir, "defect_%s.json" % aid)
    defect = read_json_dict(defect_path) or {}
    source_path, source_exists = resolve_source_path(
        defect.get("source") or row.get("path") or "", library_root, row.get("path") or "")
    if defect:
        bind = defect_binding(evidence, defect)
    else:
        bind = (0, 0, 0, ["defect_missing"])
    return {
        "aid": aid,
        "adir": adir,
        "label": asset.get("label") or row.get("label") or "",
        "evidence": evidence,
        "ver": ver,
        "ev_sha": str(ver.get("source_sha256") or "").lower(),
        "ev_file": str(ver.get("source_file") or ""),
        "defect_path": defect_path,
        "defect": defect,
        "def_sha": str(defect.get("src_sha256") or "").lower(),
        "source_path": source_path,
        "source_exists": source_exists,
        "actual_sha": sha256_file(source_path) if source_exists else "",
        "rows_total": bind[0], "rows_target": bind[1], "rows_ok": bind[2], "row_problems": bind[3],
        "library_root": library_root,
    }


def _closure_checks(ctx):
    """按固定顺序计算闭环 9 项检查、失败项与 same_report_ready。"""
    defect = ctx["defect"]
    ev_sha = ctx["ev_sha"]
    def_sha = ctx["def_sha"]
    source_path = ctx["source_path"]
    source_exists = ctx["source_exists"]
    checks = {
        "evidence_sha256_full": bool(FULL_SHA_RE.match(ev_sha)),
        "source_file_exists": source_exists,
        "source_sha256_matches_evidence": bool(source_exists and ev_sha and ctx["actual_sha"] == ev_sha),
        "defect_present": bool(defect),
        "defect_sha256_full": bool(FULL_SHA_RE.match(def_sha)),
        "defect_sha256_matches_evidence": bool(def_sha and ev_sha and def_sha == ev_sha),
        "source_file_matches_evidence": bool(
            ctx["ev_file"] and os.path.basename(str(defect.get("source") or source_path)) == ctx["ev_file"]),
        "defect_rev_ge_2": isinstance(defect.get("defect_rev"), int) and defect.get("defect_rev") >= 2,
        "all_rows_target_bound": bool(ctx["rows_total"]) and ctx["rows_target"] == ctx["rows_total"]
        and ctx["rows_ok"] == ctx["rows_total"],
    }
    failures = [k for k, ok in checks.items() if not ok] + ctx["row_problems"]
    return checks, failures, not failures


def _identity_graph(ctx):
    """生成统一身份图：资产→源件→几何→证据→报告→定位。"""
    evidence = ctx["evidence"]
    defect = ctx["defect"]
    ver = ctx["ver"]
    return {
        "asset": {"id": ctx["aid"], "dir": ctx["adir"], "label": ctx["label"]},
        "source": {"file": ctx["ev_file"], "path": ctx["source_path"], "sha256": ctx["actual_sha"]},
        "geometry": {
            "geo_hash": ver.get("geo_hash") or "",
            "mesh_scope_source_hash": defect.get("mesh_scope_source_hash") or "",
            "mesh_source_hashes": defect.get("mesh_source_hashes") or {},
            "mesh_face_order_hashes": defect.get("mesh_face_order_hashes") or {},
        },
        "evidence": {
            "schema": (evidence or {}).get("schema") or "",
            "source_sha256": ctx["ev_sha"],
            "formal_verdict": ((evidence or {}).get("formal") or {}).get("verdict") or "",
        },
        "report": {
            "path": ctx["defect_path"],
            "src_sha256": ctx["def_sha"],
            "defect_rev": defect.get("defect_rev"),
            "space": defect.get("space") or "",
            "pose_count": len(defect.get("poses") or []),
        },
        "localization": {"rows": ctx["rows_total"], "with_target": ctx["rows_target"],
                         "binding_ok": ctx["rows_ok"]},
    }


def _registration_readiness(ctx, checks):
    """只报告正式登记缺口，不在这里创建任何资产目录或登记文件。"""
    adir = ctx["adir"]
    evidence = ctx["evidence"] or {}
    asset_json = os.path.join(ctx["library_root"], adir, "asset.json") if adir else ""
    asset_registered = bool(asset_json and os.path.isfile(asset_json))
    evidence_complete = bool(evidence.get("schema") == "pose_evidence_v1"
                             and (evidence.get("formal") or {}).get("verdict")
                             and (evidence.get("shadow") or {}).get("observation_only") is True
                             and isinstance(evidence.get("localization"), list))
    source_exists = ctx["source_exists"]
    source_bound = bool(source_exists and checks["source_sha256_matches_evidence"])
    blocking = []
    if not asset_registered:
        blocking.append("asset_identity_unconfirmed")
        blocking.append("asset_dir_unregistered")
    if not source_exists:
        blocking.append("source_file_missing")
    elif not checks["source_sha256_matches_evidence"]:
        blocking.append("source_sha256_mismatch")
    if not evidence_complete:
        blocking.append("evidence_incomplete")
    return {
        "asset_registered": asset_registered,
        "evidence_complete": evidence_complete,
        "source_integrity_ok": source_bound,
        "ready_for_registration_after_identity_confirmed": bool(evidence_complete and source_bound),
        "blocking_reasons": blocking,
    }


def audit_asset(manifest_row, evidence, reports_root, library_root):
    ctx = _closure_context(manifest_row, evidence, reports_root, library_root)
    checks, failures, same_report_ready = _closure_checks(ctx)
    return {
        "asset_id": ctx["aid"], "asset_dir": ctx["adir"], "label": ctx["label"],
        "evidence_path": "", "defect_path": ctx["defect_path"], "source_path": ctx["source_path"],
        "evidence_source_sha256": ctx["ev_sha"], "defect_src_sha256": ctx["def_sha"],
        "source_sha256_actual": ctx["actual_sha"],
        "defect_rev": ctx["defect"].get("defect_rev"),
        "checks": checks, "failures": failures,
        "same_report_ready": same_report_ready,
        "target_rows": ctx["rows_total"], "target_bound_rows": ctx["rows_ok"],
        "identity_graph": _identity_graph(ctx),
        "registration_readiness": _registration_readiness(ctx, checks),
    }

def audit(manifest, evidence_dir, reports_root, library_root):
    assets = manifest.get("assets") or []
    rows = []
    for a in assets:
        aid = a.get("asset_id") or ""
        evp = os.path.join(evidence_dir, "pose_evidence_%s.json" % aid) if evidence_dir else ""
        ev = (read_json_dict(evp) or None) if evp and os.path.isfile(evp) else None
        row = audit_asset(a, ev, reports_root, library_root)
        row["evidence_path"] = evp
        if ev is None:
            row["failures"] = ["evidence_missing"] + row["failures"]
            row["same_report_ready"] = False
        rows.append(row)
    keys = ("evidence_sha256_full", "source_file_exists", "source_sha256_matches_evidence",
            "defect_present", "defect_sha256_full", "defect_sha256_matches_evidence",
            "source_file_matches_evidence", "defect_rev_ge_2", "all_rows_target_bound")
    summary = {
        "assets": len(rows),
        "same_report_ready": sum(1 for r in rows if r["same_report_ready"]),
        "not_ready": sum(1 for r in rows if not r["same_report_ready"]),
        "failures": {k: sum(1 for r in rows if not r["checks"].get(k)) for k in keys},
        "registration_ready_after_identity_confirmed": sum(
            1 for r in rows
            if r["registration_readiness"]["ready_for_registration_after_identity_confirmed"]),
        "asset_registered": sum(1 for r in rows if r["registration_readiness"]["asset_registered"]),
        "unknown_unregistered": sum(1 for r in rows if not r["registration_readiness"]["asset_registered"]),
    }
    return {"tool": "evidence_sha_closure", "tool_rev": 1, "summary": summary, "rows": rows}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--evidence-dir", required=True)
    ap.add_argument("--reports-root", required=True)
    ap.add_argument("--library-root", required=True)
    ap.add_argument("--out", default="")
    a = ap.parse_args(argv)
    manifest = read_json_dict(a.manifest) or {}
    doc = audit(manifest, a.evidence_dir, a.reports_root, a.library_root)
    if a.out:
        write_json(a.out, doc)
    s = doc["summary"]
    print("SHA-CLOSURE assets=%d ready=%d not_ready=%d registered=%d unknown=%d"
          % (s["assets"], s["same_report_ready"], s["not_ready"],
             s["asset_registered"], s["unknown_unregistered"]))
    return 0 if s["not_ready"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
