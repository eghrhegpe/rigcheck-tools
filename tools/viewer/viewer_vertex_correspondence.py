# -*- coding: utf-8 -*-
"""vertex_correspondence.py — GLB 顶点身份对拍：where.verts 能不能直接点到舞台顶点？

背景：闸门判词现在带 `where.verts`（GLB 全局顶点号），查看器要把红条点成高亮，
**前提是 obj-three 舞台的顶点序号与 GLB 同序**。数量相同不等于同序：顶点重排、
primitive 分段错位、坐标变换没对齐，都会让「第 3 个顶点」指到别处。

本模块只回答，不修复：
- vertex_count_match / position_match / primitive_match / topology_match；
- vertex_mapping_safe（数量 + 逐索引位置 + primitive 分段）→ 顶点着色；
- face_mapping_safe（再加三角形一一对应）→ 面级联动。

坐标口径：GLB 按 node 世界矩阵展开（与 obj_three 一致），两侧都按自身 bbox 对角线归一后
逐索引比较——GLB 用米、OBJ 用毫米时不至于把「单位不同」误判成「序不同」。归一误差是
相对值，报告里另给原始最大误差（米）。

缺数据（sparse POSITION / obj_three 拒绝生成 / 空网格）一律 UNKNOWN，**不默认通过**。

    python _rigcheck/tools/viewer/viewer_vertex_correspondence.py m.glb [--stage other.obj] [--json]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from proc_io import read_json, write_json  # noqa: E402

from core.glbchunk import load, node_world_matrices, read_accessor, mesh_cloud  # noqa: E402

_IDENTITY = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0,
             0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]
EPS_REL = 5e-4          # 归一空间：对角线长的 0.05%（600mm 件 ≈ 0.3mm）
SAMPLE_CAP = 64


def glb_primitives(path):
    """按闸门遍历口径返回每个 primitive 的 {mesh, prim, count, offset, mode, readable}。

    与 tools/glb/glb_gate.py 的关键一致点：**有 POSITION 就计入顶点号，不管 mode、不管 sparse**
    ——闸门的 vert_base 就是这么来的；换成 mesh_cloud 的口径（跳过非三角 / sparse）会让
    全局号整体前移，正是本模块要抓的错位。
    """
    js, binc = load(path)
    mats = node_world_matrices(js)
    mesh_node = {}
    for ni, nd in enumerate(js.get("nodes", [])):
        if "mesh" in nd:
            mesh_node.setdefault(nd["mesh"], ni)
    out, off = [], 0
    for mi, mesh in enumerate(js.get("meshes", [])):
        wm = mats.get(mesh_node.get(mi), _IDENTITY)
        for pi, pr in enumerate(mesh.get("primitives", [])):
            at = pr.get("attributes", {})
            if "POSITION" not in at:
                continue
            pos = read_accessor(js, binc, at["POSITION"]) if binc is not None else None
            cnt = int(js["accessors"][at["POSITION"]].get("count", 0))
            out.append({
                "mesh": mi, "prim": pi, "count": cnt, "offset": off,
                "mode": pr.get("mode", 4), "readable": pos is not None,
                "world": wm, "pos": pos,
            })
            off += cnt
    return out


def stage_primitives(path):
    """按 mesh_cloud 口径（obj_three 实际消费的）返回分段；这一侧才过滤 mode/sparse。"""
    js, binc = load(path)
    mesh_node = {}
    for ni, nd in enumerate(js.get("nodes", [])):
        if "mesh" in nd:
            mesh_node.setdefault(nd["mesh"], ni)
    mats = node_world_matrices(js)
    out, off = [], 0
    for mi, mesh in enumerate(js.get("meshes", [])):
        for pi, pr in enumerate(mesh.get("primitives", [])):
            at = pr.get("attributes", {})
            if pr.get("mode", 4) != 4 or "POSITION" not in at:
                continue
            pos = read_accessor(js, binc, at["POSITION"]) if binc is not None else None
            if pos is None:                      # sparse：mesh_cloud 整块跳过
                continue
            out.append({"mesh": mi, "prim": pi, "count": len(pos), "offset": off})
            off += len(pos)
    return out


def _world_positions(prims):
    out = []
    for pr in prims:
        wm = pr["world"]
        for (x, y, z) in pr["pos"] or []:
            out.append([wm[0] * x + wm[1] * y + wm[2] * z + wm[3],
                        wm[4] * x + wm[5] * y + wm[6] * z + wm[7],
                        wm[8] * x + wm[9] * y + wm[10] * z + wm[11]])
    return out


def _normalize(points):
    """平移到 bbox 原点、按对角线缩放到 1；返回 (pts, 原始对角线, 原因)。"""
    if not points:
        return None, 0.0, "空顶点集"
    lo = [min(p[i] for p in points) for i in range(3)]
    hi = [max(p[i] for p in points) for i in range(3)]
    diag = sum((hi[i] - lo[i]) ** 2 for i in range(3)) ** 0.5
    if not diag:
        return None, 0.0, "bbox 对角长为 0（全点重合），无法归一"
    return [[(p[i] - lo[i]) / diag for i in range(3)] for p in points], diag, ""


def _canon_faces(faces):
    """接受两种形态：mesh_cloud 的嵌套 [[a,b,c]] 与 obj_three 的扁平 [a,b,c,...]。"""
    if faces and isinstance(faces[0], (list, tuple)):
        triplets = [tuple(int(x) for x in f[:3]) for f in faces]
    else:
        triplets = [tuple(int(x) for x in faces[i:i + 3]) for i in range(0, len(faces) - 2, 3)]
    return {tuple(sorted(t)) for t in triplets}


def compare(glb_path, stage_path=None, eps_rel=EPS_REL) -> dict:
    """对拍主入口。stage_path=None 时用 obj_three 对同一个 GLB 生成的舞台几何。"""
    rep = {
        "tool": "vertex_correspondence",
        "glb": os.path.basename(str(glb_path)),
        "stage": os.path.basename(str(stage_path or glb_path)),
        "vertex_count_match": False, "position_match": False,
        "topology_match": False, "primitive_match": False,
        "vertex_mapping_safe": False, "face_mapping_safe": False,
        "max_position_error": None, "mean_position_error": None, "max_position_error_raw": None,
        "mismatch_samples": [], "failure_reasons": [], "verdict": "UNKNOWN",
    }
    reasons = rep["failure_reasons"]

    gprims = glb_primitives(glb_path)
    if not gprims:
        reasons.append("GLB 没有带 POSITION 的 primitive，无从对拍")
        return rep
    unreadable = [f"mesh{pr['mesh']}.prim{pr['prim']}" for pr in gprims if not pr["readable"]]
    if unreadable:
        reasons.append(f"sparse/unreadable POSITION：{', '.join(unreadable[:6])}"
                       "（闸门顶点号包含它们，舞台会跳过 → 全局号不可信）")
        return rep

    gpts = _world_positions(gprims)
    gfaces = mesh_cloud(str(glb_path), require_tri=False)[2]

    # 舞台几何：默认走查看器真正消费的 obj_three.build
    target = stage_path or glb_path
    try:
        from tools.part.obj_three import build
        b = build(str(target))
    except Exception as e:                        # noqa: BLE001 - 生成失败=没数据，不是通过
        reasons.append(f"obj_three.build 失败：{type(e).__name__}: {e}")
        return rep
    if "error" in b:
        reasons.append(f"obj_three 拒绝生成：{b['error']}")
        return rep
    spts = b.get("positions") or []
    stris = b.get("triangles") or []

    rep["counts"] = {"glb": len(gpts), "stage": len(spts),
                     "glb_faces": len(gfaces), "stage_tris": len(stris) // 3}
    # stage_path 与 glb_path 不同（GLB 对 OBJ 舞台）时，舞台分段只能按顶点总数核对
    same_source = (stage_path is None) or (os.path.abspath(str(stage_path)) == os.path.abspath(str(glb_path)))

    gnorm, gdiag, gwhy = _normalize(gpts)
    snorm, sdiag, swhy = _normalize(spts)
    if gwhy or swhy:
        reasons.append(f"无法归一坐标：GLB={gwhy or 'ok'} / 舞台={swhy or 'ok'}")
        return rep

    # ① 数量
    rep["vertex_count_match"] = len(gpts) == len(spts)
    if not rep["vertex_count_match"]:
        # 数据都读到了，只是号空间不同——这是确定的「不能映射」，不是 UNKNOWN
        reasons.append(f"顶点数不等：GLB {len(gpts)} vs 舞台 {len(spts)}")
        rep["verdict"] = "REJECT"
        return rep

    # ② 逐索引位置（先归一，再逐点欧氏距离）
    diffs = [sum((a[i] - b[i]) ** 2 for i in range(3)) ** 0.5 for a, b in zip(gnorm, snorm)]
    max_d, mean_d = max(diffs), sum(diffs) / len(diffs)
    rep["max_position_error"] = round(max_d, 8)
    rep["mean_position_error"] = round(mean_d, 8)
    rep["max_position_error_raw"] = round(max_d * gdiag, 6)
    rep["eps_rel"] = eps_rel
    rep["position_match"] = max_d <= eps_rel
    bad = [(i, round(diffs[i], 8)) for i in range(len(diffs)) if diffs[i] > eps_rel]
    rep["mismatch_samples"] = [{"index": i, "err": e} for i, e in bad[:SAMPLE_CAP]]
    rep["mismatch_count"] = len(bad)
    if not rep["position_match"]:
        reasons.append(f"同索引坐标不一致：{len(bad)} 个超 eps={eps_rel}"
                       f"（最大归一误差 {max_d:.6f}）")

    # ③ primitive 分段：闸门号空间 vs 舞台号空间
    if same_source:
        gspans = [{"mesh": p["mesh"], "prim": p["prim"], "count": p["count"], "offset": p["offset"]}
                  for p in gprims]
        sspans = stage_primitives(target)
        rep["primitive_match"] = gspans == sspans
        if not rep["primitive_match"]:
            reasons.append(f"primitive 分段不一致：闸门 {[(s['offset'], s['count']) for s in gspans]}"
                           f" vs 舞台 {[(s['offset'], s['count']) for s in sspans]}")
        rep["primitive_spans"] = {"glb": gspans, "stage": sspans}
    else:
        # 跨格式（GLB ↔ OBJ）：没有可比的分段，按「总数相同」记，并在 reasons 里明说
        rep["primitive_match"] = True
        reasons.append("跨格式对拍：primitive 分段不可比，只核顶点总数与坐标（不据此放开面级联动）")

    # ④ 三角形对应（面级）——顶点号相同不代表面表相同
    gcanon, scanon = _canon_faces(gfaces), _canon_faces(stris)
    rep["topology_match"] = gcanon == scanon
    if not rep["topology_match"]:
        only_g = len(gcanon - scanon)
        only_s = len(scanon - gcanon)
        rep["face_diff"] = {"only_glb": only_g, "only_stage": only_s}
        reasons.append(f"三角面表不一致：仅 GLB {only_g} / 仅舞台 {only_s}")

    # ⑤ 结论：顶点安全不要求面级；面级要求在顶点安全之上
    rep["vertex_mapping_safe"] = bool(rep["vertex_count_match"] and rep["position_match"]
                                      and rep["primitive_match"])
    rep["face_mapping_safe"] = bool(rep["vertex_mapping_safe"] and rep["topology_match"])
    rep["verdict"] = "SAFE" if rep["vertex_mapping_safe"] else "REJECT"
    return rep


def compare_defect(glb_path, defect_path=None, eps_rel=EPS_REL) -> dict:
    """对拍「GLB 顶点号」与「查看器正在画的 defect 读数顶点」。

    舞台不是 obj_three：形变页消费的是 defect_export.json 的 positions（Blender 导入
    GLB 后的顶点序）与 meshes 的 offset/count 分段。三条判据与原 compare 同口径：
    数量、逐索引坐标（bbox 归一）、primitive 分段。缺文件/字段一律 UNKNOWN。
    """
    rep = {
        "tool": "vertex_correspondence",
        "glb": os.path.basename(str(glb_path)),
        "stage": os.path.basename(str(defect_path or "")),
        "vertex_count_match": False, "position_match": False,
        "topology_match": False, "primitive_match": False,
        "vertex_mapping_safe": None, "face_mapping_safe": None,
        "max_position_error": None, "mean_position_error": None, "max_position_error_raw": None,
        "mismatch_samples": [], "failure_reasons": [], "verdict": "UNKNOWN",
        "source": "defect_json",
    }
    reasons = rep["failure_reasons"]
    try:
        d = read_json(Path(defect_path))
    except Exception as e:                       # noqa: BLE001 - 读不到=没数据
        reasons.append(f"defect 读数读不到：{type(e).__name__}: {e}")
        return rep
    spts = d.get("positions")
    if not spts or not isinstance(spts[0], (list, tuple)):
        reasons.append("defect 读数没有 positions（不是形变导出件）")
        return rep

    gprims = glb_primitives(glb_path)
    if not gprims:
        reasons.append("GLB 没有带 POSITION 的 primitive，无从对拍")
        return rep
    unreadable = [f"mesh{pr['mesh']}.prim{pr['prim']}" for pr in gprims if not pr["readable"]]
    if unreadable:
        reasons.append(f"sparse/unreadable POSITION：{', '.join(unreadable[:6])}")
        return rep
    gpts = _world_positions(gprims)
    gfaces = mesh_cloud(str(glb_path), require_tri=False)[2]

    sspans = []
    off = 0
    for m in (d.get("meshes") or []):
        sspans.append({"mesh": m.get("name") or "", "count": int(m.get("count") or 0), "offset": off})
        off += int(m.get("count") or 0)
    stris = d.get("triangles") or []
    rep["counts"] = {"glb": len(gpts), "stage": len(spts),
                     "glb_faces": len(gfaces), "stage_tris": len(stris) // 3}

    gnorm, gdiag, gwhy = _normalize(gpts)
    snorm, sdiag, swhy = _normalize(spts)
    if gwhy or swhy:
        reasons.append(f"无法归一坐标：GLB={gwhy or 'ok'} / 舞台={swhy or 'ok'}")
        return rep
    rep["vertex_count_match"] = len(gpts) == len(spts)
    if not rep["vertex_count_match"]:
        reasons.append(f"顶点数不等：GLB {len(gpts)} vs 读数 {len(spts)}")
        rep["verdict"] = "REJECT"
        return rep

    diffs = [sum((a[i] - b[i]) ** 2 for i in range(3)) ** 0.5 for a, b in zip(gnorm, snorm)]
    max_d, mean_d = max(diffs), sum(diffs) / len(diffs)
    rep["max_position_error"] = round(max_d, 8)
    rep["mean_position_error"] = round(mean_d, 8)
    rep["max_position_error_raw"] = round(max_d * gdiag, 6)
    rep["eps_rel"] = eps_rel
    rep["position_match"] = max_d <= eps_rel
    bad = [(i, round(diffs[i], 8)) for i in range(len(diffs)) if diffs[i] > eps_rel]
    rep["mismatch_samples"] = [{"index": i, "err": e} for i, e in bad[:SAMPLE_CAP]]
    rep["mismatch_count"] = len(bad)
    if not rep["position_match"]:
        reasons.append(f"同索引坐标不一致：{len(bad)} 个超 eps={eps_rel}（最大 {max_d:.6f}）")

    gspans = [{"mesh": p["mesh"], "prim": p["prim"], "count": p["count"], "offset": p["offset"]}
              for p in gprims]
    if sspans:
        rep["primitive_match"] = [(x["offset"], x["count"]) for x in gspans] == \
                                 [(x["offset"], x["count"]) for x in sspans]
        if not rep["primitive_match"]:
            reasons.append(f"primitive 分段不一致：闸门 {[(x['offset'], x['count']) for x in gspans]}"
                           f" vs 读数 {[(x['offset'], x['count']) for x in sspans]}")
        rep["primitive_spans"] = {"glb": gspans, "stage": sspans}
    else:
        reasons.append("读数没有 meshes 分段：primitive 无法核，顶点映射不判 SAFE")

    gcanon, scanon = _canon_faces(gfaces), _canon_faces(stris)
    rep["topology_match"] = gcanon == scanon
    if not rep["topology_match"]:
        rep["face_diff"] = {"only_glb": len(gcanon - scanon), "only_stage": len(scanon - gcanon)}
        reasons.append(f"三角面表不一致：仅 GLB {len(gcanon - scanon)} / 仅读数 {len(scanon - gcanon)}")

    rep["vertex_mapping_safe"] = bool(rep["vertex_count_match"] and rep["position_match"]
                                      and rep["primitive_match"])
    rep["face_mapping_safe"] = bool(rep["vertex_mapping_safe"] and rep["topology_match"])
    rep["verdict"] = "SAFE" if rep["vertex_mapping_safe"] else "REJECT"
    return rep


def render(rep) -> str:
    v = rep["verdict"]
    c = rep.get("counts") or {}
    lines = [f"vertex_correspondence  {v}  glb={rep['glb']} stage={rep['stage']}",
             f"  顶点      GLB {c.get('glb', '?')} / 舞台 {c.get('stage', '?')}"
             f"  三角 GLB {c.get('glb_faces', '?')} / 舞台 {c.get('stage_tris', '?')}",
             f"  数量 {'✓' if rep['vertex_count_match'] else '×'}"
             f"  位置 {'✓' if rep['position_match'] else '×'}"
             f"  分段 {'✓' if rep['primitive_match'] else '×'}"
             f"  面表 {'✓' if rep['topology_match'] else '×'}"]
    if rep["max_position_error"] is not None:
        lines.append(f"  误差      最大 {rep['max_position_error']:.6f} 归一"
                     f"（{rep['max_position_error_raw']:.6f} 源单位） · 均值 {rep['mean_position_error']:.8f}")
    lines.append(f"  结论      顶点映射 {'可用' if rep['vertex_mapping_safe'] else '不可用'}"
                 f" / 面映射 {'可用' if rep['face_mapping_safe'] else '不可用'}")
    for r in rep["failure_reasons"]:
        lines.append(f"  × {r}")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="GLB 顶点身份对拍（闸门 where.verts → 舞台顶点）")
    ap.add_argument("glb")
    ap.add_argument("--stage", default=None, help="舞台源件（默认=同一 GLB 走 obj_three）")
    ap.add_argument("--out", default=None, help="报告 JSON 路径")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--eps", type=float, default=EPS_REL)
    a = ap.parse_args(argv)
    from core.cli import require_input_file
    if not require_input_file(a.glb, "输入 GLB"):
        return 2
    if a.stage and not require_input_file(a.stage, "舞台源件"):
        return 2
    rep = compare(a.glb, a.stage, eps_rel=a.eps)
    if a.out:
        write_json(Path(a.out), rep, indent=1)
    if a.json:
        print(json.dumps(rep, ensure_ascii=False, indent=1))
    else:
        print(render(rep))
    return 0 if rep["vertex_mapping_safe"] else (2 if rep["verdict"] == "UNKNOWN" else 1)


if __name__ == "__main__":
    sys.exit(main())
