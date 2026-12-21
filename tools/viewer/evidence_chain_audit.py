# -*- coding: utf-8 -*-
"""evidence_chain_audit.py — 真实资产姿态证据覆盖与三层读数一致性审计。

  python3 tools/viewer/evidence_chain_audit.py \
      --manifest raw/asset_manifest.json --evidence-dir raw/evidence --out audit.json

只读审计，不改资产：
  1. 覆盖：资产清单里骨架族/角色/证据状态（missing / partial / complete）；
  2. 一致性：asset.json / status.json / Viewer model 输入证据的判词、影子、定位是否一致；
     缺失证据必须是 unknown/missing，不能当作 OK。
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from core.evidence_version import version_issue, version_kind  # noqa: E402
from rigcheck_util import write_json  # noqa: E402


def classify_pose_evidence(ev):
    """返回 (state, reasons)。missing=无证据；partial=有但层不全/不可渲染；complete=三层完整。"""
    if not isinstance(ev, dict) or not ev:
        return "missing", ["no_pose_evidence"]
    reasons = []
    if ev.get("schema") != "pose_evidence_v1":
        return "missing", ["schema_mismatch"]
    formal = ev.get("formal") or {}
    if not isinstance(formal, dict) or not formal.get("verdict"):
        return "partial", ["formal_verdict_missing"]
    if formal.get("is_formal_authority") is not True:
        reasons.append("formal_not_authority")
    asset = ev.get("asset") or {}
    if not asset.get("id"):
        reasons.append("asset_id_missing")
    issue = version_issue(asset.get("version"))
    if issue:
        reasons.append("source_version_" + issue)
    shadow = ev.get("shadow")
    if not isinstance(shadow, dict) or shadow.get("observation_only") is not True:
        reasons.append("shadow_missing_or_not_observation_only")
    loc = ev.get("localization")
    if not isinstance(loc, list) or not loc:
        reasons.append("localization_missing")
    iso = ev.get("isolation") or {}
    if iso.get("shadow_never_changes_formal_verdict") is not True:
        reasons.append("isolation_missing")
    return ("partial" if reasons else "complete"), reasons


def audit_coverage(manifest, evidence_by_id):
    assets = manifest.get("assets") or []
    rows = []
    for a in assets:
        aid = a.get("asset_id") or ""
        ev = (evidence_by_id or {}).get(aid)
        state, reasons = classify_pose_evidence(ev)
        rows.append({
            "asset_id": aid, "label": a.get("label") or "",
            "split": a.get("split") or "", "arm": a.get("arm") or "",
            "def_bones": a.get("def_bones"), "meshes": a.get("meshes"),
            "vertices": a.get("vertices"),
            "sweep_verdict": (a.get("sweep") or {}).get("verdict"),
            "evidence_state": state, "reasons": reasons,
            "formal_verdict": ((ev or {}).get("formal") or {}).get("verdict") if isinstance(ev, dict) else None,
        })
    total = len(rows)
    states = {s: sum(1 for r in rows if r["evidence_state"] == s) for s in ("complete", "partial", "missing")}
    arms = sorted({r["arm"] for r in rows if r["arm"]})
    chars = sorted({(r["label"].split("-")[0] if "-" in r["label"] else r["label"]) for r in rows if r["label"]})
    return {
        "total": total, "arms": len(arms), "arm_names": arms,
        "characters": len(chars), "character_names": chars,
        "evidence_states": states,
        "evidence_complete_rate": round(states["complete"] / total, 4) if total else None,
        "version_bound": sum(1 for r in rows if r["evidence_state"] != "missing"
                             and not any(x.startswith("source_version_") for x in r["reasons"])),
        "rows": rows,
    }


def compare_layers(asset_ev, status_ev):
    """核对 asset.json / status.json（或 Viewer 输入）读数；缺证据必须 unknown，不得默认通过。"""
    sa, ra = classify_pose_evidence(asset_ev)
    sb, rb = classify_pose_evidence(status_ev)
    problems = []
    if sa != sb:
        problems.append("state_mismatch:%s!=%s" % (sa, sb))
    if sa == "missing" or sb == "missing":
        # 只要一侧有正式判词而另一侧 missing，就是未知被吞或来源分叉。
        fa = ((asset_ev or {}).get("formal") or {}).get("verdict") if isinstance(asset_ev, dict) else None
        fb = ((status_ev or {}).get("formal") or {}).get("verdict") if isinstance(status_ev, dict) else None
        if fa != fb:
            problems.append("unknown_treated_as_verdict")
        return {"consistent": not problems, "asset_state": sa, "status_state": sb,
                "problems": problems, "viewer_display": "未知（证据缺失）" if "missing" in (sa, sb) else "待核验"}
    va = (asset_ev.get("formal") or {}).get("verdict")
    vb = (status_ev.get("formal") or {}).get("verdict")
    if va != vb:
        problems.append("formal_verdict_mismatch:%r!=%r" % (va, vb))
    sha = asset_ev.get("shadow") or {}
    shb = status_ev.get("shadow") or {}
    if bool(sha.get("enabled")) != bool(shb.get("enabled")):
        problems.append("shadow_enabled_mismatch")
    if list(sha.get("new_class_fail") or []) != list(shb.get("new_class_fail") or []):
        problems.append("shadow_new_class_fail_mismatch")
    la = [x.get("part") for x in (asset_ev.get("localization") or []) if isinstance(x, dict)]
    lb = [x.get("part") for x in (status_ev.get("localization") or []) if isinstance(x, dict)]
    if la != lb:
        problems.append("localization_parts_mismatch")
    if sa == "missing" or sb == "missing":
        display = "未知（证据缺失）"
    elif va:
        display = str(va)
    else:
        display = "未知（证据不完整）"
    return {"consistent": not problems, "asset_state": sa, "status_state": sb,
            "problems": problems, "viewer_display": display}


def _evidence_summary(ev):
    if not isinstance(ev, dict):
        return None
    a = ev.get("asset") or {}
    ver = a.get("version") or {}
    sh = ev.get("shadow") or {}
    loc = ev.get("localization") or []
    return {
        "asset_id": a.get("id") or "",
        "asset_dir": a.get("dir") or "",
        "source_sha256": ver.get("source_sha256") or "",
        "source_kind": version_kind(ver),
        "geo_hash": ver.get("geo_hash") or "",
        "formal_verdict": (ev.get("formal") or {}).get("verdict") or "",
        "shadow_enabled": bool(sh.get("enabled")),
        "shadow_new_class_fail": sorted(str(x) for x in (sh.get("new_class_fail") or [])),
        "localization_parts": [str(x.get("part") or "") for x in loc if isinstance(x, dict)],
    }


def compare_three(asset_ev, status_ev, viewer_ev):
    """asset.json ↔ status.json ↔ Viewer 输入 三方交叉核对。

    任一方缺失或证据不完整 → UNKNOWN（不得默认一致）；三方完整且字段一致 → CONSISTENT；
    任一字段不同 → MISMATCH。
    """
    sources = {"asset": asset_ev, "status": status_ev, "viewer": viewer_ev}
    states = {}
    problems = []
    for k, doc in sources.items():
        st, reasons = classify_pose_evidence(doc)
        states[k] = st
        if st == "missing":
            problems.append("missing:" + k)
        elif st == "partial":
            problems.extend("incomplete:%s:%s" % (k, r) for r in reasons)
    if problems:
        return {"verdict": "UNKNOWN", "states": states, "problems": problems,
                "summaries": {k: _evidence_summary(v) for k, v in sources.items()}}
    sums = {k: _evidence_summary(v) for k, v in sources.items()}
    keys = ("asset_id", "asset_dir", "source_sha256", "source_kind", "geo_hash",
            "formal_verdict", "shadow_enabled", "shadow_new_class_fail",
            "localization_parts")
    mismatches = []
    for key in keys:
        vals = {k: sums[k].get(key) for k in ("asset", "status", "viewer")}
        if len({repr(v) for v in vals.values()}) > 1:
            mismatches.append("%s:%s" % (key, vals))
    if mismatches:
        return {"verdict": "MISMATCH", "states": states, "problems": mismatches, "summaries": sums}
    return {"verdict": "CONSISTENT", "states": states, "problems": [], "summaries": sums}


def _load_status_map(path):
    if not path or not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    return {str(a.get("dir") or ""): a for a in (doc.get("assets") or []) if isinstance(a, dict)}


def _asset_json_evidence(library_root, asset_dir):
    if not library_root or not asset_dir:
        return None
    fp = os.path.join(library_root, asset_dir, "asset.json")
    if not os.path.isfile(fp):
        return None
    with open(fp, encoding="utf-8") as f:
        doc = json.load(f)
    ev = doc.get("pose_evidence")
    return ev if isinstance(ev, dict) else None


def audit_three_way(ev_by_id, library_root="", status_path=""):
    status_map = _load_status_map(status_path)
    rows = []
    for aid, viewer_ev in ev_by_id.items():
        adir = ((viewer_ev or {}).get("asset") or {}).get("dir") or ""
        asset_ev = _asset_json_evidence(library_root, adir)
        srec = status_map.get(adir) or {}
        status_ev = srec.get("pose_evidence") if isinstance(srec.get("pose_evidence"), dict) else None
        r = compare_three(asset_ev, status_ev, viewer_ev)
        rows.append({"asset_id": aid, "asset_dir": adir, "verdict": r["verdict"],
                     "states": r["states"], "problems": r["problems"]})
    counts = {v: sum(1 for r in rows if r["verdict"] == v) for v in ("CONSISTENT", "UNKNOWN", "MISMATCH")}
    return {"rows": rows, "summary": counts}


def _load_evidence_dir(path, assets):
    out = {}
    if not path or not os.path.isdir(path):
        return out
    for a in assets:
        aid = a.get("asset_id") or ""
        fp = os.path.join(path, "pose_evidence_%s.json" % aid)
        if os.path.isfile(fp):
            with open(fp, encoding="utf-8") as f:
                out[aid] = json.load(f)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--evidence-dir", default="")
    ap.add_argument("--library-root", default="", help="可选：资产库 rigcheck-dist 根，读 <dir>/asset.json 的 pose_evidence")
    ap.add_argument("--status", default="", help="可选：status.json，按 dir 核对 status.json 的 pose_evidence")
    ap.add_argument("--out", default="")
    a = ap.parse_args(argv)
    with open(a.manifest, encoding="utf-8") as f:
        manifest = json.load(f)
    ev = _load_evidence_dir(a.evidence_dir, manifest.get("assets") or [])
    cov = audit_coverage(manifest, ev)
    # 三来源一致性：以 evidence 同时充当登记/状态快照做基线自检；有差异用例由单测覆盖。
    consistency = []
    for aid, doc in ev.items():
        r = compare_layers(doc, doc)
        consistency.append({"asset_id": aid, "consistent": r["consistent"],
                            "problems": r["problems"], "viewer_display": r["viewer_display"]})
    three = audit_three_way(ev, library_root=a.library_root, status_path=a.status)
    doc = {"tool": "evidence_chain_audit", "tool_rev": 2,
           "coverage": cov, "consistency_selfcheck": consistency, "three_way": three,
           "summary": {
               "assets": cov["total"], "armatures": cov["arms"], "characters": cov["characters"],
               "evidence_complete_rate": cov["evidence_complete_rate"],
               "evidence_states": cov["evidence_states"],
               "version_bound": cov["version_bound"],
               "consistency_ok": all(x["consistent"] for x in consistency),
               "three_way": three["summary"],
           }}
    if a.out:
        write_json(a.out, doc)
    print("EVIDENCE-AUDIT assets=%d arms=%d chars=%d complete=%d partial=%d missing=%d rate=%s"
          % (cov["total"], cov["arms"], cov["characters"],
             cov["evidence_states"]["complete"], cov["evidence_states"]["partial"],
             cov["evidence_states"]["missing"], cov["evidence_complete_rate"]))
    print("THREE-WAY consistent=%d unknown=%d mismatch=%d"
          % (three["summary"]["CONSISTENT"], three["summary"]["UNKNOWN"], three["summary"]["MISMATCH"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
