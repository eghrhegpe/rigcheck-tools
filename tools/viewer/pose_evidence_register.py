# -*- coding: utf-8 -*-
"""pose_evidence_register.py — 把已导出的姿态证据安全登记进 asset.json / status.json。

    # 默认 dry-run：只出计划，不改任何真实库文件
    python3 tools/viewer/pose_evidence_register.py \
        --evidence-dir raw/evidence \
        --library-root /home/user/dev/AI-3d-model-library/rigcheck-dist \
        --status /home/user/dev/rigcheck-reports/status.json \
        --out raw/pose_evidence_registration.json
    # 确认后加 --apply（可 --backup-dir 备份将被修改的原文件）
    python3 tools/viewer/pose_evidence_register.py ... --apply --backup-dir raw/backup

登记原则（不伪造一致性）：
  1. 只登记 schema/三层隔离/定位契约通过且证据源 SHA 真属于 asset.json
     `files`（含 outfits.*）对应来源类型登记 SHA 的资产；
  2. 证据来自工作/变基 blend、而 asset.json 登记的是另一份交付 blend 时拒绝登记，
     报告 `source_version_mismatch`，保持 UNKNOWN 而不是把三份副本抄成 CONSISTENT；
  3. 资产目录或 asset.json/status 记录不存在时拒绝新建假目录/假记录；
  4. 同目录多资产（如丛雨 3 套服装）写 `pose_evidences[asset_id]`，不互相顶替；
     单资产目录同时保留 `pose_evidence` 供现有首页证据卡读取。
"""
import argparse
import json
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from proc_io import parse_kv_argv, write_json  # noqa: E402
from tools.viewer import evidence_chain_audit as audit  # noqa: E402
from tools.viewer import pose_evidence_check as pe_check  # noqa: E402


def plan_registration(evidence_dir, library_root, status_path):
    status_doc = {}
    if status_path and os.path.isfile(status_path):
        with open(status_path, encoding="utf-8") as f:
            status_doc = json.load(f)
    status_map = {str(a.get("dir") or ""): a for a in (status_doc.get("assets") or [])
                  if isinstance(a, dict)}
    rows = []
    for name in sorted(os.listdir(evidence_dir)) if evidence_dir and os.path.isdir(evidence_dir) else []:
        if not (name.startswith("pose_evidence_") and name.endswith(".json")):
            continue
        fp = os.path.join(evidence_dir, name)
        with open(fp, encoding="utf-8") as f:
            ev = json.load(f)
        asset = ev.get("asset") if isinstance(ev, dict) else {}
        aid = str((asset or {}).get("id") or "")
        adir = str((asset or {}).get("dir") or "")
        ver = (asset or {}).get("version") or {}
        kind = audit.version_kind(ver)
        sha = str(ver.get("source_sha256") or "").lower()
        row = {"file": name, "asset_id": aid, "asset_dir": adir, "source_kind": kind,
               "evidence_sha": sha, "registered_shas": [], "status": "skip", "reasons": []}
        rows.append(row)
        problems = pe_check.validate(ev)
        if problems:
            row["reasons"] = ["invalid_evidence"] + problems
            continue
        if not aid:
            row["reasons"] = ["asset_id_missing"]
            continue
        if not adir:
            row["reasons"] = ["asset_dir_missing"]
            continue
        ap = os.path.join(library_root, adir, "asset.json") if library_root else ""
        if not ap or not os.path.isfile(ap):
            row["reasons"] = ["unregistered_asset_dir"]
            continue
        with open(ap, encoding="utf-8") as f:
            asset_doc = json.load(f)
        allowed = sorted(audit._collect_registered_shas(asset_doc, kind))
        row["registered_shas"] = allowed
        row["registered_source_files"] = audit.registered_source_provenance(
            asset_doc, library_root, kind)
        if not allowed:
            row["reasons"] = ["registered_source_sha_missing:" + (kind or "unknown")]
            continue
        if sha not in allowed:
            row["reasons"] = ["source_version_mismatch:%s:%s" % (kind, sha[:12] or "missing")]
            continue
        if adir not in status_map:
            row["reasons"] = ["status_record_missing"]
            continue
        row["status"] = "eligible"
        row["reasons"] = []
    return rows


def _primary_source_shas(asset_doc):
    """目录主登记源 SHA（files.blend_sha / files.glb_sha），用于多资产目录选首页首卡。"""
    files = (asset_doc or {}).get("files")
    out = set()
    if isinstance(files, dict):
        for key in ("blend_sha", "glb_sha"):
            sha = files.get(key)
            if isinstance(sha, str) and len(sha) == 64:
                out.add(sha.lower())
    return out


def _evidence_source_sha(ev):
    ver = ((ev or {}).get("asset") or {}).get("version") or {}
    sha = ver.get("source_sha256")
    return sha.lower() if isinstance(sha, str) else ""


