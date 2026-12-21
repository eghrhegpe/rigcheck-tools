# -*- coding: utf-8 -*-
"""whitebox_label_sheet.py — 白模警报的逐件/逐对/逐处候选证据表与标注计分（只读）。

    python diagnostics/experiment/whitebox_label_sheet.py \
        --reports /home/user/dev/rigcheck-reports/gate \
        --asset-root /home/user/dev/AI-3d-model-library \
        --json out.json --md out.md [--labels labels.json] [--control-seed N]

## 做什么

22 份 g1gate 报告只有整模判词，无法回答「这条提醒指的具体是哪一件、在什么位置、
依据是什么」，也就没法做 P0 人工真值标注。本工具重跑只读的 part_peek + 开放片埋入
测量 + 自交检测 + 0.5mm 焊缝配对，把当前会进入提醒/阻断的候选展开成**逐候选**清单，
并给每个候选一个稳定 id 供标注：

    label = "T"  确认存在目标几何缺陷
    label = "A"  合理建模结构，规则误报
    label = "?"  证据不足，暂时无法判断

覆盖的规则：

- PART_SUSPECT / PART_WARN：逐分件（原逻辑）
- BURIED_SHEET：逐「开放片×闭合件」对（原逻辑）
- SELF_INTERSECT：逐相交面事件（face_a/face_b、类型、pen/out 深度、位置、涉及分件）。
  默认全量重跑 `core.self_intersect.check_file`（参数与 g1gate 一致）；深穿全部列出，
  无深穿时列中档前 5 条；重跑失败/UNVERIFIED 时回退到报告里仅存的 top5 并标注来源。
- WELD_STUCK：报告判 BLOCKED 时，把 0.1mm 量化焊后仍分离、但 0.5mm 距离焊可合并的
  分件对逐缝列出（最近缝距、接触点、双方分件/面数/中心）。只列可定位的缝合处，
  不改生产 0.1mm/0.5mm 阈值。
- CONTROL：固定随机种子的分层随机抽查（按分件面数档位 × 拓扑类型分层），记录每层
  总体数量、抽中数量与抽样概率；给了 `--labels` 时可计算 Horvitz–Thompson 加权漏检
  估计与近似召回率（不是严格置信区间，未区分标注缺失）。

`--labels` 可传入 `{id: "T"|"A"|"?"}`（JSON）计算各提醒规则的精确率 `T / (T + A)`
（未标与 ? 不计）及 CONTROL 加权漏检估计。不改资产、reports/、生产常量与判词。
"""

from __future__ import annotations

import os as _boot_os, sys as _boot_sys  # noqa: E402
_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _ROOT)

import argparse
import json
import math
import random
import zlib
from pathlib import Path

EXPERIMENT = "whitebox_label_sheet"
import paths_hash as _ph  # noqa: E402
_ROOTS = _ph.get_roots()
DEFAULT_REPORTS = str(_ROOTS.reports_root / "gate")
DEFAULT_ASSET_ROOT = str(_ROOTS.assets_root)
VALID_LABELS = ("T", "A", "?")
CONTROL_PARTS_PER_ASSET = 5
DEFAULT_CONTROL_SEED = 20261221
SIZE_BUCKETS = (("tiny", 16), ("small", 64), ("medium", 256), ("large", 10 ** 9))
WELD_SEAM_MM = 0.5
SI_MID_TOP = 5


def _size_bucket(faces):
    n = int(faces or 0)
    for name, hi in SIZE_BUCKETS:
        if n <= hi:
            return name
    return "large"


