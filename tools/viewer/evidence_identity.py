# -*- coding: utf-8 -*-
"""evidence_identity.py — 证据链共享的只读身份解析辅助。

收拢 delivery_acceptance / asset_admission 之前重复的 JSON 容错读取、
asset.json 源件登记解析与 git 跟踪检查，避免跨模块调用私有函数。
"""
import os
import subprocess

from proc_io import git_argv, read_json_dict, run_capture  # noqa: F401  （对外导出统一容错读取入口）


def source_tracked_in_git(library_root, source_path):
    """判断已登记源件是否被库仓 git 跟踪；不在库仓内返回 False，无法判定返回 None。"""
    if not library_root or not source_path:
        return False
    rel = os.path.relpath(os.path.abspath(source_path), os.path.abspath(library_root))
    if rel.startswith(".." + os.sep) or rel == "..":
        return False
    try:
        r = run_capture(
            git_argv(library_root, "ls-files", "--error-unmatch", "--", rel), timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode == 0:
        return True
    if "not a git repository" in (r.stderr or "").lower():
        return None
    return False


def registered_source_entries(asset_doc, kind):
    """按深度优先收集 asset.json.files（含 outfits.*）中声明 kind 路径与完整 sha 的条目。"""
    if kind not in ("blend", "glb"):
        return []
    path_key, sha_key = kind, kind + "_sha"
    out = []

    def walk(x):
        if isinstance(x, dict):
            path, sha = x.get(path_key), x.get(sha_key)
            if isinstance(path, str) and path and isinstance(sha, str) and len(sha) == 64:
                out.append({"kind": kind, "path": path, "sha": sha.lower()})
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    if isinstance(asset_doc, dict):
        walk(asset_doc.get("files"))
    return out


def registered_blend_entries(asset_doc):
    """收集 asset.json.files（含 outfits.*）中所有同时声明 blend 路径与 blend_sha 的条目。"""
    return [{"blend": e["path"], "blend_sha": e["sha"]}
            for e in registered_source_entries(asset_doc, "blend")]


def choose_registered_entry(entries, ev_sha, ev_file):
    """优先按 evidence 完整 SHA 匹配登记条目，其次按源文件名，最后退回首个登记项。"""
    if not entries:
        return None
    for e in entries:
        if ev_sha and e["blend_sha"] == ev_sha:
            return e
    for e in entries:
        if ev_file and os.path.basename(e["blend"]) == ev_file:
            return e
    return entries[0]


def resolve_registered_source(rel_blend, library_root):
    """解析 asset.json 登记的 blend 路径；返回 (绝对路径, 是否位于库仓根内)。"""
    if not rel_blend or not library_root:
        return "", False
    root = os.path.abspath(library_root)
    cands = []
    if os.path.isabs(rel_blend):
        cands.append(os.path.abspath(rel_blend))
    else:
        cands.append(os.path.abspath(os.path.join(root, rel_blend)))
        head = os.path.basename(root) + "/"
        if rel_blend.startswith(head):
            cands.append(os.path.abspath(os.path.join(root, rel_blend[len(head):])))
    for p in cands:
        if os.path.isfile(p):
            inside = not os.path.relpath(p, root).startswith(".." + os.sep)
            return p, inside
    first = cands[0]
    inside = not os.path.relpath(first, root).startswith(".." + os.sep)
    return first, inside

def evidence_roles(evidence):
    """统一读取正式判词、影子判词与隔离声明，避免各工具各写一套真假判断。"""
    evidence = evidence if isinstance(evidence, dict) else {}
    formal = evidence.get("formal") or {}
    shadow = evidence.get("shadow") or {}
    iso = evidence.get("isolation") or {}
    if not isinstance(formal, dict):
        formal = {}
    if not isinstance(shadow, dict):
        shadow = {}
    if not isinstance(iso, dict):
        iso = {}
    return {
        "formal": formal,
        "shadow": shadow,
        "isolation": iso,
        "formal_verdict": str(formal.get("verdict") or ""),
        "formal_is_authority": formal.get("is_formal_authority") is True,
        "shadow_verdict": str(shadow.get("verdict_shadow") or ""),
        "shadow_enabled": shadow.get("enabled") is True,
        "shadow_observation_only": shadow.get("observation_only") is True,
        "shadow_never_changes_formal": iso.get("shadow_never_changes_formal_verdict") is True,
    }

def load_evidence_by_id(assets, evidence_dir):
    """按资产清单逐项读取 pose_evidence_<id>.json；缺失或坏文件不写入映射。"""
    out = {}
    for a in assets or []:
        if not isinstance(a, dict):
            continue
        aid = a.get("asset_id") or ""
        p = os.path.join(evidence_dir, "pose_evidence_%s.json" % aid) if evidence_dir else ""
        if p and os.path.isfile(p):
            doc = read_json_dict(p)
            if doc:
                out[aid] = doc
    return out

def registered_source_shas(asset_doc, kind):
    """从 asset.json.files（含 outfits.*）收集该来源类型的登记 SHA（不要求同时声明路径）。"""
    key = {"blend": "blend_sha", "glb": "glb_sha"}.get(kind or "")
    if not key or not isinstance(asset_doc, dict):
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

    walk(asset_doc.get("files"))
    return out

