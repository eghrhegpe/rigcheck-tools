# -*- coding: utf-8 -*-
"""pose_source_recover.py — 从资产库 git 历史对象精确恢复缺失的登记 blend。

    # 默认 dry-run：只出计划，不写任何文件
    python3 tools/viewer/pose_source_recover.py \
        --library-root /home/user/dev/AI-3d-model-library/rigcheck-dist \
        --out raw/source_recovery.json
    # 确认后加 --apply：只写缺失且 blob SHA256 与声明完全一致的目标，绝不覆盖现有文件

恢复原则：
  1. 只认 asset.json `files`（含 outfits.*）里声明的 blend 路径与 blend_sha；
  2. 只从同一个 library-root 的 git 对象库找同名历史 blob，并现场计算 SHA256；
  3. 只有 SHA256 精确等于声明值才允许写出，且目标不存在（不覆盖、不强改）；
  4. 写后用同一 SHA256 复核；任何冲突/无精确匹配保持报告，绝不猜测。
"""
import argparse
import glob
import hashlib
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from proc_io import write_json  # noqa: E402


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _resolve_registered(library_root, rel):
    root = os.path.abspath(library_root)
    cand = os.path.abspath(os.path.join(root, rel))
    if not os.path.isfile(cand):
        head = os.path.basename(root) + "/"
        if rel.startswith(head):
            cand = os.path.abspath(os.path.join(root, rel[len(head):]))
    return cand


def _collect_registered_blends(library_root):
    """收集 asset.json 声明的 blend 路径/SHA，按路径去重并保留所属资产目录。"""
    by_path = {}
    for ap in sorted(glob.glob(os.path.join(library_root, "*", "asset.json"))):
        adir = os.path.basename(os.path.dirname(ap))
        try:
            with open(ap, encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError) as exc:
            print("[pose_source_recover] 跳过无法读取的登记 %s: %s" % (ap, exc), file=sys.stderr)
            continue

        def walk(x):
            if isinstance(x, dict):
                p, s = x.get("blend"), x.get("blend_sha")
                if isinstance(p, str) and p and isinstance(s, str) and len(s) == 64:
                    key = (p, s.lower())
                    item = by_path.setdefault(key, {"path": p, "declared_sha": s.lower(),
                                                   "asset_dirs": set()})
                    item["asset_dirs"].add(adir)
                for v in x.values():
                    if isinstance(v, (dict, list)):
                        walk(v)
            elif isinstance(x, list):
                for v in x:
                    if isinstance(v, (dict, list)):
                        walk(v)

        walk(doc.get("files") or {})
    out = []
    for item in by_path.values():
        item["asset_dirs"] = sorted(item["asset_dirs"])
        out.append(item)
    out.sort(key=lambda x: (x["path"], x["declared_sha"]))
    return out


