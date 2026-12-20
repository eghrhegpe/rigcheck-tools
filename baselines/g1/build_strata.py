#!/usr/bin/env python3
"""build_strata.py — 从存量逐件读数生成 g1gate 的分层基线（只读，不重算几何）。

产出：_rigcheck/baselines/g1/strata.json（g1gate rev=2 消费）

两条口径（2026-12-08 定）：
1. **归组粒度是文件级**：一份 `*_parts.json` 折成一条，lineage 由该文件的合计读数派生
   （shells/faces/bnd 求和后判）。件级数字只进 `nm_ratio`/`hole_ratio` 的结点，不单独分线——
   否则一个 tripo 资产里混进的 1 壳 60k 配饰件会被误归混元层，8 件的层被一件就挪走。
2. **n<30 的层不外推分位**：混元层只有 8 份，P95/P99 与 max 同义。字段照给，另加
   `small_n`，判词只报 P50/max（g1gate.render 按这个键切）。

用法：python3 _rigcheck/baselines/g1/build_strata.py [--root /home/user/dev/AI-3d-model-library]
"""

import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__)))))
from proc_io import read_json, write_json  # noqa: E402
from paths_hash import LOGICAL_TOOL_PREFIX, REPORTS_DIRNAME, REPO_ROOT  # noqa: E402  仓库根/布局唯一事实源
import argparse
import glob
import json
import os

import numpy as np

Q = [0.0, 0.5, 0.75, 0.9, 0.95, 0.99, 1.0]
SMALL_N = 30


def lineage(shells, faces, bnd):
    """文件级产线猜测：只读读数，不读路径（路径会改名/搬仓）。

    v3：旧规则 `shells<=1 && faces>=45k && bnd==0` 双向误分类——把 1 壳 1.49M 面高模当混元，
    又把 2–5 壳的 59.9k 真混元件（茉子/芳乃校服、小春/芦花和服、独角兽常服）扔进 unknown。
    改用实测签名：闭合 + 面数贴 60k 档 + 壳数 ≤6。
    """
    if bnd == 0 and 55000 <= faces <= 65000 and shells <= 6:
        return "hunyuan_direct"
    if shells >= 20:
        return "tripo_split"
    return "unknown"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(REPO_ROOT))
    a = ap.parse_args()
    root = a.root
    out_path = os.path.join(root, LOGICAL_TOOL_PREFIX, "baselines", "g1", "strata.json")

    files, parts = [], []
    for p in glob.glob(os.path.join(root, LOGICAL_TOOL_PREFIX, REPORTS_DIRNAME, "part", "*", "*_parts.json")):
        d = read_json(p)
        ps = d.get("parts") or []
        if not ps:
            continue
        faces = sum(int(x.get("faces") or 0) for x in ps)
        shells = sum(int(x.get("shells") or 0) for x in ps)
        bnd = sum(int(x.get("boundary_edges") or 0) for x in ps)
        nm = sum(int(x.get("nonmanifold_edges") or 0) for x in ps)
        lin = lineage(shells, faces, bnd)
        files.append(dict(file=os.path.relpath(p, root), lineage=lin, faces=faces,
                          shells_per_1k=shells * 1000 / max(faces, 1),
                          bnd_per_1k=bnd * 1000 / max(faces, 1),
                          nm_per_1k=nm * 1000 / max(faces, 1)))
        for x in ps:
            parts.append(dict(lineage=lin,
                              nm_ratio=float(x.get("nm_ratio") or 0),
                              hole_ratio=float(x.get("hole_ratio") or 0)))

    out = {"version": 3, "built": "2026-12-08",
           "source": {"kind": "reports/part/*_parts.json", "files": len(files),
                      "parts": len(parts),
                      "note": "文件级折一条；只读存量读数，不重算几何"},
           "lineage_rules": {
               "hunyuan_direct": "文件合计：boundary_edges==0 且 55000<=faces<=65000 且 shells<=6（混元直出实测签名）",
               "tripo_split": "文件合计：shells>=20",
               "unknown": "其余（含焊后 1 壳的中模）"},
           "small_n_rule": f"n_files<{SMALL_N} 的层只报 P50/max，P95/P99 不外推",
           "lineages": {}}
    for lin in ("hunyuan_direct", "tripo_split", "unknown"):
        fs = [f for f in files if f["lineage"] == lin]
        ps = [p for p in parts if p["lineage"] == lin]
        if not fs:
            continue
        m = {}
        for key in ("shells_per_1k", "bnd_per_1k", "nm_per_1k"):
            vals = sorted(f[key] for f in fs)
            m[key] = {"p50": round(float(np.quantile(vals, .5)), 2),
                      "p95": round(float(np.quantile(vals, .95)), 2),
                      "p99": round(float(np.quantile(vals, .99)), 2),
                      "max": round(float(vals[-1]), 2)}
        for key in ("nm_ratio", "hole_ratio"):
            vals = sorted(p[key] for p in ps)
            m[key + "_knots"] = [round(float(np.quantile(vals, q)), 4) for q in Q]
        out["lineages"][lin] = {"files": len(fs), "parts": len(ps),
                                "small_n": len(fs) < SMALL_N, "metrics": m}

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    write_json(out_path, out, indent=1)
    print("→", out_path)
    for lin, v in out["lineages"].items():
        tag = "  (n<30，只报 P50/max)" if v["small_n"] else ""
        print(f"  {lin:<15} files {v['files']:>3} parts {v['parts']:>5} "
              f"nm p50/p95/max {v['metrics']['nm_per_1k']['p50']}/{v['metrics']['nm_per_1k']['p95']}"
              f"/{v['metrics']['nm_per_1k']['max']}{tag}")


if __name__ == "__main__":
    main()
