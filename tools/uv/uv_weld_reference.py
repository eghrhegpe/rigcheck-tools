# -*- coding: utf-8 -*-
"""从本机真实 UV 网格抽离可复现的「增量缝合参照物」。

用途：真实裙身目标（392 岛基线 / 固定 3,020 面大岛）不在机器上时，不伪造它；
从本机存在的真实裙身 UV OBJ 明确抽离一个固定子网格，连同切口边与 manifest 落盘到
独立参照路径（默认 fixtures/uv/weld_reference，可由 paths.uv_weld_reference_dir 覆盖）。
manifest 记录来源、岛 ID、统计和文件相对路径；下游只认 manifest，不认绝对路径。

抽离规则：
  - 只保留指定 UV 岛 ID 的面，3D 顶点 / vt / 面重新编号，坐标原样保留；
  - 切口边 = 两个选中面共享、但分属不同 UV 岛且两侧 vt 不同的 3D 边；
  - 可选 --target-cut-mm：沿切口边界环连续取前缀，取 3D 长度最接近目标的连续边集，
    不随机打散边集。

用法：
  python3 -m uv.uv_weld_reference --list-seams --obj src.obj
  python3 -m uv.uv_weld_reference --obj src.obj --islands 6708,7116,24965 \
      --target-cut-mm 500 --out-dir fixtures/uv/weld_reference
"""
from __future__ import annotations

import argparse
import collections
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

from core import uv_semantic_core as core  # noqa: E402
from core import uv_peek  # noqa: E402
from core.mesh_io import weld_key  # noqa: E402
from core import uv_params as _uv_params  # noqa: E402
import paths_hash  # noqa: E402
from proc_io import write_json  # noqa: E402


def weld_mesh_vertices(V, F):
    """按仓库统一的 0.1mm 量化键焊 3D 顶点，保证抽离后共享边能被切口解析识别。"""
    V = np.asarray(V, float)
    kmap = {}
    reps = []
    vid = []
    for p in V:
        k = weld_key(*p)
        if k not in kmap:
            kmap[k] = len(reps)
            reps.append(p)
        vid.append(kmap[k])
    Fw = [[vid[int(v)] for v in f] for f in F]
    return np.asarray(reps, float), Fw


def face_island_labels(V, VT, F, FT):
    """返回逐面 UV 岛标签（复用 uv_peek 唯一口径，输入转 1-based）。"""
    fv = [[int(x) + 1 for x in f] for f in F]
    ft = [[int(x) + 1 for x in t] for t in FT]
    corners, n = uv_peek.uv_island_labels(fv, ft, np.asarray(VT, float).tolist(), len(V))
    labels = [c[0] if c else -1 for c in corners]
    return labels, int(n)


def _shared_edges(F):
    ed = collections.defaultdict(list)
    for fi, f in enumerate(F):
        m = len(f)
        for k in range(m):
            a, b = int(f[k]), int(f[(k + 1) % m])
            key = (a, b) if a < b else (b, a)
            if fi not in ed[key]:
                ed[key].append(fi)
    return ed


def seam_edges(V, VT, F, FT, labels=None):
    """所有跨 UV 岛共享边（两选面共享，岛标签不同且两侧 vt 不同）。

    V 统一换算为毫米长度（*1000）。返回按源面扫描顺序排列的记录：
    {"edge": (u, v), "islands": (a, b), "length_mm": L}
    """
    if labels is None:
        labels, _n = face_island_labels(V, VT, F, FT)
    ed = _shared_edges(F)
    out = []
    for key in sorted(ed.keys()):
        fs = ed[key]
        if len(fs) != 2:
            continue
        f0, f1 = fs
        a, b = labels[f0], labels[f1]
        if a < 0 or b < 0 or a == b:
            continue
        maps = []
        for fi in (f0, f1):
            f = [int(x) for x in F[fi]]
            t = [int(x) for x in FT[fi]]
            if len(set(f)) != len(f):
                continue
            maps.append(dict(zip(f, t)))
        if len(maps) != 2:
            continue
        u, v = key
        if u not in maps[0] or v not in maps[0] or u not in maps[1] or v not in maps[1]:
            continue
        # 至少一个端点的 vt 不同才视为切口；正常岛缝两个端点都应不同
        if maps[0][u] == maps[1][u] and maps[0][v] == maps[1][v]:
            continue
        L = float(np.linalg.norm(V[u] - V[v])) * 1000.0
        out.append({"edge": (int(u), int(v)), "islands": (min(a, b), max(a, b)),
                    "length_mm": L})
    return out