def _git_blobs_by_basename(library_root):
    try:
        raw = subprocess.check_output(
            ["git", "-c", "core.quotepath=false", "-C", library_root,
             "rev-list", "--objects", "--all"],
            text=True, encoding="utf-8", errors="replace", stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return {}
    out = {}
    for line in raw.splitlines():
        parts = line.split(" ", 1)
        if len(parts) != 2:
            continue
        sha1, path = parts
        out.setdefault(os.path.basename(path), []).append((sha1, path))
    for k in out:
        out[k].sort(key=lambda x: x[1])
    return out


def _blob_sha256(library_root, sha1, cache):
    if sha1 in cache:
        return cache[sha1]
    h = hashlib.sha256()
    n = 0
    p = subprocess.Popen(["git", "-C", library_root, "cat-file", "blob", sha1],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    for chunk in iter(lambda: p.stdout.read(1024 * 1024), b""):
        h.update(chunk)
        n += len(chunk)
    rc = p.wait()
    val = (h.hexdigest() if rc == 0 else "", n)
    cache[sha1] = val
    return val


def plan_recovery(library_root):
    library_root = os.path.abspath(library_root)
    entries = _collect_registered_blends(library_root)
    blobs = _git_blobs_by_basename(library_root)
    hash_cache = {}
    rows = []
    for e in entries:
        rel, declared = e["path"], e["declared_sha"]
        cand = _resolve_registered(library_root, rel)
        row = {"path": rel, "resolved_path": cand, "declared_sha": declared,
               "asset_dirs": e["asset_dirs"], "exists": os.path.isfile(cand),
               "actual_sha": "", "status": "missing_no_exact_blob",
               "blob_sha1": "", "source_path": "", "bytes": 0}
        if row["exists"]:
            actual = _sha256_file(cand)
            row["actual_sha"] = actual
            row["status"] = "ok" if actual == declared else "conflict"
            rows.append(row)
            continue
        basename = os.path.basename(rel)
        for sha1, src_path in blobs.get(basename, []):
            sha256, size = _blob_sha256(library_root, sha1, hash_cache)
            if sha256 == declared:
                row.update({"status": "recoverable", "blob_sha1": sha1,
                            "source_path": src_path, "bytes": size})
                break
        rows.append(row)
    summary = {}
    for r in rows:
        summary[r["status"]] = summary.get(r["status"], 0) + 1
    return {"library_root": library_root, "total": len(rows),
            "summary": summary, "rows": rows}


def _write_blob(library_root, blob_sha1, target, declared_sha):
    os.makedirs(os.path.dirname(target), exist_ok=True)
    tmp = "%s.recover.%d.tmp" % (target, os.getpid())
    h = hashlib.sha256()
    proc = subprocess.Popen(["git", "-C", library_root, "cat-file", "blob", blob_sha1],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    with open(tmp, "wb") as f:
        for chunk in iter(lambda: proc.stdout.read(1024 * 1024), b""):
            f.write(chunk)
            h.update(chunk)
    rc = proc.wait()
    actual = h.hexdigest()
    if rc != 0 or actual != declared_sha:
        try:
            os.remove(tmp)
        except OSError as exc:
            print("[pose_source_recover] 清理临时文件失败 %s: %s" % (tmp, exc), file=sys.stderr)
        raise ValueError("blob verify failed: %s actual=%s declared=%s" % (blob_sha1, actual, declared_sha))
    os.replace(tmp, target)
    if _sha256_file(target) != declared_sha:
        raise ValueError("post-write verify failed: %s" % target)


def apply_recovery(plan):
    library_root = plan["library_root"]
    applied = []
    for r in plan["rows"]:
        if r.get("status") != "recoverable":
            continue
        target = r["resolved_path"]
        if os.path.exists(target) or os.path.islink(target):
            raise ValueError("refuse to overwrite existing path: %s" % target)
        _write_blob(library_root, r["blob_sha1"], target, r["declared_sha"])
        r["status"] = "restored"
        r["actual_sha"] = r["declared_sha"]
        r["exists"] = True
        applied.append({"path": r["path"], "resolved_path": target,
                        "blob_sha1": r["blob_sha1"], "sha256": r["declared_sha"]})
    plan["applied"] = applied
    plan["summary"] = {}
    for r in plan["rows"]:
        plan["summary"][r["status"]] = plan["summary"].get(r["status"], 0) + 1
    return applied


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--library-root", required=True)
    ap.add_argument("--out", default="")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv if argv is not None else sys.argv[1:])
    plan = plan_recovery(a.library_root)
    plan["mode"] = "apply" if a.apply else "dry-run"
    if a.apply:
        apply_recovery(plan)
    if a.out:
        write_json(a.out, plan)
    print("POSE-SOURCE-RECOVER mode=%s total=%d summary=%s applied=%d"
          % (plan["mode"], plan["total"], plan["summary"], len(plan.get("applied") or [])))
    for r in plan["rows"]:
        print("  %-10s %-16s %s" % (r["status"], r["declared_sha"][:12], r["path"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
