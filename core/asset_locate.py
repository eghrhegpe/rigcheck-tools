# -*- coding: utf-8 -*-
"""asset_locate.py — 资产落盘件定位（viewer / shot 热区补 sidecar 共用单源）。"""
import glob
import os
import re

from paths_hash import REPO_ROOT
from proc_io import read_json
from rigcheck_util import asset_dir_candidates


def asset_bases(root=None):
    """资产可能落盘的物理根（顺序 = 主仓根 → rigcheck-assets → rigcheck-dist）。"""
    return tuple(asset_dir_candidates(root or str(REPO_ROOT)))


def locate_asset_file(adir, rel, bases):
    """登记件 → 绝对路径，跨资产物理根解析。"""
    for base in bases:
        cand = os.path.normpath(os.path.join(base, adir, rel))
        if os.path.isfile(cand):
            return cand
    return None


def find_asset_glb(adir, stem, bases):
    """按 stem 找交付 GLB（先直名，再 asset.json 登记 files/outfits）。"""
    hit = locate_asset_file(adir, stem + ".glb", bases)
    if hit:
        return hit
    try:
        aj = locate_asset_file(adir, "asset.json", bases)
        if not aj:
            return None
        d = read_json(aj)
        files = d.get("files") or {}
        cands = [files.get("glb")]
        cands += [(o or {}).get("glb") for o in (files.get("outfits") or {}).values()]
        for rel in cands:
            if not rel or os.path.splitext(os.path.basename(str(rel)))[0].lower() != stem.lower():
                continue
            norm = str(rel).replace("\\", "/")
            sub = norm[len(adir) + 1:] if norm.startswith(adir + "/") else norm
            found = locate_asset_file(adir, sub, bases)
            if found:
                return found
    except Exception:
        return None
    return None


def find_asset_glb_norm(adir, stem, bases):
    """资产根 glob 兜底：连字符/大小写/`*_rigged` 变体归一匹配。"""
    norm = lambda s: re.sub(r"[-_]", "", s).lower()
    for base in bases:
        root = os.path.join(base, adir)
        if not os.path.isdir(root):
            continue
        for fp in glob.glob(os.path.join(root, "**", "*.glb"), recursive=True):
            b = os.path.splitext(os.path.basename(fp))[0]
            if norm(b) == norm(stem):
                return fp, "norm"
            if norm(b) == norm(stem + "_rigged"):
                return fp, "rigged"
    return None, None
