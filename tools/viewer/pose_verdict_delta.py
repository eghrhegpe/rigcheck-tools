# -*- coding: utf-8 -*-
"""pose_verdict_delta.py — 对比两版姿态证据，区分「源版本变化」与「同源判词漂移」。

  python3 tools/viewer/pose_verdict_delta.py \
      --old-evidence-dir raw/evidence_r10 --new-evidence-dir raw/evidence_r14 \
      --out raw/verdict_delta.json

只读审计，不改证据：
  - 同一 source_sha256 但正式判词不同 → same_source_verdict_drift（必须排查）；
  - source_sha256 不同 → source_version_changed（记录旧/新源文件名、geo_hash 是否同、判词是否变）；
  - 来源相同且判词相同 → stable。
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from proc_io import write_json  # noqa: E402


def _worst_summary(ev):
    formal = (ev or {}).get("formal") or {}
    worst = formal.get("worst") if isinstance(formal.get("worst"), dict) else {}
    out = {}
    for cls, val in worst.items():
        if isinstance(val, dict):
            out[cls] = {"p999": val.get("p999"), "max": val.get("max"),
                        "part": val.get("part")}
        else:
            out[cls] = val
    return out


def summarize_evidence(ev):
    ev = ev if isinstance(ev, dict) else {}
    asset = ev.get("asset") or {}
    ver = asset.get("version") or {}
    locs = ev.get("localization") or []
    return {
        "asset_id": asset.get("id") or "",
        "label": asset.get("label") or "",
        "asset_dir": asset.get("dir") or "",
        "source_file": ver.get("source_file") or "",
        "source_sha256": str(ver.get("source_sha256") or "").lower(),
        "geo_hash": ver.get("geo_hash") or "",
        "formal_verdict": ((ev.get("formal") or {}).get("verdict") or ""),
        "worst": _worst_summary(ev),
        "localization_parts": [str(x.get("part") or "") for x in locs
                               if isinstance(x, dict)],
        "localization_classes": [str(x.get("class") or "") for x in locs
                                 if isinstance(x, dict)],
    }


def classify_delta(old, new):
    so = summarize_evidence(old)
    sn = summarize_evidence(new)
    if not so["source_sha256"]:
        cls = "old_source_missing"
    elif not sn["source_sha256"]:
        cls = "new_source_missing"
    elif so["source_sha256"] == sn["source_sha256"]:
        cls = ("stable" if so["formal_verdict"] == sn["formal_verdict"]
               else "same_source_verdict_drift")
    else:
        cls = "source_version_changed"
    return {
        "asset_id": sn["asset_id"] or so["asset_id"],
        "classification": cls,
        "same_source": bool(so["source_sha256"] and so["source_sha256"] == sn["source_sha256"]),
        "same_geo_hash": bool(so["geo_hash"] and so["geo_hash"] == sn["geo_hash"]),
        "verdict_changed": so["formal_verdict"] != sn["formal_verdict"],
        "old_source_file": so["source_file"],
        "new_source_file": sn["source_file"],
        "old_source_sha256": so["source_sha256"],
        "new_source_sha256": sn["source_sha256"],
        "old_geo_hash": so["geo_hash"],
        "new_geo_hash": sn["geo_hash"],
        "old_formal_verdict": so["formal_verdict"],
        "new_formal_verdict": sn["formal_verdict"],
        "old_worst": so["worst"],
        "new_worst": sn["worst"],
        "old_localization_parts": so["localization_parts"],
        "new_localization_parts": sn["localization_parts"],
    }


def load_evidence_dir(path):
    out = {}
    if not path or not os.path.isdir(path):
        return out
    for name in sorted(os.listdir(path)):
        if not (name.startswith("pose_evidence_") and name.endswith(".json")):
            continue
        fp = os.path.join(path, name)
        try:
            with open(fp, encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError) as exc:
            print("[pose_verdict_delta] 跳过无法读取的证据 %s: %s" % (fp, exc),
                  file=sys.stderr)
            continue
        aid = ((doc.get("asset") or {}).get("id") or "")
        if not aid:
            aid = name[len("pose_evidence_"):-len(".json")]
        out[aid] = doc
    return out


def compare_dirs(old_dir, new_dir):
    old_map = load_evidence_dir(old_dir)
    new_map = load_evidence_dir(new_dir)
    rows = []
    for aid in sorted(set(old_map) | set(new_map)):
        if aid not in old_map:
            rows.append({"asset_id": aid, "classification": "missing_old",
                         "new_formal_verdict": summarize_evidence(new_map[aid])["formal_verdict"]})
        elif aid not in new_map:
            rows.append({"asset_id": aid, "classification": "missing_new",
                         "old_formal_verdict": summarize_evidence(old_map[aid])["formal_verdict"]})
        else:
            rows.append(classify_delta(old_map[aid], new_map[aid]))
    summary = {}
    for r in rows:
        k = r["classification"]
        summary[k] = summary.get(k, 0) + 1
    return {"tool": "pose_verdict_delta", "tool_rev": 1,
            "old_dir": old_dir, "new_dir": new_dir,
            "total": len(rows), "summary": summary, "rows": rows}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--old-evidence-dir", required=True)
    ap.add_argument("--new-evidence-dir", required=True)
    ap.add_argument("--out", default="")
    a = ap.parse_args(argv if argv is not None else sys.argv[1:])
    doc = compare_dirs(a.old_evidence_dir, a.new_evidence_dir)
    if a.out:
        write_json(a.out, doc)
    print("POSE-VERDICT-DELTA total=%d summary=%s" % (doc["total"], doc["summary"]))
    for r in doc["rows"]:
        if r["classification"] in ("stable",):
            continue
        print("  %-26s %-26s old=%s new=%s same_geo=%s"
              % (r["asset_id"], r["classification"],
                 r.get("old_formal_verdict"), r.get("new_formal_verdict"),
                 r.get("same_geo_hash")))
    return 0


if __name__ == "__main__":
    sys.exit(main())