def _boundary_loops(records):
    """把共享端点的切口边排成尽量连续的边界环（确定性顺序）。"""
    rem = {tuple(sorted(r["edge"])): r for r in records}
    adj = collections.defaultdict(list)
    for e in rem:
        adj[e[0]].append(e)
        adj[e[1]].append(e)
    for v in adj:
        adj[v].sort()
    loops = []
    seen = set()
    for start in sorted(rem):
        if start in seen:
            continue
        loop = [start]
        seen.add(start)
        cur = start[1]
        prev_e = start
        while True:
            nxt = None
            for cand in adj.get(cur, ()):
                if cand in seen:
                    continue
                # 共享端点 cur
                if cur in cand:
                    nxt = cand
                    break
            if nxt is None:
                break
            loop.append(nxt)
            seen.add(nxt)
            prev_e = nxt
            cur = nxt[1] if nxt[0] == cur else nxt[0]
        loops.append(loop)
    return loops


def prefix_cut_records(records, target_mm):
    """按边界环顺序累计，取 3D 长度最接近 target_mm 的连续前缀（至少一条边）。"""
    ordered = []
    for loop in _boundary_loops(records):
        ordered.extend(loop)
    acc = 0.0
    chosen = []
    for e in ordered:
        L = float(next(r["length_mm"] for r in records if tuple(sorted(r["edge"])) == e))
        if chosen and abs(acc + L - target_mm) >= abs(acc - target_mm):
            break
        chosen.append(e)
        acc += L
    return chosen, acc


def canonicalize_uv_corners(V, VT, F, FT):
    """按 UV 岛拓扑口径合并同岛内同一 (3D 顶点, UV 坐标) 的重复 vt 索引。

    真实资产导出常把同一 UV 顶点拆成多个 vt 索引（法线/分件导出副作用）。uv_peek rev5
    的岛口径是「共享网格边 + 两端 UV 坐标连续」，只看索引连通会把一个 UV 岛误拆成多个
    vt 连通片；这里按 (UV 岛标签, 3D 顶点, UV 坐标四位小数) 归并，既恢复单岛单连通片，
    又不会仅因两个独立岛在一点接触而误并岛。
    """
    V = np.asarray(V, float)
    VT = np.asarray(VT, float)
    if not len(FT):
        return VT.copy(), []
    labels, _n = face_island_labels(V, VT, F, FT)
    key_to_id = {}
    out_vt = []
    out_ft = []
    for fi, (fv, ft) in enumerate(zip(F, FT)):
        lab = int(labels[fi]) if fi < len(labels) else -1
        row = []
        for k in range(len(fv)):
            t = int(ft[k])
            key = (lab, int(fv[k]), round(float(VT[t, 0]), 4), round(float(VT[t, 1]), 4))
            nid = key_to_id.get(key)
            if nid is None:
                nid = len(out_vt)
                key_to_id[key] = nid
                out_vt.append(VT[t].copy())
            row.append(nid)
        out_ft.append(row)
    if not out_vt:
        return np.zeros((0, 2), float), out_ft
    return np.asarray(out_vt, float), out_ft


_EXTRACT_PATCH_DEFAULTS = {"target_cut_mm": None}
_EXTRACT_PATCH_LEGACY_KEYS = ("target_cut_mm",)
normalize_extract_patch_params = _uv_params.make_param_normalizer(
    _EXTRACT_PATCH_DEFAULTS, "extract_patch")