def _read_report(report_path):
    try:
        d = json.loads(Path(report_path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}
    return d if isinstance(d, dict) else {}


def _check_map(report_doc):
    return {c.get("code"): c for c in (report_doc or {}).get("checks", [])
            if isinstance(c, dict) and c.get("code")}


def choose_control_parts(parts, unflagged, key, seed=DEFAULT_CONTROL_SEED,
                         budget=CONTROL_PARTS_PER_ASSET):
    """固定种子的分层 Bernoulli 抽查。

    分层键 = (面数档位, 拓扑类型)。每个未提醒分件以同一概率 p = min(1, budget/N)
    独立入选（按层内 Binomial 次抽样实现）；记录每层总体/抽中/抽样概率，支持 HT 加权。
    返回 (picks, strata, p)。
    """
    unflagged = list(unflagged)
    total = len(unflagged)
    if not total:
        return [], [], None
    p = min(1.0, float(budget) / total)
    rng = random.Random((int(seed) * 1000003) ^ zlib.crc32(str(key).encode("utf-8")))
    strata = {}
    for i in unflagged:
        p2 = parts[i] if i < len(parts) else {}
        k = (_size_bucket(p2.get("faces")), p2.get("topo") or "unknown")
        strata.setdefault(k, []).append(i)
    picks = []
    strata_info = []
    for (size_bucket, topo), ids in sorted(strata.items()):
        n_pop = len(ids)
        if p >= 1.0:
            chosen = list(ids)
        else:
            k = sum(1 for _ in range(n_pop) if rng.random() < p)
            chosen = rng.sample(ids, k) if k else []
        picks.extend(chosen)
        strata_info.append({
            "size_bucket": size_bucket,
            "topo": topo,
            "population": n_pop,
            "sample": len(chosen),
            "sampling_probability": round(p, 6),
        })
    if not picks and total > 0:
        # 空抽时补抽 1 件（固定种子均匀选）；该资产每件的总入选概率变为
        # p + (1-p)^N / N，仍可做 HT 加权，同时保证每个资产至少有 1 条对照。
        p_zero = (1.0 - p) ** total if p < 1.0 else 0.0
        p_final = p + p_zero / total
        chosen = rng.choice(unflagged)
        picks = [chosen]
        for s in strata_info:
            s["sampling_probability"] = round(p_final, 6)
            s["fallback_draw"] = True
        # 把补抽件计入所属层
        p_dummy = parts[chosen] if chosen < len(parts) else {}
        skey = (_size_bucket(p_dummy.get("faces")), p_dummy.get("topo") or "unknown")
        for s in strata_info:
            if (s["size_bucket"], s["topo"]) == skey:
                s["sample"] += 1
                break
        p = p_final
    return sorted(picks), strata_info, p


def _part_center(p):
    bbox = p.get("bbox") or []
    if len(bbox) == 6:
        return [round((bbox[k] + bbox[k + 1]) / 2.0, 3) for k in (0, 2, 4)]
    return None


def _part_fields(idx, p2):
    bbox = p2.get("bbox") or []
    return {
        "part": idx,
        "severity": p2.get("severity"),
        "reason": p2.get("severity_reason") or p2.get("suspect") or "",
        "faces": p2.get("faces"),
        "verts": p2.get("verts"),
        "topo": p2.get("topo"),
        "hole_ratio": p2.get("hole_ratio"),
        "nm_ratio": p2.get("nm_ratio"),
        "bbox": bbox,
        "center": _part_center(p2),
        "label": None,
    }


def self_intersect_items(src_path, topo, pa, parts, key, report_doc=None,
                         limit_mid=SI_MID_TOP):
    """把 SELF_INTERSECT 展开成逐面事件的候选，并映射到 part_peek 分件号。"""
    from tools.geometry import self_intersect as SI
    from tools.gate import g1gate
    UNIT_MM = g1gate.UNIT_MM

    try:
        r = SI.check_file(
            str(src_path),
            max_candidates=g1gate.SELF_INTERSECT_MAX_CAND,
            max_report=g1gate.SELF_INTERSECT_MAX_EV,
            depth_summary_spec=g1gate._si_summary_spec(),
        )
        source = "rerun"
    except Exception as exc:  # 不让一条判据失败拖垮整张标注表
        r = {"status": "ERROR", "evidence": [], "triangles": None, "error": repr(exc)}
        source = "error"

    evidence = list(r.get("evidence") or [])
    status = r.get("status")
    truncated = bool(r.get("evidence_truncated"))
    if source != "rerun" or status == "UNVERIFIED":
        row = _check_map(report_doc).get("SELF_INTERSECT") or {}
        rep_ev = list(row.get("evidence") or [])
        if rep_ev:
            evidence = rep_ev
            source = "report_top5"
            truncated = True
            if status not in ("ERROR", "UNVERIFIED"):
                status = row.get("level") or status

    # 相交事件原始面号 → part_peek 三角化后的分件号（同一 OBJ 原始面序，0-based 三角形）。
    tri_parts = None
    mapping_note = None
    try:
        tri = SI.triangulate(topo.faces)
        vc = pa.get("vertex_comp") or []
        tri_parts = []
        for t in tri:
            p = -1
            for v in t:
                iv = int(v)
                if 0 <= iv < len(vc) and vc[iv] >= 0:
                    p = int(vc[iv])
                    break
            tri_parts.append(p)
        if int(r.get("triangles") or len(tri_parts)) != len(tri_parts):
            mapping_note = "三角形数与检测报告不一致（分件映射可能不全）"
    except Exception as exc:
        mapping_note = "分件映射失败：%r" % (exc,)

    bands = {"deep": 0, "mid": 0, "shallow": 0, "touch": 0, "other": 0}
    hits = []
    for hit in evidence:
        if not isinstance(hit, dict):
            continue
        if hit.get("face_b") is None or hit.get("type") not in ("TRANSVERSE", "EDGE_PIERCE"):
            continue
        raw = hit.get("pen_depth")
        if raw is None:
            raw = hit.get("depth")
        if raw is None:
            continue
        try:
            val = float(raw)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(val):
            continue
        pen_mm = val * float(UNIT_MM)
        od_raw = hit.get("out_depth")
        out_mm = float(od_raw or 0.0) * float(UNIT_MM)
        if pen_mm >= g1gate.SI_DEEP_MM:
            band = "deep"
        elif pen_mm >= g1gate.SI_MID_MM:
            band = "mid"
        elif pen_mm >= g1gate.SI_SHALLOW_MM:
            band = "shallow"
        else:
            band = "touch"
        bands[band] += 1
        hits.append((band, pen_mm, out_mm, hit))

    selected = [h for h in hits if h[0] == "deep"]
    if not selected:
        mids = [h for h in hits if h[0] == "mid"]
        mids.sort(key=lambda x: (-x[1], x[3].get("face_a", -1), x[3].get("face_b", -1)))
        selected = mids[:limit_mid]
    # 最深的排前，位置/面号保证稳定次序。
    selected.sort(key=lambda x: (-x[1], x[3].get("face_a", -1), x[3].get("face_b", -1)))

    items = []
    seen = {}
    for band, pen_mm, out_mm, hit in selected:
        fa, fb = hit.get("face_a"), hit.get("face_b")
        pa_i = tri_parts[fa] if (tri_parts is not None and isinstance(fa, int)
                                 and 0 <= fa < len(tri_parts)) else -1
        pb_i = tri_parts[fb] if (tri_parts is not None and isinstance(fb, int)
                                 and 0 <= fb < len(tri_parts)) else -1
        base_id = f"{key}#SI#{fa}-{fb}"
        seen[base_id] = seen.get(base_id, 0) + 1
        cid = base_id if seen[base_id] == 1 else "%s-%d" % (base_id, seen[base_id])
        pos = hit.get("position")
        if pos is not None:
            try:
                pos = [round(float(x), 4) for x in pos]
            except (TypeError, ValueError):
                pos = None

        def pdesc(i):
            if i < 0 or i >= len(parts):
                return None
            return {"part": i, "faces": parts[i].get("faces"),
                    "verts": parts[i].get("verts"), "topo": parts[i].get("topo"),
                    "center": _part_center(parts[i])}

        involved = [x for x in (pa_i, pb_i) if x >= 0]
        item = {
            "id": cid,
            "rule": "SELF_INTERSECT",
            "band": band,
            "type": hit.get("type"),
            "face_a": fa,
            "face_b": fb,
            "parts": sorted(set(involved)),
            "part_a": pdesc(pa_i),
            "part_b": pdesc(pb_i),
            "position": pos,
            "pen_mm": round(pen_mm, 2),
            "out_mm": round(out_mm, 2),
            "label": None,
        }
        items.append(item)

    summary = {
        "status": status,
        "source": source,
        "triangles": r.get("triangles"),
        "bands": bands,
        "selected": len(items),
        "evidence_truncated": truncated,
        "mapping_note": mapping_note,
    }
    if r.get("error"):
        summary["error"] = r["error"]
    return items, summary


def weld_seam_items(topo, pa, parts, key, report_doc=None, tol_mm=WELD_SEAM_MM):
    """WELD_STUCK：列出 0.1mm 量化焊后分离、0.5mm 距离焊可合并的分件对及最近缝位置。"""
    row = _check_map(report_doc).get("WELD_STUCK")
    if not row or row.get("level") != "BLOCKED":
        return [], {
            "triggered": False,
            "report_level": (row or {}).get("level"),
            "tol_mm": tol_mm,
        }
    coords = pa.get("coords") or []
    vc = pa.get("vertex_comp") or []
    n_parts = len(parts)
    tol = float(tol_mm) / 1000.0
    cell = tol
    grid = {}
    for i, c in enumerate(coords):
        if i >= len(vc):
            break
        p = vc[i]
        if p is None or p < 0 or p >= n_parts:
            continue
        k = (math.floor(c[0] / cell), math.floor(c[1] / cell), math.floor(c[2] / cell))
        grid.setdefault(k, []).append((i, int(p)))

    parent = list(range(n_parts))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    pairs = {}
    tol2 = tol * tol
    for (gx, gy, gz), items in grid.items():
        for i, p in items:
            ci = coords[i]
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for dz in (-1, 0, 1):
                        for j, q in grid.get((gx + dx, gy + dy, gz + dz), ()):
                            if j <= i or q == p:
                                continue
                            cj = coords[j]
                            d2 = ((ci[0] - cj[0]) ** 2 + (ci[1] - cj[1]) ** 2
                                  + (ci[2] - cj[2]) ** 2)
                            if d2 > tol2:
                                continue
                            union(p, q)
                            key2 = (p, q) if p < q else (q, p)
                            prev = pairs.get(key2)
                            if prev is None or d2 < prev[0]:
                                pairs[key2] = (d2, (ci[0] + cj[0]) / 2.0,
                                               (ci[1] + cj[1]) / 2.0,
                                               (ci[2] + cj[2]) / 2.0)

    groups = len({find(i) for i in range(n_parts)})
    items_out = []
    for (pa_i, pb_i), (d2, mx, my, mz) in sorted(pairs.items()):
        p2a = parts[pa_i] if 0 <= pa_i < n_parts else {}
        p2b = parts[pb_i] if 0 <= pb_i < n_parts else {}
        items_out.append({
            "id": f"{key}#WELD#{pa_i}-{pb_i}",
            "rule": "WELD_STUCK",
            "part_a": pa_i,
            "part_b": pb_i,
            "gap_mm": round(math.sqrt(d2) * 1000.0, 3),
            "position": [round(mx, 4), round(my, 4), round(mz, 4)],
            "part_a_faces": p2a.get("faces"),
            "part_b_faces": p2b.get("faces"),
            "part_a_center": _part_center(p2a),
            "part_b_center": _part_center(p2b),
            "part_a_topo": p2a.get("topo"),
            "part_b_topo": p2b.get("topo"),
            "label": None,
        })
    return items_out, {
        "triggered": True,
        "report_level": row.get("level"),
        "tol_mm": tol_mm,
        "components_before": n_parts,
        "components_after_0p5mm": groups,
        "seam_pairs": len(items_out),
        "report_detail": row.get("detail", ""),
    }


def extract_asset(src_path, report_path=None, control_seed=DEFAULT_CONTROL_SEED,
                  self_intersect=True):
    """提取单资产当前会触发的逐件/逐对/逐处候选（只读）。"""
    from core import mesh_topology, part_peek, buried_sheet as bs

    src_path = str(src_path)
    report_doc = _read_report(report_path) if report_path else {}
    topo = mesh_topology.build(src_path)
    pa = part_peek.analyze(src_path, vertex_maps=True, topo=topo, with_bowtie=False)
    parts = pa.get("parts") or []
    key = str(report_path) if report_path else Path(src_path).name

    items = []
    flagged = set()
    for idx, p in enumerate(parts):
        sev = p.get("severity")
        if sev not in ("ERR", "WARN"):
            continue
        flagged.add(idx)
        it = {"id": f"{key}#PART#{idx}",
              "rule": "PART_SUSPECT" if sev == "ERR" else "PART_WARN"}
        it.update(_part_fields(idx, p))
        items.append(it)

    # 未触发提醒分件的固定种子分层随机抽查（记录每层总体/抽样概率，支持 HT 加权）。
    unflagged = [i for i in range(len(parts)) if i not in flagged]
    controls, control_strata, control_p = choose_control_parts(
        parts, unflagged, key, seed=control_seed)
    for idx in controls:
        it = {"id": f"{key}#CTRL#{idx}", "rule": "CONTROL", "control": True,
              "sampling_probability": control_p}
        p2 = parts[idx]
        it.update(_part_fields(idx, p2))
        it["stratum"] = {"size_bucket": _size_bucket(p2.get("faces")),
                         "topo": p2.get("topo") or "unknown"}
        items.append(it)

    mp = bs._mesh_parts(pa, topo.faces)
    checks = []
    rows = bs.buried_sheet_rows(mp, checks) or []
    for frac, j, i, ntri, center in rows:
        items.append({
            "id": f"{key}#BURIED#{j}-{i}",
            "rule": "BURIED_SHEET",
            "source_part": j,
            "target_shell": i,
            "fraction": round(float(frac), 4),
            "source_triangles": ntri,
            "center": list(center),
            "source_bbox": (parts[j].get("bbox") if j < len(parts) else None),
            "target_bbox": (parts[i].get("bbox") if i < len(parts) else None),
            "source_faces": (parts[j].get("faces") if j < len(parts) else None),
            "target_faces": (parts[i].get("faces") if i < len(parts) else None),
            "label": None,
        })

    si_summary = None
    if self_intersect:
        si_items, si_summary = self_intersect_items(
            src_path, topo, pa, parts, key, report_doc)
        items.extend(si_items)

    weld_items, weld_summary = weld_seam_items(
        topo, pa, parts, key, report_doc)
    items.extend(weld_items)

    return {
        "asset": src_path,
        "key": key,
        "parts_total": len(parts),
        "flagged_part_count": len(flagged),
        "control_parts": controls,
        "control_sampling_fraction": (len(controls) / len(unflagged)) if unflagged else None,
        "control_sampling_probability": control_p,
        "control_seed": int(control_seed),
        "control_strata": control_strata,
        "self_intersect": si_summary,
        "weld_stuck": weld_summary,
        "items": items,
    }


def score_alert_items(items, labels):
    """按规则计算精确率；CONTROL 额外给 HT 加权漏检估计与近似召回率。"""
    labels = labels or {}
    by_rule = {}
    for it in items:
        lbl = labels.get(it["id"])
        if lbl is not None and lbl not in VALID_LABELS:
            raise ValueError(f"未知标注 {lbl!r}（id={it['id']}）；只认 T / A / ?")
        rec = by_rule.setdefault(it["rule"], {"T": 0, "A": 0, "?": 0, "unlabeled": 0})
        if lbl is None:
            rec["unlabeled"] += 1
        else:
            rec[lbl] += 1
    out = {}
    for rule, rec in sorted(by_rule.items()):
        if rule == "CONTROL":
            out[rule] = dict(rec, precision=None, missed_defects=rec["T"])
            continue
        decided = rec["T"] + rec["A"]
        out[rule] = dict(rec, precision=(rec["T"] / decided) if decided else None)

    # HT 估计：CONTROL 每个 T 样本代表 1/p 个未提醒分件中的缺陷。
    if "CONTROL" in out:
        est = 0.0
        can_est = True
        for it in items:
            if it.get("rule") != "CONTROL" or labels.get(it["id"]) != "T":
                continue
            p = it.get("sampling_probability")
            if isinstance(p, (int, float)) and p > 0:
                est += 1.0 / float(p)
            else:
                can_est = False
        alert_tp = sum(v.get("T", 0) for k, v in out.items() if k != "CONTROL")
        out["CONTROL"]["estimated_missed_defects"] = round(est, 3) if can_est else None
        if can_est and (alert_tp + est) > 0:
            out["CONTROL"]["recall_estimate"] = round(alert_tp / (alert_tp + est), 4)
            out["CONTROL"]["recall_estimate_note"] = "HT 加权近似；未标/? 不计，无严格置信区间"
        else:
            out["CONTROL"]["recall_estimate"] = None
    return out


def _all_items(assets):
    return [it for a in assets for it in a["items"]]


def _read_report_context(report_path, report_doc=None):
    d = report_doc if report_doc is not None else _read_report(report_path)
    levels = {c.get("code"): c.get("level") for c in d.get("checks", [])
              if isinstance(c, dict)}
    want = ("PART_WARN", "PART_SUSPECT", "BURIED_SHEET",
            "SELF_INTERSECT", "WELD_STUCK")
    return {"verdict": d.get("verdict"), "report_levels": {
        k: levels.get(k) for k in want if k in levels}}


def find_report_assets(reports_dir, asset_root):
    out = []
    for p in sorted(Path(reports_dir).glob("*/*_g1gate.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        f = d.get("file")
        if not f:
            continue
        cand = Path(asset_root) / f
        if str(cand).lower().endswith((".obj", ".glb")) and cand.exists():
            out.append((str(cand), str(p)))
    seen, uniq = set(), []
    for src, rep in out:
        if src not in seen:
            seen.add(src)
            uniq.append((src, rep))
    return uniq


def build_sheet(reports_dir, asset_root, labels=None, limit=0,
                control_seed=DEFAULT_CONTROL_SEED, self_intersect=True):
    assets = []
    pairs = find_report_assets(reports_dir, asset_root)
    if limit:
        pairs = pairs[:limit]
    for idx, (src, rep) in enumerate(pairs):
        a = extract_asset(src, rep, control_seed=control_seed,
                          self_intersect=self_intersect)
        a.update(_read_report_context(rep))
        si = a.get("self_intersect") or {}
        lv = (a.get("report_levels") or {}).get("SELF_INTERSECT")
        if si.get("source") == "rerun" and lv is not None:
            a["si_report_consistent"] = ((lv == "BLOCKED")
                                         == ((si.get("bands") or {}).get("deep", 0) > 0))
        else:
            a["si_report_consistent"] = None
        assets.append(a)
        print("[%d/%d] %s（%d 候选）" % (idx + 1, len(pairs), Path(src).name, len(a["items"])))
    items = _all_items(assets)
    labels = labels or {}
    for it in items:
        lbl = labels.get(it["id"])
        if lbl is not None:
            if lbl not in VALID_LABELS:
                raise ValueError(f"未知标注 {lbl!r}（id={it['id']}）")
            it["label"] = lbl
    return {"experiment": EXPERIMENT, "version": 2, "assets": assets,
            "control_seed": int(control_seed),
            "control_design": "stratified_bernoulli(size_bucket,topo)",
            "counts": {
                "assets": len(assets),
                "part_alerts": sum(1 for it in items if it["rule"].startswith("PART_")),
                "buried_alerts": sum(1 for it in items if it["rule"] == "BURIED_SHEET"),
                "self_intersect_alerts": sum(1 for it in items
                                             if it["rule"] == "SELF_INTERSECT"),
                "weld_alerts": sum(1 for it in items if it["rule"] == "WELD_STUCK"),
                "control_parts": sum(1 for it in items if it["rule"] == "CONTROL"),
                "si_report_disagreements": sum(
                    1 for a in assets if a.get("si_report_consistent") is False),
            },
            "label_summary": score_alert_items(items, labels) if labels else None}


def to_markdown(doc):
    c = doc["counts"]
    lines = ["# 白模候选证据标注表（逐件/逐对/逐处）", "",
             "- 入口：`diagnostics/experiment/whitebox_label_sheet.py`（只读）",
             "- 资产 %d；逐件提醒 %d；埋入对 %d；自交事件 %d；焊接缝对 %d；未提醒对照 %d；"
             "自交重跑与旧报告判级不一致 %d 个资产" % (
                 c["assets"], c["part_alerts"], c["buried_alerts"],
                 c.get("self_intersect_alerts", 0), c.get("weld_alerts", 0),
                 c.get("control_parts", 0), c.get("si_report_disagreements", 0)),
             "- 标注口径：`T` = 确认目标缺陷；`A` = 合理结构（规则误报）；`?` = 证据不足。"
             "标签写入 JSON 或外部 labels 文件后用 `--labels` 计分。",
             "- CONTROL：固定种子 `%s`，按「面数档位 × 拓扑类型」分层 Bernoulli 随机抽查；"
             "每层总体/抽中/抽样概率见 JSON `control_strata`。加权漏检为 HT 估计，非严格置信区间。" % (
                 doc.get("control_seed")),
             "- SELF_INTERSECT 为全量重跑后的深穿事件（无深穿资产列中档前 %d 条）；"
             "WELD_STUCK 仅对报告判 BLOCKED 的资产列 0.5mm 距离焊可合并的分件缝对。" % SI_MID_TOP,
             ""]
    if doc.get("label_summary"):
        lines += ["## 标注计分（T / (T+A)）", "",
                  "| 规则 | T | A | ? | 未标 | 精确率 |", "|---|---|---|---|---|---|"]
        for rule, rec in doc["label_summary"].items():
            if rule == "CONTROL":
                est = rec.get("estimated_missed_defects")
                recall = rec.get("recall_estimate")
                extra = "漏检 %d" % rec.get("missed_defects", rec["T"])
                if est is not None:
                    extra += "；估计漏检 %s" % est
                if recall is not None:
                    extra += "；召回≈%.1f%%" % (recall * 100)
                prec = extra
            elif rec["precision"] is None:
                prec = "-"
            else:
                prec = "%.1f%%" % (rec["precision"] * 100)
            lines.append("| %s | %d | %d | %d | %d | %s |" % (
                rule, rec["T"], rec["A"], rec["?"], rec["unlabeled"], prec))
        lines.append("")
    for a in doc["assets"]:
        lines.append("## %s" % a["key"])
        ctx = a.get("report_levels") or {}
        frac = a.get("control_sampling_fraction")
        frac_txt = "-" if frac is None else "%.0f%%" % (frac * 100)
        si = a.get("self_intersect") or {}
        wd = a.get("weld_stuck") or {}
        extra = []
        if si:
            bands = si.get("bands") or {}
            extra.append("SI 深穿%s/中%s（%s）" % (
                bands.get("deep", 0), bands.get("mid", 0), si.get("source")))
            if a.get("si_report_consistent") is False:
                extra.append("SI重跑与旧报告判级不一致（报告%s/重跑深%s）" % (
                    (a.get("report_levels") or {}).get("SELF_INTERSECT"),
                    bands.get("deep", 0)))
        if wd.get("triggered"):
            extra.append("WELD 0.5mm 缝 %s 处，件数 %s→%s" % (
                wd.get("seam_pairs", 0), wd.get("components_before"),
                wd.get("components_after_0p5mm")))
        lines.append("判词 %s；报告行 %s；候选 %d 条；未提醒件抽查 %s/%s（观测 %s，p=%s）；%s" % (
            a.get("verdict"), json.dumps(ctx, ensure_ascii=False), len(a["items"]),
            len(a.get("control_parts") or []), a.get("parts_total", 0), frac_txt,
            ("%.3f" % a.get("control_sampling_probability")) if a.get("control_sampling_probability") is not None else "-",
            "；".join(extra) or "无额外判据摘要"))
        if not a["items"]:
            lines.append("（无当前提醒候选）")
            lines.append("")
            continue
        lines += ["", "| 标注 | 编号 | 规则 | 分件/对/面 | 读数 | 位置 |",
                  "|---|---|---|---|---|---|"]
        for it in a["items"]:
            rule = it["rule"]
            if rule == "CONTROL":
                who = "#%s" % it["part"]
                reading = "未提醒抽查；%s；%s 面/%s 顶点；p=%s" % (
                    it.get("reason") or it.get("severity"), it.get("faces"),
                    it.get("verts"), it.get("sampling_probability"))
                pos = "@(%s)" % ",".join(str(x) for x in (it.get("center") or [])) if it.get("center") else "-"
            elif rule == "BURIED_SHEET":
                who = "#%s→#%s" % (it["source_part"], it["target_shell"])
                reading = "埋入 %.0f%%，源 %s 三角" % (
                    it["fraction"] * 100, it.get("source_triangles"))
                pos = "@(%s)" % ",".join(str(x) for x in it["center"])
            elif rule == "SELF_INTERSECT":
                parts = it.get("parts") or []
                who = "/".join("#%s" % p for p in parts) if parts else "-"
                reading = "%s；%s；pen %s mm；out %s mm；面 %s×%s" % (
                    it.get("band"), it.get("type"), it.get("pen_mm"),
                    it.get("out_mm"), it.get("face_a"), it.get("face_b"))
                pos = ("@(%s)" % ",".join(str(x) for x in it["position"])
                       if it.get("position") else "-")
            elif rule == "WELD_STUCK":
                who = "#%s↔#%s" % (it["part_a"], it["part_b"])
                reading = "0.5mm 缝距 %s mm；%s 面/%s 面" % (
                    it.get("gap_mm"), it.get("part_a_faces"), it.get("part_b_faces"))
                pos = "@(%s)" % ",".join(str(x) for x in it["position"])
            else:
                who = "#%s" % it["part"]
                reading = "%s；%s 面/%s 顶点；%s" % (
                    it["reason"], it.get("faces"), it.get("verts"), it.get("topo"))
                pos = "@(%s)" % ",".join(str(x) for x in (it.get("center") or [])) if it.get("center") else "-"
            lines.append("| %s | `%s` | %s | %s | %s | %s |" % (
                it.get("label") or "T/A/?", it["id"], rule, who, reading, pos))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="白模候选证据标注表与精确率计分（只读）")
    ap.add_argument("--reports", default=DEFAULT_REPORTS)
    ap.add_argument("--asset-root", default=DEFAULT_ASSET_ROOT)
    ap.add_argument("--labels", default=None, help="JSON: {candidate_id: 'T'|'A'|'?'}")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--control-seed", type=int, default=DEFAULT_CONTROL_SEED,
                    help="CONTROL 分层随机抽查种子")
    ap.add_argument("--no-self-intersect", action="store_true",
                    help="跳过全量自交重跑（仅保留其它规则，生成速度更快）")
    ap.add_argument("--json", default=None)
    ap.add_argument("--md", default=None)
    a = ap.parse_args(argv)
    labels = {}
    if a.labels:
        labels = json.loads(Path(a.labels).read_text(encoding="utf-8"))
    doc = build_sheet(a.reports, a.asset_root, labels=labels, limit=a.limit,
                      control_seed=a.control_seed,
                      self_intersect=not a.no_self_intersect)
    if a.json:
        from proc_io import write_json
        write_json(a.json, doc, indent=1)
        print("json → %s" % a.json)
    if a.md:
        Path(a.md).write_text(to_markdown(doc), encoding="utf-8")
        print("md → %s" % a.md)
    print("assets=%d part_alerts=%d buried_alerts=%d self_intersect_alerts=%d "
          "weld_alerts=%d control_parts=%d" % (
              doc["counts"]["assets"], doc["counts"]["part_alerts"],
              doc["counts"]["buried_alerts"],
              doc["counts"]["self_intersect_alerts"],
              doc["counts"]["weld_alerts"], doc["counts"]["control_parts"]))
    if doc.get("label_summary"):
        for rule, rec in doc["label_summary"].items():
            if rule == "CONTROL":
                prec = "missed=%d est=%s recall=%s" % (
                    rec.get("missed_defects", rec["T"]),
                    rec.get("estimated_missed_defects"), rec.get("recall_estimate"))
            else:
                prec = "-" if rec["precision"] is None else "%.1f%%" % (rec["precision"] * 100)
            print("%-14s T=%d A=%d ?=%d 未标=%d precision=%s" % (
                rule, rec["T"], rec["A"], rec["?"], rec["unlabeled"], prec))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())