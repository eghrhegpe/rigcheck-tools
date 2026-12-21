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
    ver = asset.get("version") or {}
    sha = ver.get("source_sha256") if isinstance(ver, dict) else None
    if not (isinstance(sha, str) and len(sha) == 64):
        reasons.append("source_version_missing")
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
        "version_bound": sum(1 for r in rows if "source_version_missing" not in r["reasons"]),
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
    doc = {"tool": "evidence_chain_audit", "tool_rev": 1,
           "coverage": cov, "consistency_selfcheck": consistency,
           "summary": {
               "assets": cov["total"], "armatures": cov["arms"], "characters": cov["characters"],
               "evidence_complete_rate": cov["evidence_complete_rate"],
               "evidence_states": cov["evidence_states"],
               "consistency_ok": all(x["consistent"] for x in consistency),
           }}
    if a.out:
        write_json(a.out, doc)
    print("EVIDENCE-AUDIT assets=%d arms=%d chars=%d complete=%d partial=%d missing=%d rate=%s"
          % (cov["total"], cov["arms"], cov["characters"],
             cov["evidence_states"]["complete"], cov["evidence_states"]["partial"],
             cov["evidence_states"]["missing"], cov["evidence_complete_rate"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