def extract_patch(V, VT, F, FT, islands, *legacy, **options):
    bad = [key for key in options if key != "params" and key not in _EXTRACT_PATCH_LEGACY_KEYS]
    if bad:
        raise TypeError("extract_patch() got an unexpected keyword argument '%s'" % bad[0])
    if len(legacy) > len(_EXTRACT_PATCH_LEGACY_KEYS):
        raise TypeError("extract_patch() takes from 5 to 6 positional arguments but %d were given"
                        % (len(legacy) + 5))
    cfg = _uv_params.bind_legacy_options(
        normalize_extract_patch_params, _EXTRACT_PATCH_LEGACY_KEYS, legacy, options, "extract_patch")
    target_cut_mm = cfg["target_cut_mm"]
    """抽离指定 UV 岛集合为独立 (V2, VT2, F2, FT2, cut_edges, info)。"""
    V = np.asarray(V, float)
    VT = np.asarray(VT, float)
    # 源 OBJ 可能按法线/面复制顶点；先按仓库统一量化键焊 3D 顶点，UV/vt 不动。
    V, F = weld_mesh_vertices(V, F)
    # 焊接后退化面（顶点数 < 3）不参与抽离
    keep_face = [i for i, f in enumerate(F) if len({int(v) for v in f}) >= 3]
    F = [F[i] for i in keep_face]
    FT = [FT[i] for i in keep_face]
    labels, n_islands = face_island_labels(V, VT, F, FT)
    want = {int(x) for x in islands}
    face_ids = [i for i, lab in enumerate(labels) if lab in want]
    if not face_ids:
        raise ValueError("no faces matched islands %s" % sorted(want))
    # 记录选中面中的 UV 岛
    got_islands = sorted({labels[i] for i in face_ids})
    missing = sorted(want - set(got_islands))
    if missing:
        raise ValueError("islands not found in OBJ: %s" % missing)

    # 全部跨岛缝边（基于原网格），再筛到两端都在选中面集内的边
    all_seams = seam_edges(V, VT, F, FT, labels)
    chosen_face_set = set(face_ids)
    # seam_edges 通过顶点对直接给出，需确认两邻面都在选中集；用共享面映射过滤
    ed = _shared_edges(F)
    recs = []
    for r in all_seams:
        fs = ed.get(tuple(sorted(r["edge"])), ())
        if len(fs) == 2 and fs[0] in chosen_face_set and fs[1] in chosen_face_set:
            recs.append(r)
    if not recs:
        raise ValueError("selected islands share no seam edges")

    # 按「UV 岛对」分组并按缝总长降序排列（组内按边界环连续顺序），保证切口边文件顺序
    # 与主缝一致；多岛对夹具里 191mm 短切口前缀会落在最长的那条缝上，而不是跨岛对乱切。
    by_pair = collections.defaultdict(list)
    for r in recs:
        by_pair[tuple(r["islands"])].append(r)
    ordered = []
    for pair in sorted(by_pair, key=lambda p: (-sum(r["length_mm"] for r in by_pair[p]), p)):
        rec_map = {tuple(sorted(r["edge"])): r for r in by_pair[pair]}
        for loop in _boundary_loops(by_pair[pair]):
            ordered.extend(rec_map[e] for e in loop)
    recs = ordered

    if target_cut_mm is not None:
        cut_keys, cut_mm = prefix_cut_records(recs, float(target_cut_mm))
        recs = [r for r in recs if tuple(sorted(r["edge"])) in set(cut_keys)]
    else:
        cut_mm = float(sum(r["length_mm"] for r in recs))

    # 顶点/UV/面压缩重编号
    used_v = sorted({int(v) for fi in face_ids for v in F[fi]})
    used_vt = sorted({int(t) for fi in face_ids for t in FT[fi]})
    vmap = {old: i for i, old in enumerate(used_v)}
    vtmap = {old: i for i, old in enumerate(used_vt)}
    V2 = V[used_v].copy()
    VT2 = VT[used_vt].copy()
    F2 = [[vmap[int(v)] for v in F[fi]] for fi in face_ids]
    FT2 = [[vtmap[int(t)] for t in FT[fi]] for fi in face_ids]
    VT2, FT2 = canonicalize_uv_corners(V2, VT2, F2, FT2)
    cut_edges = [[vmap[int(e[0])], vmap[int(e[1])]] for e in
                 [tuple(sorted(r["edge"])) for r in recs]]
    # 去重保序
    seen = set()
    cut_edges = [e for e in cut_edges if not (tuple(e) in seen or seen.add(tuple(e)))]

    # 抽离后重新统计岛数与 UV 合法性
    lab2, n2 = face_island_labels(V2, VT2, F2, FT2)
    stats = {
        "faces": len(F2),
        "vertices": len(V2),
        "vt": len(VT2),
        "islands": int(n2),
        "island_ids": got_islands,
        "cut_edges": len(cut_edges),
        "cut_length_mm": round(float(cut_mm), 3),
    }
    return V2, VT2, F2, FT2, cut_edges, stats


