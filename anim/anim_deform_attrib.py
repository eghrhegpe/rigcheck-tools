# -*- coding: utf-8 -*-
"""anim_deform_attrib.py — 真实动作形变的区域/骨链/帧归因（复用 clip_suite 同一测量路径）。

不新增几何检测器：逐帧样本来自 anim_clip_suite.measure(return_edge_samples=True)，
评分仍走 anim_action_eval.measure_edge_metrics；本模块只做证据汇总与排序。

纯函数（可无 bpy 测试）：
  attribute_edges(...)    单帧/样本集的 over-gate 边计数、超额质量与按骨/深度分层贡献
  summarize_frames(...)   跨帧汇总，输出最坏帧、各区域累计贡献排名

CLI（Blender 内运行）：
  blender -b <asset.blend> -P anim/anim_deform_attrib.py -- --clip run --out report.json
"""
from __future__ import annotations

import collections
import json
import os
import sys

import numpy as np

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402

STRETCH_GATE = 1.2


def _quantile(values, q):
    a = np.asarray(values, dtype=float).ravel()
    return float(np.quantile(a, q)) if a.size else 1.0


def _edge_bones(dom, a, b):
    da = str(dom[a]) if a < len(dom) and dom[a] else "?"
    db = str(dom[b]) if b < len(dom) and dom[b] else "?"
    return da if da == db else "%s + %s" % tuple(sorted((da, db)))


def _rows(stats):
    out = []
    for name, s in sorted(stats.items(), key=lambda kv: (-kv[1]["excess_sum"], kv[0])):
        out.append({"region": name, **s})
    return out


def attribute_edges(ratios, edges, dom, rest=None, threshold=STRETCH_GATE,
                    z_band=0.05, top_n=20):
    """把一条动作帧的边拉伸比归因到主导骨（端点同骨/跨骨）与静息高度带。

    ratios: (E,) 边长比；edges: (E,2) 顶点号；dom: 每顶点主导骨名；rest: 可选 (V,3) 静息坐标。
    贡献主排序为 excess_sum = Σ max(ratio-threshold, 0)，避免只数超线边而忽略严重度。
    """
    r = np.asarray(ratios, dtype=float).ravel()
    E = np.asarray(edges, dtype=np.int64).reshape(-1, 2)
    n = min(len(r), len(E))
    overall = {
        "edges": int(n),
        "p99": _quantile(r[:n], 0.99),
        "max": float(r[:n].max()) if n else 1.0,
        "over_gate": int((r[:n] > threshold).sum()) if n else 0,
        "excess_sum": float(np.maximum(r[:n] - threshold, 0.0).sum()) if n else 0.0,
        "threshold": float(threshold),
    }
    by_bone = {}
    by_depth = {}
    top = []
    if n:
        order = np.argsort(-r[:n])[:max(0, int(top_n))]
        zmid = None
        if rest is not None:
            R = np.asarray(rest, dtype=float)
            zmid = 0.5 * (R[E[:n, 0], 2] + R[E[:n, 1], 2])
        for ei in range(n):
            val = float(r[ei])
            if val <= threshold:
                continue
            a, b = int(E[ei, 0]), int(E[ei, 1])
            excess = val - threshold
            key = _edge_bones(dom, a, b)
            s = by_bone.setdefault(key, {"over_gate": 0, "excess_sum": 0.0, "max": 1.0, "p99": 1.0, "_vals": []})
            s["over_gate"] += 1
            s["excess_sum"] += excess
            s["max"] = max(s["max"], val)
            s["_vals"].append(val)
            if zmid is not None:
                zk = "z%.2f" % (round(float(zmid[ei]) / float(z_band)) * float(z_band))
                zd = by_depth.setdefault(zk, {"over_gate": 0, "excess_sum": 0.0, "max": 1.0, "p99": 1.0, "_vals": []})
                zd["over_gate"] += 1
                zd["excess_sum"] += excess
                zd["max"] = max(zd["max"], val)
                zd["_vals"].append(val)
        for ei in order:
            val = float(r[ei])
            if val <= threshold:
                continue
            a, b = int(E[ei, 0]), int(E[ei, 1])
            row = {"edge_index": int(ei), "ratio": round(val, 4),
                   "bones": _edge_bones(dom, a, b), "vertices": [a, b]}
            if zmid is not None:
                row["rest_z_m"] = round(float(zmid[ei]), 4)
            top.append(row)
    for st in (by_bone, by_depth):
        for s in st.values():
            s["p99"] = _quantile(s.pop("_vals"), 0.99)
            s["excess_sum"] = round(float(s["excess_sum"]), 4)
            s["max"] = round(float(s["max"]), 4)
            s["p99"] = round(float(s["p99"]), 4)
    return {"overall": overall, "by_bone": _rows(by_bone),
            "by_depth": _rows(by_depth), "top_edges": top}


