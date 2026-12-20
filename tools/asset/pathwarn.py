# -*- coding: utf-8 -*-
"""pathwarn — 引用路径的预警口径（纯函数，不碰网络、不碰 Blender）。

为什么单独成模块（docs/1110 补记三）：
资产卡/抽屉以前会**硬拼** URL，文件不在就 404 再被 onerror 藏掉——「没有」和「写错」
分不开。这里把两件事拆清楚：

1. `check_refs`：asset.json / status 的 refs 里的相对路径，在三个资产根里找不找得到；
2. `resolve_thumb`：缩略图只能从**盘上真有的文件**里挑，且「多个 shots 目录都像」要报
   `thumb_ambiguous`——宁可让人看一眼，也不要悄悄挑一个。

预警只说事实（哪条路径、哪个候选），不猜意图、不给修法。
"""
# path bootstrap: repo root + script dir (moved into tools/asset)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

import glob
import os

from paths import reports_url  # noqa: E402
from paths_hash import LOGICAL_TOOL_PREFIX_SLASH  # noqa: E402


def iter_ref_paths(refs):
    """把 refs 里所有相对路径拍平成 `(where, rel)`。where 是 `refs.outfits.私服.views.front` 这种。"""
    def walk(o, pre):
        if isinstance(o, dict):
            for k, v in o.items():
                yield from walk(v, "%s.%s" % (pre, k) if pre else str(k))
        elif isinstance(o, list):
            for i, v in enumerate(o):
                yield from walk(v, "%s[%d]" % (pre, i))
        elif isinstance(o, str) and o.strip():
            yield pre, o
    for where, rel in walk(refs or {}, "refs"):
        yield where, rel


def check_refs(asset_dir, refs, bases):
    """refs 里的路径逐个在三根里找 → `[{"where","path","asset"}]`（找不到才算）。"""
    out = []
    if not asset_dir:
        return out
    for where, rel in iter_ref_paths(refs):
        if rel.startswith(("http://", "https://", LOGICAL_TOOL_PREFIX_SLASH, "/")):
            continue                      # URL / 仓库绝对口径，不在本检查范围
        if not any(os.path.isfile(os.path.join(b, asset_dir, rel)) for b in bases):
            out.append({"kind": "ref_missing", "asset": asset_dir, "where": where, "path": rel})
    return out


def thumb_keys(asset_dir, asset_id):
    """缩略图匹配用的两个键：目录尾段（`千恋万花-丛雨` → `丛雨`）、asset_id 首段（`congyu_tripo` → `congyu`）。"""
    dirc = asset_dir or ""
    aid = asset_id or ""
    tail = dirc.split("-")[-1] if dirc else ""
    head = aid.split("_")[0] if aid else ""
    return [k for k in (tail, head) if k]


def thumb_candidates(asset_dir, asset_id, shots_dirs):
    """名字像的 shots 目录，按字典序稳定排序（顺序固定才可复现）。"""
    keys = thumb_keys(asset_dir, asset_id)
    if not keys:
        return []
    return sorted(x for x in (shots_dirs or []) if any(k in x for k in keys))


def visual_proof_index(reports):
    """`visual_proof/*/*.png` 的 basename → URL，**整表只扫一次**。

    每件资产各 glob 一次会把 status 拖到 2s+（12 件 × 4 候选 × 0.13s），所以状态接口里
    建一次索引传下去；单次调用不传就现扫（正确性一样，只是慢）。
    """
    idx = {}
    for fp in glob.glob(os.path.join(reports, "visual_proof", "*", "*.png")):
        rel = os.path.relpath(fp, reports).replace(os.sep, "/")
        idx.setdefault(os.path.basename(fp), reports_url(rel))
    return idx


def resolve_thumb(asset_dir, asset_id, shots_dirs, reports, vp_index=None):
    """返回 `{"url": str, "warn": dict|None}`。

    顺序：shots 内 `contact_sheet.png` → `<stem>_front.png`；`_grid.png` 已退役，不再参与缩略图。
    `visual_proof/*/<stem>_grid.png` 仅作最后兼容兜底。
    多个 shots 目录都匹配时**不猜**：逐个试到第一个真出图为止，但照样报 `thumb_ambiguous`。
    """
    cands = thumb_candidates(asset_dir, asset_id, shots_dirs)
    if not cands:
        return {"url": "", "warn": None}
    warn = None
    if len(cands) > 1:
        warn = {"kind": "thumb_ambiguous", "asset": asset_dir, "candidates": cands}
    reports = reports or ""
    for shot in cands:
        stem = shot[6:] if shot.startswith("shots_") else shot
        for name in ("contact_sheet.png", stem + "_front.png"):
            fp = os.path.join(reports, shot, name)
            if os.path.isfile(fp):
                return {"url": "/_rigcheck/reports/%s/%s" % (shot, name), "warn": warn}
        vp = vp_index if vp_index is not None else visual_proof_index(reports)
        hit = vp.get(stem + "_grid.png")
        if hit:
            return {"url": hit, "warn": warn}
    return {"url": "", "warn": warn}


def collect(status, reports, bases, shots_dirs=None, md_dangling=None):
    """把各类路径预警收成一份清单（只读 status，不重扫盘）。"""
    warns = []
    vp = visual_proof_index(reports)
    sd = shots_dirs
    if sd is None:
        sd = [os.path.basename(x) for x in glob.glob(os.path.join(reports, "shots_*"))]
    for a in (status or {}).get("assets", []):
        warns.extend(check_refs(a.get("dir", ""), a.get("refs") or {}, bases))
        r = resolve_thumb(a.get("dir", ""), a.get("asset_id", ""), sd, reports, vp)
        if r["warn"]:
            warns.append(r["warn"])
    for doc in (md_dangling or (status or {}).get("md_dangling") or []):
        if not isinstance(doc, dict):
            warns.append({"kind": "md_dangling", "md": None, "path": str(doc), "why": "unknown"})
            continue
        for m in doc.get("misses") or []:
            warns.append({"kind": "md_dangling", "md": doc.get("md"), "path": m.get("ref"),
                          "why": m.get("kind")})
    by_kind = {}
    for w in warns:
        by_kind[w["kind"]] = by_kind.get(w["kind"], 0) + 1
    return {"count": len(warns), "by_kind": by_kind, "warnings": warns}


def count_for_asset(asset, bases, shots_dirs, reports, vp_index=None):
    """单件资产的预警条数（给 status 每张卡带 `path_warn`）。"""
    n = len(check_refs(asset.get("dir", ""), asset.get("refs") or {}, bases))
    if resolve_thumb(asset.get("dir", ""), asset.get("asset_id", ""), shots_dirs, reports, vp_index)["warn"]:
        n += 1
    return n
