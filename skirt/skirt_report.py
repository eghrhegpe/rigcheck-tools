"""skirt_report.py — 报告装配与渲染。零 bpy。

一次求解产出一份 JSON（可复算、可 diff）+ 一份 Markdown（给人看）。
质量检查失败**不删求解结果**：这里只写报告，不改 blend、不动产物。
"""
from __future__ import annotations

import json

try:
    from . import skirt_thresholds as TH
except ImportError:  # blender -P 单文件入口时是平铺模块
    import skirt_thresholds as TH


def build(tag, blend, frame_start, frame_end, step, thr, objs, status="shadow"):
    return {
        "gate": "skirt_geometry_quality",
        "tag": tag,
        "blend": blend,
        "status": status,          # shadow=只记录不阻断；gate=参与门禁
        "frames": [float(frame_start), float(frame_end)],
        "step": float(step),
        "undersampled": bool(step > thr.recommended_step),
        "thresholds": thr.meta(),
        "objects": objs,
    }


def add_object(rep, name, topo, episodes, clusters, verdict, counts, worst):
    rep["objects"][name] = {
        "tris": topo["n_faces"],
        "boundary_edges": topo["boundary_edges"],
        "nonmanifold_edges": topo["nonmanifold_edges"],
        "rest_degenerate_faces": int(topo["rest_degenerate"].sum()),
        "verdict": verdict,
        "counts": counts,
        "episodes": episodes,
        "clusters": clusters,
        "worst": worst,
    }
    return rep


def markdown(rep):
    lines = ["# 裙几何质量报告 · %s" % rep["tag"], ""]
    lines.append("- blend：`%s`" % rep["blend"])
    lines.append("- 帧：%g–%g，步长 %g；模式：%s" % (
        rep["frames"][0], rep["frames"][1], rep["step"], rep["status"]))
    sc = rep.get("scope")
    if sc:
        lines.append("- 范围：%s（%s）→ %s" % (
            sc["mode"], sc["rule"], ", ".join(sc["objects"])))
    if rep.get("undersampled"):
        lines.append("- ⚠ 步长粗于 %.1f，瞬态翻转可能被跳过（本报告只作旁证）" % 0.5)
    t = rep["thresholds"]
    lines.append("- 阈值：面积 %g/%g/%g，cos %g/%g，邻面翻转比例 >=%g 算整体转动，"
                 "持续 %d 采样，法线下限 ratio<%g" % (
                     t["area_severe"], t["area_high"], t["area_mid"], t["cos_severe"],
                     t["cos_suspect"], t["neighbor_flip_frac"], t["persist_samples"],
                     t["normal_area_ratio_min"]))
    lines.append("")
    for name, ob in rep["objects"].items():
        lines.append("## %s — **%s**" % (name, ob["verdict"]))
        lines.append("")
        lines.append("- 面数 %d，边界边 %d，非流形边 %d，rest 退化面 %d" % (
            ob["tris"], ob["boundary_edges"], ob["nonmanifold_edges"], ob["rest_degenerate_faces"]))
        if not ob["episodes"]:
            lines.append("- 无反目区间")
            lines.append("")
            continue
        lines.append("")
        lines.append("| 面 | 档 | 帧段 | 采样数 | 区间谷底 | 面级谷底 | 最小 cos | 段内位移 | 静止占比 |")
        lines.append("|---|---|---|---|---|---|---|---|---|")
        for e in ob["episodes"]:
            mm = e.get("motion_mm")
            lines.append("| %d | %s | f%.2f–f%.2f | %d | %.1f%% | %.1f%% | %s | %s | %s |" % (
                e["face"], e["label"], e["start_frame"], e["end_frame"], e["n_samples"],
                e["min_ratio"] * 100, e.get("face_min_ratio", e["min_ratio"]) * 100,
                "—" if e["min_cos"] is None else "%.3f" % e["min_cos"],
                ("0.000 mm" if mm is not None and mm < 1e-6 else
                 ("%.3f mm" % mm) if mm is not None else "—"),
                ("%.0f%%" % (e.get("static_frac", 0) * 100)) if e.get("static_frac") is not None else "—"))
        lines.append("")
        if ob["clusters"]:
            lines.append("异常区域：")
            for c in ob["clusters"]:
                lines.append("- 区域 %d：%d 面（%s），最严重面 %d，谷底 %.1f%%" % (
                    c["id"], c["n_faces"], ",".join(str(x) for x in c["faces"][:6]) +
                    ("…" if c["n_faces"] > 6 else ""), c["worst_face"], c["min_ratio"] * 100))
            lines.append("")
    return "\n".join(lines)


def compare(rep, expected):
    """回归：把 report 的实际标签与 fixture 的期望逐面对照。返回差异列表。"""
    diffs = []
    for obj, faces in expected.get("expect", {}).items():
        ob = rep["objects"].get(obj)
        if ob is None:
            diffs.append((obj, "*", "*", "OBJECT_MISSING"))
            continue
        got = {}
        for e in ob["episodes"]:
            got[str(e["face"])] = e["label"]
        for face, want in faces.items():
            actual = got.get(str(face), TH.NONE)
            if actual != want:
                diffs.append((obj, face, want, actual))
    return diffs


def dump(rep, path):
    with open(path, "w") as fh:
        json.dump(rep, fh, ensure_ascii=False, indent=1)