def summarize_frames(frame_attrs, threshold=STRETCH_GATE):
    """跨帧汇总：保留逐帧 p99/max/over_gate，累计骨区与深度区贡献并给排名。"""
    rows = list(frame_attrs or ())
    if not rows:
        return {"frames": 0, "worst_frame": None, "p99_global": 1.0, "max_ratio": 1.0,
                "over_gate_hits": 0, "by_bone": [], "by_depth": [], "frame_rows": []}
    worst = max(rows, key=lambda x: (x["overall"]["p99"], x["frame"]))
    bone_acc = {}
    depth_acc = {}
    frame_rows = []
    for row in rows:
        frame_rows.append({"frame": int(row["frame"]),
                           "p99": round(float(row["overall"]["p99"]), 4),
                           "max": round(float(row["overall"]["max"]), 4),
                           "over_gate": int(row["overall"]["over_gate"]),
                           "excess_sum": round(float(row["overall"]["excess_sum"]), 4)})
        for src, dst in ((row.get("by_bone", ()), bone_acc), (row.get("by_depth", ()), depth_acc)):
            for item in src:
                name = item["region"]
                acc = dst.setdefault(name, {"over_gate_hits": 0, "excess_sum": 0.0,
                                            "max_ratio": 1.0, "worst_frame": int(row["frame"])})
                acc["over_gate_hits"] += int(item["over_gate"])
                acc["excess_sum"] += float(item["excess_sum"])
                if float(item["max"]) > acc["max_ratio"]:
                    acc["max_ratio"] = float(item["max"])
                    acc["worst_frame"] = int(row["frame"])
    def ranked(acc):
        return [{"region": k, **{kk: (round(vv, 4) if isinstance(vv, float) else vv)
                                 for kk, vv in v.items()}}
                for k, v in sorted(acc.items(), key=lambda kv: (-kv[1]["excess_sum"], kv[0]))]
    return {"frames": len(rows), "worst_frame": int(worst["frame"]),
            "p99_global": round(float(worst["overall"]["p99"]), 4),
            "max_ratio": round(float(max(x["overall"]["max"] for x in rows)), 4),
            "over_gate_hits": int(sum(x["overall"]["over_gate"] for x in rows)),
            "threshold": float(threshold),
            "by_bone": ranked(bone_acc), "by_depth": ranked(depth_acc),
            "frame_rows": frame_rows,
            "worst_frame_top_edges": worst.get("top_edges", [])}


def _pose_clip(cs, name, frame):
    """与 anim_clip_suite.main 相同的姿态入口（单帧）。"""
    cfg = dict(cs.CLIPS[name])
    n = cfg["frames"]
    t = frame / n
    if name == "turn":
        cs.apply_pose_turn(t, cfg)
    elif name == "jump":
        cs.apply_pose_jump(t, cfg)
    elif name == "stance":
        cs.apply_pose_stance(t, cfg)
    elif name == "skirt_swing":
        cs.apply_pose_skirt_swing(t, cfg)
    else:
        import math
        stride, duty, lift = cfg["stride"], cfg["duty"], cfg["lift"]
        if stride > 1e-6:
            leg = float(np.linalg.norm(cs.ANK["L"] - cs.HIP["L"]))
            c_min = leg - math.sqrt(max((leg * 0.995) ** 2 - (stride / 2) ** 2, 1e-6))
            cfg["crouch"] = c_min + 0.008 + float(os.environ.get("CLIP_CROUCH_EXTRA", "0") or 0.0)
        cs.apply_pose(t, cfg, stride, duty, lift)
    return cfg


