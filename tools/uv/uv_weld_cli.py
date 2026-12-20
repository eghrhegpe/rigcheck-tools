# -*- coding: utf-8 -*-
"""uv_weld_cli.py — 增量缝焊命令行入口与 OBJ 加载 helper。"""
import os
from tools.uv.uv_weld_topology import facade_attr, resolve_corner_pairs
from tools.uv.uv_weld_metrics import _legal_on_faces, seam_cut_length_mm
from tools.uv.uv_weld_orch import incremental_seam_weld


def _load_uv_obj(path):
    from core import uv_semantic_core as core
    return core.load_obj(path)


def main(argv=None):
    """命令行：对单个 OBJ + 3D 切口边 JSON 跑一次增量缝合，输出候选 OBJ/JSON 报告。

    用法：
      python3 -m uv.uv_incremental_weld --obj in.obj --cut-edges cut.json \
          --rings 4 --max-rings 8 --out-obj candidate.obj --report report.json
    切口边为 0-based 3D 顶点索引列表 [[u,v], ...]（也接受 {"cut_edges": [...]}）。
    `--cut-edges` 省略时跑零切缝修改对照（不输出新 UV）。绝不覆盖输入 OBJ。
    """
    import argparse
    import json
    ap = argparse.ArgumentParser()
    ap.add_argument("--obj", required=True)
    ap.add_argument("--cut-edges", default=None)
    ap.add_argument("--rings", type=int, default=4, help="0/省略语义见 --full-island")
    ap.add_argument("--full-island", action="store_true")
    ap.add_argument("--max-rings", type=int, default=8)
    ap.add_argument("--preserve", type=float, default=0.15)
    ap.add_argument("--iterations", type=int, default=6)
    ap.add_argument("--distortion-tol", type=float, default=0.02)
    ap.add_argument("--out-obj", default=None)
    ap.add_argument("--report", default=None)
    args = ap.parse_args(argv)
    V, VT, F, FT = _load_uv_obj(args.obj)
    cut = None
    if args.cut_edges:
        with open(args.cut_edges, encoding="utf-8") as fh:
            raw = json.load(fh)
        cut = raw.get("cut_edges", []) if isinstance(raw, dict) else raw
        cut = [tuple(int(x) for x in e[:2]) for e in cut]
        pairs = resolve_corner_pairs(F, FT, cut)
    else:
        pairs = []
    rings = None if args.full_island else args.rings
    res = incremental_seam_weld(V, VT, F, FT, pairs, rings=rings,
                                max_rings=(None if args.full_island else args.max_rings),
                                preserve=args.preserve, iterations=args.iterations,
                                distortion_tol=args.distortion_tol)
    report = dict(res["report"])
    report["status"] = res["status"]
    report["cut_edges"] = len(cut) if cut is not None else 0
    report["cut_length_mm"] = round(seam_cut_length_mm(V, cut), 3) if cut else 0.0
    report["input"] = os.path.abspath(args.obj)
    report["mode"] = ("zero_cut_control" if not pairs else
                      ("full_island" if args.full_island else f"local_{args.rings}_ring"))
    if res["status"] in ("WELDED", "LEGAL_OPTIMIZED") and args.out_obj:
        if os.path.abspath(args.out_obj) == os.path.abspath(args.obj):
            raise SystemExit("refusing to overwrite input OBJ")
        from tools.uv import uv_legalize as lg
        attr_info = lg.write_uv_obj_preserving(args.obj, args.out_obj, V, res["VT"], F, res["FT"], V, F)
        report["normals_preserved"] = attr_info["normals_preserved"]
        report["metadata_preserved"] = attr_info["metadata_preserved"]
        V2, VT2, F2, FT2 = _load_uv_obj(args.out_obj)
        rok, rinfo = facade_attr("tools.uv.uv_incremental_weld", "_legal_on_faces", _legal_on_faces)(V2, VT2, F2, FT2, list(range(len(F2))))
        report["output"] = os.path.abspath(args.out_obj)
        report["reload_legal"] = bool(rok)
        report["reload_audit"] = rinfo
    if args.report:
        from proc_io import write_json
        write_json(args.report, report, indent=2, allow_nan=True)
    print(json.dumps({k: report.get(k) for k in
                      ("status", "reason", "mode", "pairs", "rings_used", "expanded",
                       "original_legal", "final_legal", "reload_legal")},
                     ensure_ascii=False))
    return 0 if res["status"] in ("WELDED", "LEGAL_UNCHANGED", "LEGAL_OPTIMIZED") else 2
