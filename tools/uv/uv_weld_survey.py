# -*- coding: utf-8 -*-
"""uv_weld_survey.py — 对真实 UV 资产的所有跨岛切口对做全量排查。

用途：不仅看单个参照物上的 A0–C1，而是把整份 OBJ 的每条跨岛共享边按 UV 岛对分组，
逐对抽离成独立小网格（规范化重复 vt 后）并可选跑 `incremental_seam_weld`，
输出每对的切口长度、是否因抽离引入额外跨岛缝、预对齐/直接 snap/求解状态与失败原因。

不修改源资产；结果 JSON 记录源文件 sha256、岛数、切口对数、状态/原因计数与逐对明细。

用法：
  python3 -m uv.uv_weld_survey --obj source.obj --out survey.json
  python3 -m uv.uv_weld_survey --obj source.obj --out survey.json --max-faces 1200 --workers 4
  python3 -m uv.uv_weld_survey --obj source.obj --out survey.json --no-solver
"""
from __future__ import annotations

import argparse
import collections
import multiprocessing
import os
import sys
import time

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(_HERE)
for _p in (_REPO, _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core import uv_semantic_core as core  # noqa: E402
from tools.uv import uv_weld_reference as R  # noqa: E402
from tools.uv import uv_incremental_weld as W  # noqa: E402
import paths_hash  # noqa: E402
from proc_io import write_json  # noqa: E402

_SCAN_CTX = {}


def _preprocess_source(obj_path):
    """一次加载/焊点/标岛/扫缝，返回可被 fork 子进程继承的只读上下文。"""
    V, VT, F, FT = core.load_obj(obj_path)
    Vw, Fw = R.weld_mesh_vertices(V, F)
    keep = [i for i, f in enumerate(Fw) if len({int(v) for v in f}) >= 3]
    Fw = [Fw[i] for i in keep]
    FTw = [FT[i] for i in keep]
    labels, n_islands = R.face_island_labels(Vw, VT, Fw, FTw)
    recs = R.seam_edges(Vw, VT, Fw, FTw, labels)
    face_lists = collections.defaultdict(list)
    for fi, lab in enumerate(labels):
        face_lists[lab].append(fi)
    by_pair = collections.defaultdict(list)
    for r in recs:
        by_pair[tuple(sorted(r["islands"]))].append(r)
    return {
        "src_path": os.path.abspath(obj_path),
        "sha256": paths_hash.file_digest(obj_path),
        "V": Vw, "VT": np.asarray(VT, float), "F": Fw, "FT": [list(t) for t in FTw],
        "labels": labels, "n_islands": int(n_islands),
        "face_lists": {int(k): list(v) for k, v in face_lists.items()},
        "by_pair": {tuple(p): list(rs) for p, rs in by_pair.items()},
        "recs": recs,
        "faces_raw": len(F), "vertices_raw": len(V),
    }


def _extract_pair_patch(ctx, pair):
    """按源岛对抽离小网格并规范化 vt；返回 (V2, VT2, F2, FT2, post_recs)。"""
    face_ids = []
    for lab in pair:
        face_ids.extend(ctx["face_lists"].get(int(lab), ()))
    face_ids.sort()
    C = ctx
    V, VT, F, FT = C["V"], C["VT"], C["F"], C["FT"]
    used_v = sorted({int(v) for fi in face_ids for v in F[fi]})
    used_vt = sorted({int(t) for fi in face_ids for t in FT[fi]})
    vm = {old: i for i, old in enumerate(used_v)}
    tm = {old: i for i, old in enumerate(used_vt)}
    V2 = V[used_v].copy()
    VT2 = VT[used_vt].copy()
    F2 = [[vm[int(v)] for v in F[fi]] for fi in face_ids]
    FT2 = [[tm[int(t)] for t in FT[fi]] for fi in face_ids]
    VT2, FT2 = R.canonicalize_uv_corners(V2, VT2, F2, FT2)
    lab2, _n2 = R.face_island_labels(V2, VT2, F2, FT2)
    post_recs = R.seam_edges(V2, VT2, F2, FT2, lab2)
    return V2, VT2, F2, FT2, post_recs


def _record_post_seams(row, post_recs, pre_edges, pre_length_mm):
    """记录抽离后切口统计并返回供求解器使用的边列表。"""
    post_len = float(sum(r["length_mm"] for r in post_recs))
    row["post_cut_edges"] = int(len(post_recs))
    row["post_cut_length_mm"] = round(post_len, 3)
    row["extra_cut_edges"] = int(len(post_recs) - pre_edges)
    row["extra_cut_length_mm"] = round(post_len - float(pre_length_mm), 3)
    row["extra_seams"] = bool(len(post_recs) != pre_edges)
    return [tuple(sorted(r["edge"])) for r in post_recs]


def _solve_patch(mesh, pairs, opts, t0):
    """对单个岛对调用增量缝合法并收口 solver 报告字段。"""
    V2, VT2, F2, FT2 = mesh
    res = W.incremental_seam_weld(
        V2, VT2, F2, FT2, pairs,
        rings=opts.get("rings", 2),
        max_rings=opts.get("max_rings", 2),
        iterations=opts.get("iterations", 6),
    )
    rep = res.get("report") or {}
    pre = rep.get("rigid_prealign") or {}
    snap = rep.get("prealign_snap") or {}
    dist = rep.get("final_distortion") or {}
    rejected = rep.get("rejected") or []
    last_rej = rejected[-1] if rejected else {}
    return {
        "status": res.get("status"),
        "reason": rep.get("reason"),
        "prealign_alpha": pre.get("accepted_alpha"),
        "prealign_gap_before": pre.get("gap_before"),
        "prealign_gap_after": pre.get("gap_after"),
        "prealign_rotation_deg": pre.get("rotation_deg"),
        "prealign_placement_split": pre.get("placement_split"),
        "snap_legal": snap.get("legal"),
        "snap_distortion_ok": snap.get("distortion_ok"),
        "snap_closure_mode": snap.get("closure_mode"),
        "snap_gap_before_merge": snap.get("gap_before_merge"),
        "accepted_steps": rep.get("accepted_steps"),
        "expanded": rep.get("expanded"),
        "rings_used": rep.get("rings_used"),
        "last_reject_code": last_rej.get("code"),
        "final_legal": rep.get("final_legal"),
        "final_closure_mode": rep.get("final_closure_mode"),
        "final_closure_relaxed": rep.get("final_closure_relaxed"),
        "final_closure_base": rep.get("final_closure_base"),
        "prealign_fallback": rep.get("prealign_fallback"),
        "final_p99": dist.get("p99"),
        "final_max": dist.get("max"),
        "final_area_p99": dist.get("area_p99"),
        "runtime_s": round(time.time() - t0, 3),
    }


def _run_one(task):
    """worker：对单个岛对做抽离与可选求解，返回精简结果行。"""
    pair, pre_edges, pre_length_mm, opts = task
    C = _SCAN_CTX
    face_count = len(C["face_lists"].get(int(pair[0]), ())) + len(C["face_lists"].get(int(pair[1]), ()))
    row = {
        "islands": [int(pair[0]), int(pair[1])],
        "faces": int(face_count),
        "pre_cut_edges": int(pre_edges),
        "pre_cut_length_mm": round(float(pre_length_mm), 3),
    }
    max_faces = int(opts.get("max_faces", 1200))
    run_solver = bool(opts.get("run_solver", True))
    if not run_solver:
        row["solver"] = {"status": "SKIPPED_NO_SOLVER"}
        return row
    if face_count > max_faces:
        row["solver"] = {"status": "SKIPPED_TOO_LARGE", "max_faces": max_faces}
        return row
    try:
        V2, VT2, F2, FT2, post_recs = _extract_pair_patch(C, pair)
    except Exception as ex:  # pragma: no cover - 防御性兜底，真实资产不应触发
        row["solver"] = {"status": "EXTRACT_ERROR", "error": repr(ex)}
        return row
    cut = _record_post_seams(row, post_recs, pre_edges, pre_length_mm)
    pairs = W.resolve_corner_pairs(F2, FT2, cut)
    row["corner_pairs"] = len(pairs)
    t0 = time.time()
    row["solver"] = _solve_patch((V2, VT2, F2, FT2), pairs, opts, t0)
    return row


def _counts(rows):
    status = collections.Counter()
    reason = collections.Counter()
    extra = 0
    for r in rows:
        s = r.get("solver") or {}
        status[str(s.get("status"))] += 1
        if s.get("reason") is not None:
            reason[str(s.get("reason"))] += 1
        if r.get("extra_seams"):
            extra += 1
    return {"total": len(rows), "by_status": dict(status.most_common()),
            "by_reason": dict(reason.most_common()), "extra_seam_pairs": extra}


_SURVEY_DEFAULTS = {
    "max_faces": 1200, "workers": 0, "rings": 2, "max_rings": 2,
    "iterations": 6, "run_solver": True, "limit": None, "min_faces": 0,
}


def _select_tasks(ctx, cfg):
    pairs_sorted = sorted(ctx["by_pair"].items(),
                          key=lambda kv: (-sum(r["length_mm"] for r in kv[1]), kv[0]))
    min_faces, limit = cfg["min_faces"], cfg["limit"]
    if min_faces:
        pairs_sorted = [
            (p, rs) for p, rs in pairs_sorted
            if len(ctx["face_lists"].get(int(p[0]), ())) + len(ctx["face_lists"].get(int(p[1]), ())) >= int(min_faces)
        ]
    if limit:
        pairs_sorted = pairs_sorted[:int(limit)]
    return [(p, len(rs), sum(r["length_mm"] for r in rs),
             {"max_faces": int(cfg["max_faces"]), "run_solver": bool(cfg["run_solver"]),
              "rings": int(cfg["rings"]), "max_rings": int(cfg["max_rings"]),
              "iterations": int(cfg["iterations"])})
            for p, rs in pairs_sorted]


def _execute_tasks(ctx, tasks, workers):
    global _SCAN_CTX
    _SCAN_CTX = ctx
    cpu = workers or max(1, min(4, (os.cpu_count() or 1) - 0))
    if cpu > 1 and len(tasks) > 1 and "fork" in multiprocessing.get_all_start_methods():
        mp = multiprocessing.get_context("fork")
        with mp.Pool(processes=cpu) as pool:
            rows = list(pool.imap_unordered(_run_one, tasks, chunksize=4))
    else:
        rows = [_run_one(t) for t in tasks]
    rows.sort(key=lambda r: (r["islands"][0], r["islands"][1]))
    return rows, cpu


def _build_summary(ctx, rows, cfg, cpu, t0):
    return {
        "kind": "uv_weld_real_seam_survey",
        "source": {
            "path": ctx["src_path"],
            "sha256": ctx["sha256"],
            "faces_raw": ctx["faces_raw"],
            "vertices_raw": ctx["vertices_raw"],
            "vertices_welded": int(len(ctx["V"])),
            "vt": int(len(ctx["VT"])),
            "uv_islands": ctx["n_islands"],
            "seam_edges": int(len(ctx["recs"])),
            "seam_pairs": len(ctx["by_pair"]),
        },
        "options": {"max_faces": int(cfg["max_faces"]), "min_faces": int(cfg["min_faces"]),
                    "rings": int(cfg["rings"]), "max_rings": int(cfg["max_rings"]),
                    "iterations": int(cfg["iterations"]), "run_solver": bool(cfg["run_solver"]),
                    "workers": int(cpu), "limit": cfg["limit"]},
        "counts": _counts(rows),
        "runtime_s": round(time.time() - t0, 3),
        "pairs": rows,
    }


def survey(obj_path, **opts):
    """扫描 obj 的所有跨岛共享边对；扫描选项全部走关键字，返回可 JSON 序列化的汇总。"""
    extra = set(opts) - set(_SURVEY_DEFAULTS)
    if extra:
        raise TypeError("uv_weld_survey.survey() unknown keyword(s): " + ", ".join(sorted(extra)))
    cfg = {**_SURVEY_DEFAULTS, **opts}
    t0 = time.time()
    ctx = _preprocess_source(obj_path)
    tasks = _select_tasks(ctx, cfg)
    rows, cpu = _execute_tasks(ctx, tasks, cfg["workers"])
    return _build_summary(ctx, rows, cfg, cpu, t0)


def main(argv=None):
    ap = argparse.ArgumentParser(description="全量扫描真实 UV 资产跨岛切口对")
    ap.add_argument("--obj", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-faces", type=int, default=1200)
    ap.add_argument("--min-faces", type=int, default=0)
    ap.add_argument("--workers", type=int, default=0)
    ap.add_argument("--rings", type=int, default=2)
    ap.add_argument("--max-rings", type=int, default=2)
    ap.add_argument("--iterations", type=int, default=6)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--no-solver", action="store_true")
    args = ap.parse_args(argv)
    out = survey(args.obj, max_faces=args.max_faces, workers=args.workers,
                 rings=args.rings, max_rings=args.max_rings,
                 iterations=args.iterations, run_solver=not args.no_solver,
                 limit=args.limit, min_faces=args.min_faces)
    write_json(args.out, out, indent=2, allow_nan=True)
    c = out["counts"]
    print("survey pairs=%d status=%s extra_seams=%d runtime=%.2fs out=%s" % (
        c["total"], c["by_status"], c["extra_seam_pairs"], out["runtime_s"], args.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())