def measure_clip(clip="run", threshold=STRETCH_GATE, top_n=20, max_frames=None):
    """在 Blender 中跑一个 clip 并返回逐帧归因（复用 clip_suite.measure 单源）。"""
    repo = str(TOOL_REPO_ROOT)
    if repo not in sys.path:
        sys.path.insert(0, repo)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import anim_clip_suite as cs
    cs.init_scene()
    cs.clear()
    cfg = dict(cs.CLIPS[clip])
    n = int(cfg["frames"])
    if max_frames is not None:
        n = min(n, int(max_frames))
    frame_attrs = []
    for f in range(n):
        _pose_clip(cs, clip, f)
        fr = cs.measure(f, return_edge_samples=True)
        samples = fr.pop("_edge_samples", {})
        ratios, edges, doms, rests = [], [], [], []
        offset = 0
        for info in cs.MESH_INFOS:
            s = samples.get(info["name"])
            if not s or s.get("ratio") is None:
                continue
            r = np.asarray(s["ratio"], dtype=float)
            E = np.asarray(s["edges"], dtype=np.int64)
            ratios.append(r)
            edges.append(E + offset)
            doms.extend(list(s["dom"]))
            rests.append(np.asarray(s["rest"], dtype=float))
            offset += len(s["rest"])
        if ratios:
            rcat = np.concatenate(ratios)
            ecat = np.concatenate(edges)
            rrest = np.concatenate(rests)
            attr = attribute_edges(rcat, ecat, doms, rrest, threshold=threshold, top_n=top_n)
        else:
            attr = attribute_edges([], np.zeros((0, 2), int), [], None, threshold=threshold, top_n=top_n)
        # 给 top_edges 补顶点权重（便于定位绑定问题，不改变度量）
        if attr.get("top_edges") and len(cs.MESH_INFOS) == 1:
            info = cs.MESH_INFOS[0]
            gi = info["gi"]; me = info["me"]
            for te in attr["top_edges"]:
                for key, vi in zip(("v0", "v1"), te["vertices"]):
                    gs = sorted(((gi.get(g.group, "?"), round(float(g.weight), 3))
                                 for g in me.vertices[int(vi)].groups), key=lambda x: -x[1])[:3]
                    te[key + "_weights"] = gs
                te["mesh"] = info["name"]
        attr["frame"] = int(f)
        frame_attrs.append(attr)
    out = summarize_frames(frame_attrs, threshold=threshold)
    out["clip"] = clip
    out["per_frame"] = frame_attrs
    return out


def _parse_args(argv=None):
    argv = (list(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
            if argv is None else list(argv))
    clip = argv[argv.index("--clip") + 1] if "--clip" in argv else "run"
    out = argv[argv.index("--out") + 1] if "--out" in argv else None
    threshold = float(argv[argv.index("--threshold") + 1]) if "--threshold" in argv else STRETCH_GATE
    return clip, out, threshold


def main(argv=None):
    clip, out, threshold = _parse_args(argv)
    if not out:
        raise SystemExit("anim_deform_attrib: 缺少 --out 路径")
    from rigcheck_util import write_json
    rep = measure_clip(clip=clip, threshold=threshold)
    write_json(out, rep, indent=1)
    top = (rep.get("by_bone") or [{}])[0]
    print("DEFORM_ATTRIB clip=%s worst_frame=%s p99=%.3f max=%.3f over=%d top=%s(%.1f%%)" % (
        clip, rep.get("worst_frame"), rep.get("p99_global", 1.0), rep.get("max_ratio", 1.0),
        rep.get("over_gate_hits", 0), top.get("region", "?"), top.get("excess_sum", 0.0)))
    print("DEFORM_ATTRIB wrote " + out)


if __name__ == "__main__":
    main()