def apply_registration(rows, library_root, status_path, backup_dir=""):
    eligible = [r for r in rows if r.get("status") == "eligible"]
    asset_docs = {}
    eligible_evs = {}
    applied = []
    for r in eligible:
        adir, aid = r["asset_dir"], r["asset_id"]
        fp = os.path.join(library_root, adir, "asset.json")
        if adir not in asset_docs:
            with open(fp, encoding="utf-8") as f:
                asset_docs[adir] = (fp, json.load(f))
        _, doc = asset_docs[adir]
        with open(os.path.join(r["_evidence_dir"], r["file"]), encoding="utf-8") as f:
            ev = json.load(f)
        mp = doc.get("pose_evidences") if isinstance(doc.get("pose_evidences"), dict) else {}
        mp = dict(mp); mp[aid] = ev; doc["pose_evidences"] = mp
        eligible_evs.setdefault(adir, {})[aid] = ev
        applied.append((adir, aid))
    # 首页单一 `pose_evidence`：单资产目录直接用唯一证据；同目录多资产（例如
    # 丛雨三套服装）优先选源 SHA 等于 asset.json.files 主登记 SHA 的那一份，
    # 避免把「刀服」证据顶到「私服」主登记目录上造成 Viewer 身份条假失配。
    for adir, (_fp, doc) in asset_docs.items():
        primary = _primary_source_shas(doc)
        single = doc.get("pose_evidence")
        sid = (single.get("asset") or {}).get("id") if isinstance(single, dict) else ""
        if isinstance(single, dict) and sid and _evidence_source_sha(single) in primary:
            continue
        evs = eligible_evs.get(adir) or {}
        chosen_aid = ""
        for aid in sorted(evs):
            if _evidence_source_sha(evs[aid]) in primary:
                chosen_aid = aid
                break
        if chosen_aid:
            doc["pose_evidence"] = evs[chosen_aid]
        elif not isinstance(single, dict) or not sid:
            first = sorted(evs)
            if first:
                doc["pose_evidence"] = evs[first[0]]
    # 写 asset.json（每个目录一次）
    backed = []
    if backup_dir:
        os.makedirs(backup_dir, exist_ok=True)
    for adir, (fp, doc) in asset_docs.items():
        if backup_dir:
            b = os.path.join(backup_dir, adir + "__asset.json")
            shutil.copy2(fp, b); backed.append(b)
        write_json(fp, doc)
    # 写 status.json
    if applied and status_path and os.path.isfile(status_path):
        with open(status_path, encoding="utf-8") as f:
            st = json.load(f)
        by_dir = {str(a.get("dir") or ""): a for a in (st.get("assets") or []) if isinstance(a, dict)}
        for adir, (fp, _doc_written) in asset_docs.items():
            rec = by_dir.get(adir)
            if rec is None:
                continue
            with open(fp, encoding="utf-8") as f:
                adoc = json.load(f)
            if isinstance(adoc.get("pose_evidences"), dict):
                rec["pose_evidences"] = dict(adoc["pose_evidences"])
            if isinstance(adoc.get("pose_evidence"), dict):
                rec["pose_evidence"] = adoc["pose_evidence"]
        if backup_dir:
            b = os.path.join(backup_dir, "status.json")
            shutil.copy2(status_path, b); backed.append(b)
        write_json(status_path, st)
    return {"applied": [{"asset_dir": d, "asset_id": a} for d, a in applied], "backups": backed}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--evidence-dir", required=True)
    ap.add_argument("--library-root", required=True)
    ap.add_argument("--status", required=True)
    ap.add_argument("--out", default="")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--backup-dir", default="")
    a = ap.parse_args(argv if argv is not None else sys.argv[1:])
    rows = plan_registration(a.evidence_dir, a.library_root, a.status)
    for r in rows:
        r["_evidence_dir"] = a.evidence_dir
    result = {"mode": "apply" if a.apply else "dry-run",
              "total": len(rows),
              "eligible": sum(1 for r in rows if r["status"] == "eligible"),
              "skipped": sum(1 for r in rows if r["status"] != "eligible"),
              "rows": [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows],
              "apply_result": None}
    if a.apply:
        ar = apply_registration(rows, a.library_root, a.status, a.backup_dir)
        result["apply_result"] = ar
        result["applied"] = len(ar["applied"])
    if a.out:
        write_json(a.out, result)
    print("POSE-EVIDENCE-REGISTER mode=%s total=%d eligible=%d skipped=%d applied=%s"
          % (result["mode"], result["total"], result["eligible"], result["skipped"],
             result.get("applied", 0)))
    for r in result["rows"]:
        print("  %-18s %-12s %s" % (r["asset_id"], r["status"], "; ".join(r["reasons"]) or "ok"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