_WRITE_PATCH_OBJ_DEFAULTS = {"name": "uv_weld_reference"}
_WRITE_PATCH_OBJ_LEGACY_KEYS = ("name",)
normalize_write_patch_obj_params = _uv_params.make_param_normalizer(
    _WRITE_PATCH_OBJ_DEFAULTS, "write_patch_obj")


def write_patch_obj(path, V, VT, F, FT, *legacy, **options):
    bad = [key for key in options if key != "params" and key not in _WRITE_PATCH_OBJ_LEGACY_KEYS]
    if bad:
        raise TypeError("write_patch_obj() got an unexpected keyword argument '%s'" % bad[0])
    if len(legacy) > len(_WRITE_PATCH_OBJ_LEGACY_KEYS):
        raise TypeError("write_patch_obj() takes from 5 to 6 positional arguments but %d were given"
                        % (len(legacy) + 5))
    cfg = _uv_params.bind_legacy_options(
        normalize_write_patch_obj_params, _WRITE_PATCH_OBJ_LEGACY_KEYS, legacy, options,
        "write_patch_obj")
    name = cfg["name"]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("# %s\n" % name)
        fh.write("o %s\n" % name)
        for p in np.asarray(V, float):
            fh.write("v %.8f %.8f %.8f\n" % (p[0], p[1], p[2]))
        for uv in np.asarray(VT, float):
            fh.write("vt %.8f %.8f\n" % (uv[0], uv[1]))
        for f, t in zip(F, FT):
            fh.write("f " + " ".join("%d/%d" % (int(v) + 1, int(q) + 1)
                                     for v, q in zip(f, t)) + "\n")
    return path


def _source_label(source_obj) -> str:
    """来源标注：仓内写仓库相对，仓外只留文件名（sha256 才是身份；下游不解析此字段）。"""
    ap = os.path.abspath(source_obj)
    rel = str(paths_hash.repo_rel(ap))
    if rel != ap:
        return rel
    return os.path.basename(ap)


def write_reference(out_dir, source_obj, islands, target_cut_mm=None, name=None):
    """抽离并写 ref.obj / cut.json / manifest.json 到 out_dir。"""
    t0 = time.time()
    V, VT, F, FT = core.load_obj(source_obj)
    Vw, Fw = weld_mesh_vertices(V, F)
    kw = [i for i, f in enumerate(Fw) if len({int(v) for v in f}) >= 3]
    labels, n_total_islands = face_island_labels(Vw, VT, [Fw[i] for i in kw], [FT[i] for i in kw])
    V2, VT2, F2, FT2, cut_edges, stats = extract_patch(
        V, VT, F, FT, islands, target_cut_mm=target_cut_mm)
    os.makedirs(out_dir, exist_ok=True)
    obj_name = "ref.obj"
    cut_name = "cut.json"
    write_patch_obj(os.path.join(out_dir, obj_name), V2, VT2, F2, FT2, name=name or "uv_weld_reference")
    write_json(os.path.join(out_dir, cut_name),
               {"cut_edges": cut_edges,
                "cut_length_mm": stats["cut_length_mm"],
                "note": "0-based 3D vertex edges; cross-UV-island seam of extracted patch"},
               indent=1)
    manifest = {
        "schema": "uv_weld_reference/v1",
        "name": name or "local_uv_weld_reference",
        "kind": "local_reference_fixture",
        "is_original_target": False,
        "note": "本机真实资产抽离的固定参照物；不是原始 392 岛基线，也不能替代原目标资产验收。",
        "source": {
            "path": _source_label(source_obj),
            "sha256": paths_hash.file_digest(source_obj),
            "faces": len(F),
            "vertices_raw": len(V),
            "vertices_welded": len(Vw),
            "islands": int(n_total_islands),
            "weld": "0.1mm quantized (core.mesh_io.weld_key)",
        },
        "extract": {
            "island_ids": [int(x) for x in islands],
            "target_cut_mm": (None if target_cut_mm is None else float(target_cut_mm)),
            "tool": "tools/uv/uv_weld_reference.py",
        },
        "files": {"obj": obj_name, "cut_edges": cut_name},
        "stats": stats,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "runtime_s": round(time.time() - t0, 3),
    }
    write_json(os.path.join(out_dir, "manifest.json"), manifest, indent=1)
    return manifest


