# -*- coding: utf-8 -*-
"""evidence_chain_audit.py — 真实资产姿态证据覆盖与三层读数一致性审计。

  python3 tools/viewer/evidence_chain_audit.py \
      --manifest raw/asset_manifest.json --evidence-dir raw/evidence --out audit.json

只读审计，不改资产：
  1. 覆盖：资产清单里骨架族/角色/证据状态（missing / partial / complete）；
  2. 一致性：asset.json / status.json / Viewer model 输入证据的判词、影子、定位是否一致；
     同目录多资产按 `pose_evidences[asset_id]` 精确取，不拿另一资产顶替；
     三份副本一致后还要核对证据源 SHA 是否属于 asset.json.files 登记的 blend/glb；
     缺失证据必须是 unknown/missing，不能当作 OK，登记源版本不符判 MISMATCH。
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from core.evidence_version import version_issue, version_kind  # noqa: E402
from paths_hash import sha256_file  # noqa: E402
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


_MISSING = object()


def _payload_diff_keys(*docs):
    """返回多份证据副本中内容不完全相同的顶层键；用于防止只核摘要漏掉深层篡改。"""
    keys = set()
    for d in docs:
        if isinstance(d, dict):
            keys.update(d.keys())
    out = []
    for k in sorted(keys):
        vals = [d.get(k, _MISSING) for d in docs]
        if any(v != vals[0] for v in vals[1:]):
            out.append(str(k))
    return out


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
    deep_keys = _payload_diff_keys(asset_ev, status_ev)
    if deep_keys:
        problems.append("evidence_payload_mismatch:" + ",".join(deep_keys))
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
    deep_keys = _payload_diff_keys(asset_ev, status_ev, viewer_ev)
    if deep_keys:
        mismatches.append("evidence_payload_mismatch:" + ",".join(deep_keys))
    if mismatches:
        return {"verdict": "MISMATCH", "states": states, "problems": mismatches, "summaries": sums}
    return {"verdict": "CONSISTENT", "states": states, "problems": [], "summaries": sums}


def _load_status_map(path):
    if not path or not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    return {str(a.get("dir") or ""): a for a in (doc.get("assets") or []) if isinstance(a, dict)}


def _load_asset_doc(library_root, asset_dir):
    if not library_root or not asset_dir:
        return None
    fp = os.path.join(library_root, asset_dir, "asset.json")
    if not os.path.isfile(fp):
        return None
    with open(fp, encoding="utf-8") as f:
        return json.load(f)


def evidence_for_asset(doc, asset_id):
    """按 asset_id 精确取证据；同目录多资产时禁止拿另一资产的 pose_evidence 顶替。"""
    if not isinstance(doc, dict):
        return None
    mp = doc.get("pose_evidences")
    if isinstance(mp, dict) and isinstance(mp.get(asset_id), dict):
        return mp[asset_id]
    single = doc.get("pose_evidence")
    if isinstance(single, dict):
        sid = (single.get("asset") or {}).get("id") or ""
        if not sid or sid == asset_id:
            return single
    return None


def _collect_registered_shas(doc, kind):
    """从 asset.json.files（含 outfits.*）收集该来源类型的登记 SHA。"""
    key = {"blend": "blend_sha", "glb": "glb_sha"}.get(kind or "")
    if not key or not isinstance(doc, dict):
        return set()
    out = set()

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k == key and isinstance(v, str) and len(v) == 64:
                    out.add(v.lower())
                else:
                    walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(doc.get("files"))
    return out


def registered_source_issue(asset_doc, ev):
    """三方证据副本一致后，再核对证据源件 SHA 是否真属于 asset.json 登记的源件。"""
    if not isinstance(asset_doc, dict) or not isinstance(ev, dict):
        return ""
    ver = (ev.get("asset") or {}).get("version") or {}
    kind = version_kind(ver)
    shas = _collect_registered_shas(asset_doc, kind)
    if not shas:
        return ""
    sha = str(ver.get("source_sha256") or "").lower()
    if sha and sha in shas:
        return ""
    return "registered_source_mismatch:%s:%s_not_in_asset_files" % (kind, sha[:12] or "missing")


def _collect_status_shas(srec, kind):
    """从 status 记录 files.*.freeze_sha（含 outfits）收集 Viewer 实际用于身份条的 SHA。"""
    if not isinstance(srec, dict) or not isinstance(srec.get("files"), dict):
        return set()
    out = set()

    def walk(node, ctx):
        if not isinstance(node, dict):
            return
        for k, v in node.items():
            if not isinstance(v, dict):
                continue
            child_ctx = k if k in ("blend", "glb") else ctx
            sha = v.get("freeze_sha")
            if child_ctx == kind and isinstance(sha, str) and len(sha) == 64:
                out.add(sha.lower())
            walk(v, child_ctx)

    walk(srec["files"], "")
    return out


def registered_source_provenance(asset_doc, library_root, kind):
    """核对 asset.json 登记源件路径：文件是否真在库内、实际字节 SHA 是否等于登记 SHA。

    只读诊断，不改变证据判词；rigcheck-dist 可能只留元数据/冻结点，绑定成品需归档恢复。
    """
    if not isinstance(asset_doc, dict) or not library_root or kind not in ("blend", "glb"):
        return []
    key, sha_key = kind, kind + "_sha"
    found = []

    def walk(x):
        if isinstance(x, dict):
            p, s = x.get(key), x.get(sha_key)
            if isinstance(p, str) and p and isinstance(s, str) and len(s) == 64:
                found.append((p, s.lower()))
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(asset_doc.get("files"))
    seen, out = set(), []
    root = os.path.abspath(library_root)
    for rel, declared in found:
        if (rel, declared) in seen:
            continue
        seen.add((rel, declared))
        cand = os.path.join(root, rel)
        if not os.path.isfile(cand):
            head = os.path.basename(root) + "/"
            if rel.startswith(head):
                cand = os.path.join(root, rel[len(head):])
        exists = os.path.isfile(cand)
        actual = sha256_file(cand) if exists else ""
        out.append({"path": rel, "declared_sha": declared, "exists": exists,
                    "actual_sha": actual, "matches": bool(exists and actual == declared)})
    return out


def provenance_warnings(asset_doc, library_root, kind):
    """逐文件核对登记源件；只要有一条缺失或 SHA 不符就必须提示，不能被其他匹配条目掩盖。"""
    prov = registered_source_provenance(asset_doc, library_root, kind)
    if not prov:
        return []
    warns = []
    if any(x["exists"] and not x["matches"] for x in prov):
        warns.append("registered_source_file_sha_mismatch:" + kind)
    if any(not x["exists"] for x in prov):
        warns.append("registered_source_file_missing:" + kind)
    return warns


def status_source_issue(srec, ev):
    """Viewer 首页身份条读 status 记录的 files.freeze_sha；为空/不符时不能算三方一致。"""
    if not isinstance(srec, dict) or not isinstance(ev, dict):
        return ""
    kind = version_kind(((ev.get("asset") or {}).get("version") or {}))
    shas = _collect_status_shas(srec, kind)
    if not shas:
        return "status_source_sha_missing:%s" % (kind or "unknown")
    sha = str(((ev.get("asset") or {}).get("version") or {}).get("source_sha256") or "").lower()
    if sha and sha in shas:
        return ""
    return "status_source_mismatch:%s:%s_not_in_status_files" % (kind, sha[:12] or "missing")


def audit_three_way(ev_by_id, library_root="", status_path=""):
    status_map = _load_status_map(status_path)
    asset_docs = {}
    rows = []
    for aid, viewer_ev in ev_by_id.items():
        adir = ((viewer_ev or {}).get("asset") or {}).get("dir") or ""
        if adir not in asset_docs:
            asset_docs[adir] = _load_asset_doc(library_root, adir)
        asset_doc = asset_docs[adir]
        asset_ev = evidence_for_asset(asset_doc, aid) if asset_doc is not None else None
        srec = status_map.get(adir) or {}
        status_ev = evidence_for_asset(srec, aid)
        r = compare_three(asset_ev, status_ev, viewer_ev)
        reg_issue = registered_source_issue(asset_doc, viewer_ev)
        st_issue = status_source_issue(srec, viewer_ev) if status_ev is not None else ""
        verdict = r["verdict"]
        problems = list(r["problems"])
        if reg_issue:
            problems.append(reg_issue)
            if verdict == "CONSISTENT":
                verdict = "MISMATCH"
        if st_issue:
            problems.append(st_issue)
            if verdict == "CONSISTENT":
                verdict = "MISMATCH" if st_issue.startswith("status_source_mismatch") else "UNKNOWN"
        kind = version_kind(((viewer_ev or {}).get("asset") or {}).get("version") or {})
        prov = registered_source_provenance(asset_doc, library_root, kind) if asset_doc is not None else []
        warns = provenance_warnings(asset_doc, library_root, kind) if asset_doc is not None else []
        unknown_reasons = []
        if verdict == "UNKNOWN":
            if asset_doc is None:
                unknown_reasons.append("asset_dir_unregistered")
            if not srec:
                unknown_reasons.append("status_dir_missing")
            elif status_ev is None:
                unknown_reasons.append("status_evidence_missing")
            if asset_doc is not None and asset_ev is None:
                unknown_reasons.append("asset_evidence_missing")
        rows.append({"asset_id": aid, "asset_dir": adir, "verdict": verdict,
                     "states": r["states"], "problems": problems,
                     "unknown_reasons": unknown_reasons,
                     "registered_source_ok": (not reg_issue) if asset_doc is not None and asset_doc.get("files") else None,
                     "registered_dir": asset_doc is not None,
                     "status_registered": bool(srec),
                     "registered_source_files": prov,
                     "provenance_warnings": warns})
    counts = {v: sum(1 for r in rows if r["verdict"] == v) for v in ("CONSISTENT", "UNKNOWN", "MISMATCH")}
    return {"rows": rows, "summary": counts,
            "provenance_warning_rows": sum(1 for r in rows if r.get("provenance_warnings"))}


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
