# -*- coding: utf-8 -*-
"""uv_micro_absorb.py — 收益驱动的微岛吸收驱动（复用 uv_merge_engine.evaluate_pair）。

规则：
  - 只处理 faces <= max_faces 的微 chart；默认保护表情卡/眼高光/透明片/特殊材质；
  - 只在共享一条 3D 拓扑边（统一焊接视图）且材质一致的邻 chart 中找候选，优先大邻岛；
  - 每次合并都走 uv_merge_engine 的局部重展 + 畸变/单射/跨岛重叠门，失败自动保留原状。
"""
from __future__ import annotations
import argparse
import collections
import json
import os as _os
import re
import sys as _sys
import numpy as np

_R = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
_sys.path.insert(0, _R); _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from proc_io import write_json  # noqa: E402
from uv import uv_merge_engine as ME  # noqa: E402
from uv import uv_weld_view as WV  # noqa: E402
from uv import uv_injectivity as inj  # noqa: E402

PROTECT_RE = re.compile(r"(expression|emotion|eye|highlight|brow|lash|mouth|tooth|tear|blush|"
                        r"alpha|transparent|glass|veil|card|toon|sph|memo)", re.I)


def _chart_protected(faces, material_of_face):
    if material_of_face is None:
        return False
    for fi in faces:
        if 0 <= int(fi) < len(material_of_face):
            m = material_of_face[int(fi)]
            if m and PROTECT_RE.search(str(m)):
                return True
    return False


def _chart_materials(faces, material_of_face):
    if material_of_face is None:
        return None
    return {str(material_of_face[int(fi)]) for fi in faces if 0 <= int(fi) < len(material_of_face)}


def _adjacent_chart_ids(F, remap, groups, face_to_chart):
    """共享焊接后三维边的 chart 邻接表。"""
    owner = {}
    adj = collections.defaultdict(set)
    for ci, faces in enumerate(groups):
        for fi in faces:
            fv = [int(remap[int(v)]) for v in F[int(fi)]]
            for k in range(len(fv)):
                a, b = fv[k], fv[(k + 1) % len(fv)]
                key = (a, b) if a < b else (b, a)
                other = owner.get(key)
                if other is None:
                    owner[key] = ci
                elif other != ci:
                    adj[ci].add(other); adj[other].add(ci)
    return adj