def load_manifest(manifest_path):
    """读取 manifest 并把相对文件路径解析到 manifest 所在目录。"""
    manifest_path = os.path.abspath(manifest_path)
    with open(manifest_path, encoding="utf-8") as fh:
        m = json.load(fh)
    base = os.path.dirname(manifest_path)
    files = m.get("files") or {}

    def resolve(key):
        val = files.get(key)
        if not val:
            return None
        return val if os.path.isabs(val) else os.path.normpath(os.path.join(base, val))

    return {
        "manifest": manifest_path,
        "meta": m,
        "obj": resolve("obj"),
        "cut_edges": resolve("cut_edges"),
        "short_cut_edges": resolve("short_cut_edges"),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="从本机真实 UV OBJ 抽离固定增量缝合参照物")
    ap.add_argument("--obj", required=True)
    ap.add_argument("--islands", default=None, help="逗号分隔 UV 岛 ID；省略时配合 --list-seams")
    ap.add_argument("--list-seams", action="store_true", help="列出跨 UV 岛缝长度排行，不写文件")
    ap.add_argument("--top", type=int, default=12)
    ap.add_argument("--target-cut-mm", type=float, default=None,
                    help="只沿边界环连续取最接近该毫米数的切口前缀；省略取全部跨岛缝")
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--name", default=None)
    args = ap.parse_args(argv)
    V, VT, F, FT = core.load_obj(args.obj)
    V, F = weld_mesh_vertices(V, F)
    keep = [i for i, f in enumerate(F) if len({int(v) for v in f}) >= 3]
    F = [F[i] for i in keep]; FT = [FT[i] for i in keep]
    labels, n = face_island_labels(V, VT, F, FT)
    if args.list_seams:
        recs = seam_edges(V, VT, F, FT, labels)
        by_pair = collections.defaultdict(lambda: [0.0, 0])
        for r in recs:
            by_pair[tuple(r["islands"])][0] += r["length_mm"]
            by_pair[tuple(r["islands"])][1] += 1
        sizes = collections.Counter(labels)
        print("faces=%d islands=%d" % (len(F), n))
        for pair, (L, cnt) in sorted(by_pair.items(), key=lambda kv: -kv[1][0])[:args.top]:
            print("islands=%d,%d faces=%d,%d cut_mm=%.1f edges=%d" % (
                pair[0], pair[1], sizes[pair[0]], sizes[pair[1]], L, cnt))
        return 0
    if not args.islands or not args.out_dir:
        ap.error("--islands and --out-dir are required unless --list-seams is used")
    islands = [int(x) for x in args.islands.split(",") if x.strip()]
    m = write_reference(args.out_dir, args.obj, islands,
                        target_cut_mm=args.target_cut_mm, name=args.name)
    print(json.dumps({"manifest": os.path.abspath(os.path.join(args.out_dir, "manifest.json")),
                      "stats": m["stats"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
