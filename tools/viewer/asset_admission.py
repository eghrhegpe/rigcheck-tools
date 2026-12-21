# -*- coding: utf-8 -*-
"""asset_admission.py — 正式资产入库前的来源完整性与证据身份预检（只读）。

  python3 tools/viewer/asset_admission.py \
      --asset-json /path/to/candidate/asset.json \
      --library-root /home/user/dev/AI-3d-model-library/rigcheck-dist \
      --evidence /path/to/pose_evidence_<id>.json \
      --defect /path/to/defect_<id>.json \
      --target-dir-name 战舰少女-独角兽 \
      --out admission.json

不写任何文件。检查候选 asset.json、源件实际字节、evidence 与 defect 是否形成同一身份：
  1. asset.json.files.blend / blend_sha 指向库内真实源件，SHA 为完整 64 位且与字节一致；
  2. 源件 SHA == evidence.source_sha256 == defect.src_sha256，文件名一致；
  3. evidence 合法性、正式判词权威性、shadow 仅观察声明、asset.json 内证据副本与证据文件一致；
  4. defect rev>=2、空间/MeshScope/单网格摘要/最终三角序摘要与逐定位行 target 绑定通过；
  5. 给出 ready_to_register 与缺失阻断项；不创建目录、不伪造资产身份。
"""
import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from proc_io import read_json_dict  # noqa: E402
from rigcheck_util import write_json  # noqa: E402
from tools.viewer import evidence_chain_audit as eca  # noqa: E402
from tools.viewer import evidence_sha_closure as esc  # noqa: E402
from tools.viewer import pose_evidence_check as pec  # noqa: E402
from tools.viewer.evidence_identity import (  # noqa: E402
    choose_registered_entry, registered_blend_entries, resolve_registered_source,
    source_tracked_in_git,
)


def admission_check(asset_json_path, library_root, evidence_path, defect_path, target_dir_name=""):
    asset_doc = read_json_dict(asset_json_path) if asset_json_path else {}
    ev = read_json_dict(evidence_path) if evidence_path else {}
    defect = read_json_dict(defect_path) if defect_path else {}
    asset = ev.get("asset") if isinstance(ev, dict) else {}
    ver = (asset or {}).get("version") or {}
    aid = str((asset or {}).get("id") or "")
    adir = str((asset or {}).get("dir") or "")
    ev_file = str(ver.get("source_file") or "")
    ev_sha = str(ver.get("source_sha256") or "").lower()
    entries = registered_blend_entries(asset_doc)
    chosen = choose_registered_entry(entries, ev_sha, ev_file)
    rel_blend = chosen.get("blend") if chosen else ""
    declared_sha = str(chosen.get("blend_sha") or "").lower() if chosen else ""
    source_path, inside_library = resolve_registered_source(rel_blend, library_root)
    actual_sha = esc.sha256_file_full(source_path) if source_path and os.path.isfile(source_path) else ""
    def_sha = str(defect.get("src_sha256") or "").lower() if isinstance(defect, dict) else ""

    asset_ev = eca.evidence_for_asset(asset_doc, aid) if aid else None
    ev_copy_compare = eca.compare_three(asset_ev, asset_ev, ev) if asset_ev else {
        "verdict": "UNKNOWN", "problems": ["asset_evidence_copy_missing"]}
    problems = list(pec.validate(ev)) if ev else ["evidence_missing"]
    rows_total = rows_target = rows_ok = 0
    row_problems = []
    if defect:
        rows_total, rows_target, rows_ok, row_problems = esc.defect_binding(ev, defect)
    else:
        row_problems = ["defect_missing"]
    formal = (ev.get("formal") or {}) if isinstance(ev, dict) else {}
    shadow = (ev.get("shadow") or {}) if isinstance(ev, dict) else {}
    iso = (ev.get("isolation") or {}) if isinstance(ev, dict) else {}

    checks = {
        "asset_json_present": bool(asset_doc),
        "target_dir_matches_evidence": bool(not target_dir_name or adir == target_dir_name),
        "asset_id_present": bool(aid),
        "source_blend_registered": bool(rel_blend),
        "source_sha_declared_full64": bool(esc.is_full_sha(declared_sha)),
        "source_path_inside_library": bool(inside_library),
        "source_file_exists": bool(source_path and os.path.isfile(source_path)),
        "source_actual_equals_declared": bool(actual_sha and declared_sha and actual_sha == declared_sha),
        "source_actual_equals_evidence": bool(actual_sha and ev_sha and actual_sha == ev_sha),
        "source_file_matches_evidence": bool(ev_file and source_path
                                             and os.path.basename(source_path) == ev_file),
        "evidence_valid": bool(ev and not pec.validate(ev)),
        "formal_verdict_authority": bool(formal.get("verdict") and formal.get("is_formal_authority") is True),
        "shadow_observation_only": bool(shadow.get("observation_only") is True),
        "shadow_never_changes_formal": bool(iso.get("shadow_never_changes_formal_verdict") is True),
        "asset_evidence_copy_consistent": ev_copy_compare.get("verdict") == "CONSISTENT",
        "defect_present": bool(defect),
        "defect_rev_ge_2": isinstance(defect.get("defect_rev"), int) and defect.get("defect_rev") >= 2,
        "defect_sha_full64_equals_evidence": bool(esc.is_full_sha(def_sha) and def_sha == ev_sha),
        "localization_target_coverage": bool(rows_total and rows_target == rows_total
                                             and rows_ok == rows_total),
    }
    blocking = [k for k, ok in checks.items() if not ok]
    blocking.extend("evidence:" + x for x in problems)
    blocking.extend("target:" + x for x in row_problems)
    ready = not blocking
    return {
        "tool": "asset_admission",
        "tool_rev": 1,
        "asset_id": aid,
        "asset_dir": adir,
        "target_dir_name": target_dir_name,
        "source_path": source_path,
        "source_sha256_actual": actual_sha,
        "evidence_path": os.path.abspath(evidence_path) if evidence_path else "",
        "defect_path": os.path.abspath(defect_path) if defect_path else "",
        "asset_json_path": os.path.abspath(asset_json_path) if asset_json_path else "",
        "source_tracked_in_library_git": source_tracked_in_git(library_root, source_path)
        if ready else None,
        "checks": checks,
        "blocking": blocking,
        "ready_to_register": ready,
        "next_steps": (_next_steps() if ready else [
            "补齐上述阻断项；在资产身份与交付归属确认前不得写入 rigcheck-dist 正式目录",
        ]),
    }


def _next_steps():
    return [
        "将候选 asset.json 与源件放入正式资产目录并 git add/commit",
        "运行 run.py status 重扫 reports/status.json",
        "运行 pose_evidence_register.py --apply 登记证据（dry-run 先行）",
        "运行 delivery_acceptance.py 复核 PASS/ PASS_WITH_KNOWN_LIMITS",
    ]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset-json", required=True)
    ap.add_argument("--library-root", required=True)
    ap.add_argument("--evidence", required=True)
    ap.add_argument("--defect", required=True)
    ap.add_argument("--target-dir-name", default="")
    ap.add_argument("--out", default="")
    a = ap.parse_args(argv)
    doc = admission_check(a.asset_json, a.library_root, a.evidence, a.defect, a.target_dir_name)
    if a.out:
        write_json(a.out, doc)
    print("ADMISSION asset=%s ready=%s blocking=%s"
          % (doc["asset_id"] or "-", doc["ready_to_register"],
             ",".join(doc["blocking"][:6]) or "none"))
    return 0 if doc["ready_to_register"] else 1


if __name__ == "__main__":
    sys.exit(main())