def absorb_micro_charts(V, VT, F, FT, groups=None, *, material_of_face=None,
                        max_faces=2, max_merges=None, thresholds=None):
    """返回 (VT_new, FT_new, groups_new, log)。"""
    V = np.asarray(V, float); VT = np.asarray(VT, float).copy()
    FT = np.array([list(r) for r in FT], dtype=object)
    if groups is None:
        groups = inj.chart_groups_from_corners(F, [list(r) for r in FT], list(range(len(F))))
    groups = [sorted(int(fi) for fi in g) for g in groups]
    view = WV.weld_topology_view(V, VT, F, FT, vertex_digits=4, uv_digits=4)
    remap = view["remap_vertex"]
    # 合并引擎在焊接后的顶点索引空间里找共享 3D 边（只影响邻接判断，不改输出坐标/UV）
    Vw = view["Vw"]
    Fw = np.array([[int(remap[int(v)]) for v in F[fi]] for fi in range(len(F))], dtype=object)
    before = len(groups)
    accepted = []; skipped_protected = 0; rejects = collections.Counter(); skipped_material = 0
    th = dict(ME.DEFAULT_THRESHOLDS)
    if thresholds:
        th.update(thresholds)

    def _loop():
        nonlocal VT, FT, groups, skipped_protected, skipped_material
        face_to_chart = {}
        for ci, g in enumerate(groups):
            for fi in g:
                face_to_chart[fi] = ci
        adj = _adjacent_chart_ids(Fw, np.arange(len(Vw)), groups, face_to_chart)
        # 收益排序：faces 越少越优先；同规模按 chart 总面积从大到小
        micro = [ci for ci, g in enumerate(groups) if len(g) <= int(max_faces)]
        micro.sort(key=lambda ci: (len(groups[ci]), -sum(len(F[fi]) for fi in groups[ci]), ci))
        for ci in micro:
            if max_merges is not None and len(accepted) >= int(max_merges):
                break
            if ci >= len(groups) or groups[ci] is None:
                continue
            g = groups[ci]
            if len(g) > int(max_faces):
                continue
            if _chart_protected(g, material_of_face):
                skipped_protected += 1
                continue
            mset = _chart_materials(g, material_of_face)
            nbrs = []
            for nj in adj.get(ci, ()):
                if nj >= len(groups) or groups[nj] is None or nj == ci:
                    continue
                if len(groups[nj]) <= len(g):
                    continue
                if mset is not None:
                    m2 = _chart_materials(groups[nj], material_of_face)
                    if m2 is not None and m2 != mset:
                        skipped_material += 1
                        continue
                if _chart_protected(groups[nj], material_of_face):
                    skipped_protected += 1
                    continue
                nbrs.append(nj)
            nbrs.sort(key=lambda nj: (-len(groups[nj]), nj))
            merged = False
            for nj in nbrs[:4]:
                # groups 在当前轮内可能因之前的合并而改变；用面集合重新定位
                ga = next((i for i, gg in enumerate(groups) if gg and set(gg) == set(g)), None)
                gb = next((i for i, gg in enumerate(groups) if gg and set(gg) == set(groups[nj])), None)
                if ga is None or gb is None or ga == gb:
                    continue
                res = ME.evaluate_pair(Vw, VT, Fw, FT, groups[ga], groups[gb], groups=groups,
                                       pair_indices=(ga, gb), thresholds=th, check_cross_overlap=True)
                if not res.get("ok"):
                    why = res.get("reason", "unknown")
                    rejects[why] += 1
                    for k, n in (res.get("candidate_reasons") or {}).items():
                        rejects[k] += n
                    continue
                cand = res["cand"]; union = res["union"]
                VT = np.asarray(cand["VT"], float); FT = np.array([list(r) for r in cand["FT"]], dtype=object)
                keep = [gg for i, gg in enumerate(groups) if i not in (ga, gb)]
                groups = keep + [union]
                accepted.append(dict(target_faces=len(g), neighbor_faces=len(groups[-1]) - len(g),
                                     union_faces=len(union), ratio=round(float(cand["sim"]["scale"]), 5),
                                     dist_p95_before=res["before"].get("dist_p95"),
                                     dist_p95_after=res["after"].get("dist_p95")))
                merged = True
                break
            if not merged:
                continue
    _loop()
    log = dict(before_charts=before, after_charts=len(groups), absorbed=len(accepted),
               skipped_protected=skipped_protected, skipped_material=skipped_material,
               rejects=dict(rejects), accepted=accepted[:50],
               note="微岛按面数收益吸收；保护表情/高光/透明/特殊材质；每次合并过精确合法性+跨岛重叠门。")
    return VT, FT, groups, log


def main(argv=None):
    ap = argparse.ArgumentParser(description="收益驱动微岛吸收（复用 merge_engine）")
    ap.add_argument("obj"); ap.add_argument("--out", default=""); ap.add_argument("--json", default="")
    ap.add_argument("--max-faces", type=int, default=2); ap.add_argument("--max-merges", type=int, default=None)
    a = ap.parse_args(argv)
    from uv import uv_semantic_core as core, uv_legalize as LG
    V, VT, F, FT = core.load_obj(a.obj)
    VT2, FT2, groups, log = absorb_micro_charts(V, VT, F, FT, max_faces=a.max_faces, max_merges=a.max_merges)
    if a.out:
        LG.write_uv_obj(a.out, V, VT2, F, FT2)
    if a.json:
        write_json(a.json, log)
    print("MICROABS %s charts %d->%d absorbed=%d skip_protected=%d rejects=%s" % (
        _os.path.basename(a.obj), log["before_charts"], log["after_charts"], log["absorbed"],
        log["skipped_protected"], log["rejects"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
