# -*- coding: utf-8 -*-
"""uv_weld_matrix.py — 合法初值增量切口缝合法 A0–C1 对照矩阵运行器。

固定同一份 OBJ / 同一大岛，逐个实验只改切口范围、初值、优化区域或算法开关，
绝不覆盖输入文件。合法性/畸变口径全部复用 uv.uv_incremental_weld 与 uv.uv_injectivity。

实验（对应用户评审矩阵）：
  A0 原切口不变，原始 UV，不优化（基线）
  A1 原切口不变，原始 UV，局部环优化（零切缝修改对照，应逐值不动）
  A2 原切口不变，原始 UV，全岛优化（零切缝修改对照）
  B1 191mm 切口，原始 UV，局部 2-ring
  B2 500mm 切口，原始 UV，局部 2-ring
  B3 500mm 切口，原始 UV，局部 4-ring
  B4 500mm 切口，原始 UV，局部 8-ring
  B5 500mm 切口，原始 UV，自适应区域（从 2-ring 起按非法/畸变自动扩环）
  C1 500mm 切口，原始 UV，全岛优化
用法：
  python3 -m uv.uv_weld_matrix --out matrix.json
    （默认读取 paths.uv_weld_reference_manifest() 指向的本机固定参照物；
      可用 --reference manifest.json 或环境变量 RIGCHECK_UV_WELD_REFERENCE 覆盖路径）
  python3 -m uv.uv_weld_matrix --obj island.obj --cut-edges cut.json --out matrix.json
    （显式指定 OBJ / 切口边；cut.json = [[u,v],...] 0-based 3D 顶点边或 {"cut_edges": [...]}）
  可另给 --short-cut-edges。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(_HERE)
for _p in (_REPO, _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from tools.uv import uv_incremental_weld as W  # noqa: E402
from tools.uv import uv_weld_reference as R  # noqa: E402
import paths  # noqa: E402


def _load_obj(path):
    from core import uv_semantic_core as core
    return core.load_obj(path)


def _edges(raw):
    if isinstance(raw, dict):
        raw = raw.get("cut_edges", [])
    return [tuple(int(x) for x in e[:2]) for e in raw]


def prefix_cut_by_length(V, cut_edges, target_mm=191.0):
    """沿输入切口边顺序累加 3D 长度，取不超过/最近 target_mm 的连续前缀。"""
    V = np.asarray(V, float)
    acc = 0.0
    out = []
    for e in cut_edges:
        L = float(np.linalg.norm(V[int(e[0])] - V[int(e[1])])) * 1000.0
        # 取累计长度最接近 target 的连续前缀（至少一条边；超过后不再回退）
        if out and abs(acc + L - target_mm) >= abs(acc - target_mm):
            break
        out.append((int(e[0]), int(e[1])))
        acc += L
    return out, acc


def _audit_legal(V, VT, F, FT):
    ok, info = W._legal_on_faces(V, VT, F, FT, list(range(len(F))))
    return bool(ok), info


def _parse_options(fn_name, defaults, opts):
    extra = [key for key in opts if key not in defaults]
    if extra:
        raise TypeError(f"{fn_name}() unknown option(s): {', '.join(sorted(extra))}")
    return {**defaults, **opts}


def _rounded_distortion(cand, ref, F, FT):
    """畸变统计统一保留 8 位；非 float 字段原样保留。"""
    return {k: round(v, 8) if isinstance(v, float) else v
            for k, v in W._distortion(cand, ref, W._triangles(F, FT)).items()}


def _zero_cut_status(ok, info, delta):
    if not ok:
        return "REJECT_FLIP" if info.get("flipped") or info.get("degenerate") else "REJECT_OVERLAP"
    return "LEGAL_UNCHANGED" if delta < 1e-8 else "LEGAL_OPTIMIZED"


def _zero_cut_control(mesh, rings=None):
    """A1/A2：不闭合切口，仅真实运行 ARAP+preserve 求解器；记录位移与合法性。"""
    V, VT, F, FT = mesh
    n_vt = len(VT)
    if rings is None:
        movable = list(range(n_vt))
    else:
        # 局部对照以切口两端顶点为种子；无切口边时退化为全岛
        seeds = list(range(n_vt))
        movable = W.region_geodesic_rings(F, FT, seeds, rings)
    cand = W.solve_local_uv(VT, VT, F, FT, movable, seam_pairs=[], seam_strength=0.0,
                            preserve=0.15, iterations=8)
    ok, info = _audit_legal(V, cand, F, FT)
    delta = float(np.max(np.abs(cand - VT))) if n_vt else 0.0
    status = _zero_cut_status(ok, info, delta)
    return cand, status, {"legal": bool(ok), "audit": info,
                          "delta_max": delta, "movable": len(movable),
                          "status": status, "reason": "zero_cut_control"}


def _baseline_row(base, mesh, t0):
    """A0：原切口/原 UV 的合法性基线。"""
    V, VT, F, FT = mesh
    ok, info = _audit_legal(V, VT, F, FT)
    base.update({"status": "LEGAL_UNCHANGED" if ok else "REJECT_ORIGINAL_INVALID",
                 "reason": "baseline_no_optimization", "legal": bool(ok), "audit": info,
                 "distortion": _rounded_distortion(VT, VT, F, FT),
                 "runtime_s": round(time.time() - t0, 3)})
    return base


def _zero_cut_row(base, mesh, name, pairs, t0):
    """A1/A2：零切缝修改对照行；A1 有切口时只动切口邻近 2-ring，否则退化为全岛。"""
    V, VT, F, FT = mesh
    if name == "A1" and pairs:
        seeds = sorted({t for p in pairs for t in p})
        movable = W.region_geodesic_rings(F, FT, seeds, 2)
        cand = W.solve_local_uv(VT, VT, F, FT, movable, seam_pairs=[], seam_strength=0.0,
                                preserve=0.15, iterations=8)
        ok, info = _audit_legal(V, cand, F, FT)
        delta = float(np.max(np.abs(cand - VT)))
        status = _zero_cut_status(ok, info, delta)
        rep = {"legal": bool(ok), "audit": info, "delta_max": delta,
               "movable": len(movable), "status": status, "reason": "zero_cut_local_control"}
    else:
        cand, status, rep = _zero_cut_control(mesh, rings=None)
    base.update(rep)
    base["distortion"] = _rounded_distortion(cand, VT, F, FT)
    base["runtime_s"] = round(time.time() - t0, 3)
    return base


def _weld_row(base, mesh, pairs, opts, t0):
    """B1–B5 / C1：缝合求解并收口报告字段。"""
    V, VT, F, FT = mesh
    rings, max_rings, full_island = opts["rings"], opts["max_rings"], opts["full_island"]
    if full_island:
        rings_arg, max_rings_arg = None, None
        mode = "full_island"
    else:
        rings_arg, max_rings_arg = int(rings), (None if max_rings is None else int(max_rings))
        mode = f"local_{rings}_ring" if max_rings_arg == rings else f"adaptive_from_{rings}_ring"
    res = W.incremental_seam_weld(V, VT, F, FT, pairs, rings=rings_arg,
                                  max_rings=max_rings_arg, iterations=6)
    rep = res["report"]
    base.update({
        "mode": mode, "rings": rings_arg, "max_rings": max_rings_arg,
        "status": res["status"], "reason": rep.get("reason"),
        "legal": bool(rep.get("final_legal")) if res["status"] == "WELDED" else None,
        "final_audit": rep.get("final_audit"),
        "distortion_before": rep.get("distortion_before"),
        "distortion_after": rep.get("distortion_after"),
        "final_distortion": rep.get("final_distortion"),
        "rigid_prealign": rep.get("rigid_prealign"),
        "rigid_prealign_alpha": (rep.get("rigid_prealign") or {}).get("accepted_alpha"),
        "seam_uv_gap_initial": rep.get("seam_uv_gap_initial"),
        "seam_uv_gap_before_merge": rep.get("seam_uv_gap_before_merge"),
        "accepted_steps": rep.get("accepted_steps"),
        "expanded": rep.get("expanded"),
        "rings_used": rep.get("rings_used"),
        "runtime_s": round(time.time() - t0, 3),
        "original_legal": rep.get("original_legal"),
    })
    return (res if res["status"] == "WELDED" else None), base


_EXPERIMENT_DEFAULTS = {"cut_override": None, "rings": 2, "max_rings": 8, "full_island": False}
_MATRIX_DEFAULTS = {"short_cut": None, "experiments": None, "save_obj_dir": None,
                    "obj_stem": "uv", "src_path": None}


def run_experiment(V, VT, F, FT, cut_edges, name, **opts):
    """运行单个对照实验；选项 cut_override/rings/max_rings/full_island 均走关键字。"""
    o = _parse_options("run_experiment", _EXPERIMENT_DEFAULTS, opts)
    t0 = time.time()
    cut = list(cut_edges if o["cut_override"] is None else o["cut_override"])
    pairs = W.resolve_corner_pairs(F, FT, cut)
    base = {
        "experiment": name,
        "cut_edges": len(cut),
        "cut_length_mm": round(W.seam_cut_length_mm(V, cut), 3),
        "pairs": len(pairs),
        "faces": len(F),
    }
    mesh = (V, VT, F, FT)
    if name == "A0":
        return None, _baseline_row(base, mesh, t0)
    if name in ("A1", "A2"):
        return None, _zero_cut_row(base, mesh, name, pairs, t0)
    return _weld_row(base, mesh, pairs, o, t0)


def run_matrix(V, VT, F, FT, cut_edges, **opts):
    """运行 A0–C1 对照矩阵；short_cut/experiments/save_obj_dir/obj_stem/src_path 走关键字。"""
    o = _parse_options("run_matrix", _MATRIX_DEFAULTS, opts)
    short_cut, experiments = o["short_cut"], o["experiments"]
    save_obj_dir, obj_stem, src_path = o["save_obj_dir"], o["obj_stem"], o["src_path"]
    exp_names = experiments or ["A0", "A1", "A2", "B1", "B2", "B3", "B4", "B5", "C1"]
    derived_short, short_mm = prefix_cut_by_length(V, cut_edges, 191.0)
    if short_cut is not None:
        derived_short = list(short_cut)
        short_mm = W.seam_cut_length_mm(V, derived_short)
    specs = {
        "A0": dict(),
        "A1": dict(),
        "A2": dict(),
        "B1": dict(cut_override=derived_short, rings=2, max_rings=2),
        "B2": dict(rings=2, max_rings=2),
        "B3": dict(rings=4, max_rings=4),
        "B4": dict(rings=8, max_rings=8),
        "B5": dict(rings=2, max_rings=1024),
        "C1": dict(full_island=True),
    }
    rows = []
    for name in exp_names:
        if name not in specs:
            raise ValueError(f"unknown experiment {name}")
        res, row = run_experiment(V, VT, F, FT, cut_edges, name, **specs[name])
        if save_obj_dir and res is not None:
            os.makedirs(save_obj_dir, exist_ok=True)
            out = os.path.join(save_obj_dir, f"{obj_stem}_{name}.obj")
            from tools.uv import uv_legalize as lg
            if src_path is not None:
                lg.write_uv_obj_preserving(src_path, out, V, res["VT"], F, res["FT"], V, F)
            else:
                lg.write_uv_obj(out, V, res["VT"], F, res["FT"])
            row["out_obj"] = os.path.abspath(out)
        rows.append(row)
    summary = {
        "faces": len(F), "vt": len(VT), "cut_length_mm": round(W.seam_cut_length_mm(V, cut_edges), 3),
        "short_cut_length_mm": round(float(short_mm), 3), "short_cut_edges": len(derived_short),
        "experiments": rows,
        "note": "合成/实际输入由调用方决定；本运行器只做同一资产上的对照，不改写输入。",
    }
    return summary


def fmt_table(summary):
    lines = ["| 实验 | 切口mm | 区域 | 状态 | 合法 | 最终p99/max | 预对齐α | 扩环 | 耗时s |",
             "|---|---:|---|---|---|---:|---:|---:|---:|"]
    for r in summary["experiments"]:
        dist = r.get("final_distortion") or r.get("distortion") or r.get("distortion_after") or {}
        p99 = dist.get("p99")
        mx = dist.get("max")
        ds = (f"{p99:.3f}/{mx:.3f}" if isinstance(p99, (int, float)) and isinstance(mx, (int, float)) else "—")
        reg = r.get("mode") or ("baseline" if r["experiment"] == "A0" else "zero_cut")
        legal = "—" if r.get("legal") is None else ("是" if r.get("legal") else "否")
        lines.append("| %s | %.1f | %s | %s | %s | %s | %s | %s | %.2f |" % (
            r["experiment"], r.get("cut_length_mm", 0.0), reg, r.get("status"), legal, ds,
            ("%.2f" % r["rigid_prealign_alpha"]) if isinstance(r.get("rigid_prealign_alpha"), (int, float)) else "—",
            str(r.get("expanded")) if r.get("expanded") is not None else "—",
            r.get("runtime_s", 0.0)))
    return "\n".join(lines)


def _resolve_inputs(args):
    """统一解析「参照物 manifest 默认入口」与显式 OBJ/切口参数。"""
    ref_meta = None
    ref_manifest = None
    obj_path, cut_path, short_path = args.obj, args.cut_edges, args.short_cut_edges
    if bool(obj_path) != bool(cut_path):
        raise SystemExit("--obj and --cut-edges must be provided together")
    if not obj_path:
        manifest = args.reference or str(paths.uv_weld_reference_manifest())
        if args.reference and os.path.isdir(manifest):
            manifest = os.path.join(manifest, "manifest.json")
        if not os.path.isfile(manifest):
            raise SystemExit("UV 参照物 manifest 不存在: %s（设置 RIGCHECK_UV_WELD_REFERENCE 或传 --reference/--obj）" % manifest)
        ref = R.load_manifest(manifest)
        if not ref["obj"] or not ref["cut_edges"] or not os.path.isfile(ref["obj"]) or not os.path.isfile(ref["cut_edges"]):
            raise SystemExit("UV 参照物 manifest 文件缺失: %s" % manifest)
        obj_path, cut_path = ref["obj"], ref["cut_edges"]
        ref_meta, ref_manifest = ref["meta"], ref["manifest"]
        if short_path is None:
            short_path = ref["short_cut_edges"]
    elif args.reference:
        raise SystemExit("--reference cannot be combined with --obj/--cut-edges")
    return obj_path, cut_path, short_path, ref_meta, ref_manifest


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--reference", default=None,
                    help="参照物 manifest.json 或其目录；省略时走 paths.uv_weld_reference_manifest()")
    ap.add_argument("--obj", default=None)
    ap.add_argument("--cut-edges", default=None, help="0-based 3D 顶点边 JSON")
    ap.add_argument("--short-cut-edges", default=None, help="B1 的 191mm 切口边 JSON；省略则按输入顺序累加到 191mm")
    ap.add_argument("--experiments", default="A0,A1,A2,B1,B2,B3,B4,B5,C1")
    ap.add_argument("--out", required=True)
    ap.add_argument("--save-obj-dir", default=None)
    args = ap.parse_args(argv)
    obj_path, cut_path, short_path, ref_meta, ref_manifest = _resolve_inputs(args)
    V, VT, F, FT = _load_obj(obj_path)
    with open(cut_path, encoding="utf-8") as fh:
        cut = _edges(json.load(fh))
    short = None
    if short_path:
        with open(short_path, encoding="utf-8") as fh:
            short = _edges(json.load(fh))
    summary = run_matrix(V, VT, F, FT, cut, short_cut=short,
                         experiments=[x.strip() for x in args.experiments.split(",") if x.strip()],
                         save_obj_dir=args.save_obj_dir,
                         obj_stem=os.path.splitext(os.path.basename(obj_path))[0],
                         src_path=obj_path)
    summary["input"] = os.path.abspath(obj_path)
    if ref_meta is not None:
        summary["reference"] = {
            "name": ref_meta.get("name"),
            "kind": ref_meta.get("kind"),
            "is_original_target": ref_meta.get("is_original_target"),
            "manifest": ref_manifest,
            "source": ref_meta.get("source"),
            "note": ref_meta.get("note"),
        }
    from proc_io import write_json
    write_json(args.out, summary, indent=1, allow_nan=True)
    print(fmt_table(summary))
    print("wrote " + args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
