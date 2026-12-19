"""skirt_proxy_radius_audit.py — 半径审计（第十三轮 ProxyShapeAudit，只读）

只回答一件事：83–89mm 这个 P90 半径是怎么来的、由哪些顶点参与、分布长什么样。
不改 spec、不产候选半径、不动代理几何。

    blender -b <blend> --factory-startup -P skirt/skirt_proxy_radius_audit.py -- \
        --spec spec.json --out radius_audit.json
"""
import json
import sys

import bpy
import numpy as np

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import read_json, write_json  # noqa: E402
from core.geom import seg_dist as _seg_dist  # noqa: E402

import skirt_pen_fix_lib as L  # noqa: E402

SCHEMA = "skirt_proxy_radius_audit/1"
PCTS = (50, 75, 90, 95)


def _dist_to_seg(p, a, b):
    """点到骨段距离：转发 core.geom.seg_dist（全仓唯一实现）。"""
    return _seg_dist(p, a, b)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--weight-threshold", type=float, default=0.5)
    a = ap.parse_args(argv)
    spec = read_json(a.spec)

    out = {"schema": SCHEMA, "weight_threshold": a.weight_threshold,
           "note": "只读审计：baseline_radius 来自 spec，distribution 由本次重新统计给出",
           "proxies": []}
    for c in spec.get("proxies", []):
        ob = bpy.data.objects.get(c.get("mesh"))
        if ob is None:
            out["proxies"].append({"proxy_id": c["id"], "status": "MESH_MISSING"})
            continue
        grp = ob.vertex_groups.get(c.get("bone"))
        if grp is None:
            out["proxies"].append({"proxy_id": c["id"], "status": "GROUP_MISSING"})
            continue
        ai = grp.index
        a_pt = np.array(c["a"], dtype=np.float64)
        b_pt = np.array(c["b"], dtype=np.float64)
        mw = ob.matrix_world
        dists, ids = [], []
        for v in ob.data.vertices:
            w = next((g.weight for g in v.groups if g.group == ai), 0.0)
            if w > a.weight_threshold:
                dists.append(_dist_to_seg(np.array((mw @ v.co)[:]), a_pt, b_pt))
                ids.append(v.index)
        if not dists:
            out["proxies"].append({"proxy_id": c["id"], "status": "NO_VERTICES"})
            continue
        arr = np.array(dists)
        order = np.argsort(arr)
        examples = [{"vertex_id": int(ids[i]), "radial_mm": round(float(arr[i]) * 1000, 1)}
                    for i in order[-3:][::-1]]
        out["proxies"].append({
            "proxy_id": c["id"], "mesh": c.get("mesh"), "bone": c.get("bone"),
            "anatomical_side": c.get("anatomical_side"),
            "geometry_source": c.get("proxy_source"),
            "baseline_radius_mm": round(float(c["radius_m"]) * 1000, 2),
            "radius_method": c.get("proxy_radius_method"),
            "n_vertices": len(dists), "weight_threshold": a.weight_threshold,
            "distribution_mm": dict({("p%d" % p): round(float(np.percentile(arr, p)) * 1000, 2)
                                     for p in PCTS},
                                    max=round(float(arr.max()) * 1000, 2),
                                    mean=round(float(arr.mean()) * 1000, 2)),
            "largest_vertices": examples,
            "status": "OK",
        })
    write_json(a.out, out, indent=1, newline=True)
    for p in out["proxies"]:
        if p.get("status") == "OK":
            d = p["distribution_mm"]
            print("RADIUS %-12s base=%.1f p50=%.1f p75=%.1f p90=%.1f p95=%.1f max=%.1f n=%d" % (
                p["proxy_id"], p["baseline_radius_mm"], d["p50"], d["p75"], d["p90"],
                d["p95"], d["max"], p["n_vertices"]))
        else:
            print("RADIUS %-12s %s" % (p["proxy_id"], p["status"]))
    return 0


if __name__ == "__main__":
    ARGV = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    raise SystemExit(main(ARGV))