# -*- coding: utf-8 -*-
"""pose_evidence_check.py — 校验姿态证据 JSON 的三层隔离契约（离线，不需要浏览器）。

    python3 tools/viewer/pose_evidence_check.py --in raw/pose_evidence_congyu.json
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from proc_io import parse_kv_argv
from core.evidence_version import version_issue
from core.pose_localization import validate_localization_row  # noqa: E402
from rigcheck_util import write_json  # noqa: E402


def validate(doc):
    problems = []
    if not isinstance(doc, dict):
        return ["document_not_object"]
    if doc.get("schema") != "pose_evidence_v1":
        problems.append("schema_mismatch")
    formal = doc.get("formal") or {}
    shadow = doc.get("shadow") or {}
    iso = doc.get("isolation") or {}
    if not isinstance(formal.get("verdict"), str) or not formal.get("verdict"):
        problems.append("formal_verdict_missing")
    if formal.get("is_formal_authority") is not True:
        problems.append("formal_not_marked_authority")
    if shadow.get("observation_only") is not True:
        problems.append("shadow_not_observation_only")
    if shadow.get("impact") != "observation_only_never_changes_formal_verdict_or_exit_code":
        problems.append("shadow_impact_text_missing")
    if iso.get("shadow_never_changes_formal_verdict") is not True:
        problems.append("isolation_flag_missing")
    asset = doc.get("asset") or {}
    version = asset.get("version") if isinstance(asset, dict) else None
    if version is not None:
        if not isinstance(version, dict):
            problems.append("asset_version_not_object")
        else:
            issue = version_issue(version)
            if issue == "source_file_missing":
                problems.append("asset_source_file_missing")
            elif issue == "source_kind_unknown":
                problems.append("asset_source_kind_unknown")
            elif issue in ("not_string", "bad_length", "non_hex", "uppercase_not_allowed"):
                problems.append("asset_source_sha256_invalid")
                problems.append("asset_source_sha256_" + issue)
            elif issue == "missing":
                problems.append("asset_source_sha256_missing")
    if doc.get("schema") == "pose_evidence_v1":
        if iso.get("formal_equal_when_shadow_on") is False:
            problems.append("formal_changed_when_shadow_on")
        if not isinstance(doc.get("localization"), list):
            problems.append("localization_not_list")
        if not isinstance(doc.get("shadow_localization"), list):
            problems.append("shadow_localization_not_list")
        for key in ("localization", "shadow_localization"):
            rows = doc.get(key)
            if isinstance(rows, list):
                for i, row in enumerate(rows):
                    issues = validate_localization_row(row)
                    for issue in issues:
                        problems.append("%s_target_invalid[%d]:%s" % (key, i, issue))
        if shadow.get("enabled"):
            for k in ("verdict_shadow", "mode", "extra_poses", "new_class_fail", "delta_p999"):
                if k not in shadow:
                    problems.append("shadow_field_missing:%s" % k)
        if shadow.get("verdict_shadow") and not shadow.get("enabled"):
            problems.append("shadow_verdict_without_enabled")
    return problems


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", required=True)
    ap.add_argument("--json", default="")
    a = ap.parse_args(argv if argv is not None else sys.argv[1:])
    with open(a.inp, encoding="utf-8") as f:
        doc = json.load(f)
    problems = validate(doc)
    rep = {"ok": not problems, "file": a.inp, "problems": problems,
           "formal": (doc.get("formal") or {}).get("verdict") if isinstance(doc, dict) else None,
           "shadow_enabled": bool((doc.get("shadow") or {}).get("enabled")) if isinstance(doc, dict) else False}
    if a.json:
        write_json(a.json, rep)
    print("POSE-EVIDENCE-CHECK %s %s" % ("OK" if rep["ok"] else "FAIL", "; ".join(problems) or "ok"))
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
