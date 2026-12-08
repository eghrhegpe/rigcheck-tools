# -*- coding: utf-8 -*-
"""dual_evidence_audit.py — 双写并行验证：旧读法 vs view_evidence 新读法。

旧读法：shot_manifest.views + selfcheck.checks
新读法：shot_manifest.view_evidence（缺失时由 shot_manifest.evidence_views 回退）
比较 view 集合、路径、check id→level、verdict、view_order、edge_verdict。
只读，不写 shot_manifest；默认跑 3 个活跃 fixture。

    python3 _rigcheck/dual_evidence_audit.py [资产名...] [--json out.json]
"""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import shot_manifest as SM
import view_contract as VC

DEFAULT_ASSETS = ["pose_std_base", "bound_c4_1024px", "bound_c5_p1"]


def _load(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _checks(sc):
    return {c.get("id"): c.get("level") for c in (sc.get("checks") or [])
            if isinstance(c, dict) and c.get("id")}


def _edge_meta(sc):
    out = {}
    for c in (sc.get("checks") or []):
        if not isinstance(c, dict) or not c.get("id"):
            continue
        vals = c.get("values") if isinstance(c.get("values"), dict) else {}
        if vals.get("edge_verdict") is not None:
            out[c["id"]] = vals["edge_verdict"]
    return out


def compare_one(d: Path):
    manifest = _load(d / "shot_manifest.json")
    sc = _load(d / "selfcheck.json")
    old_views = manifest.get("views") if isinstance(manifest.get("views"), dict) else {}
    old_checks = _checks(sc)
    old_verdict = sc.get("verdict")
    old_order = manifest.get("view_order") or VC.order(old_views)
    old_edge = _edge_meta(sc)
    size = manifest.get("size")
    if not size:
        sv = next(iter((sc.get("views") or {}).values()), {})
        size = (sv.get("size") or [1024, 1024])[0] if isinstance(sv, dict) else 1024
    new_doc = SM.build(d, manifest.get("asset_stem") or d.name, size, sc,
                       manifest.get("pose") or {}, views=old_views,
                       status=manifest.get("status"), vrt=manifest.get("vrt"),
                       legacy=bool(manifest.get("legacy")))
    new_views = SM.evidence_views(new_doc)
    new_checks = (next(iter(new_views.values()), {}) or {}).get("checks") if new_views else {}
    new_verdict = new_doc.get("check_verdict")
    new_order = new_doc.get("view_order") or []
    new_edge = {k: ((v.get("check_meta") or {}).get(k) or {}).get("edge_verdict")
                for k, v in new_views.items()}
    issues = []
    if set(old_views) != set(new_views):
        issues.append("view set %s != %s" % (sorted(old_views), sorted(new_views)))
    for v in set(old_views) & set(new_views):
        if str(old_views[v]) != str(new_views[v].get("path")):
            issues.append("path %s" % v)
    if old_checks != new_checks:
        issues.append("checks %s != %s" % (old_checks, new_checks))
    if old_verdict != new_verdict:
        issues.append("verdict %s != %s" % (old_verdict, new_verdict))
    if list(old_order) != list(new_order):
        issues.append("view_order %s != %s" % (old_order, new_order))
    for cid, ev in old_edge.items():
        got = None
        for v in new_views.values():
            got = (v.get("check_meta") or {}).get(cid, {}).get("edge_verdict")
            if got is not None:
                break
        if got != ev:
            issues.append("edge %s %s != %s" % (cid, ev, got))
    return {
        "asset": d.name,
        "old": {"views": len(old_views), "checks": old_checks, "verdict": old_verdict,
                "view_order": old_order},
        "new": {"views": len(new_views), "checks": new_checks, "verdict": new_verdict,
                "view_order": new_order},
        "status": "PASS" if not issues else "FAIL",
        "issues": issues,
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("assets", nargs="*", default=DEFAULT_ASSETS)
    ap.add_argument("--root", default=str(Path(__file__).resolve().parent / "reports/fixtures/shots"))
    ap.add_argument("--json", default="")
    a = ap.parse_args(argv)
    results = []
    for name in a.assets:
        d = Path(a.root) / name
        if not d.is_dir():
            results.append({"asset": name, "status": "SKIP", "issues": ["目录不存在"]})
            continue
        results.append(compare_one(d))
    for r in results:
        if "old" in r and "new" in r:
            print("%-6s %-32s old=%s new=%s" % (
                r["status"], r["asset"], r["old"]["verdict"], r["new"]["verdict"]))
        else:
            print("%-6s %-32s" % (r["status"], r["asset"]))
        for x in r["issues"]:
            print("  × " + x)
    if a.json:
        Path(a.json).write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        print("JSON", a.json)
    return 0 if all(r["status"] == "PASS" for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
