# -*- coding: utf-8 -*-
"""texgen_atlas_pipeline.py — Atlas Group 纹理生产闭环原型（纯 Python，无 Blender）。

流程：
  OBJ(+材质/+可选 basecolor) → UV 路线（保留 / 最小干预修复）→ 部件识别（材质优先，单材质回退 3D 壳）
  → texgen_atlas.plan_atlas_groups 等纹素预算 DP → 每组独立 0-1 图集 + 独立分辨率贴图
  → 多图集回烘单图集 → 与单图集直接采样做误差/覆盖率对照。

用途：验证「部件级多图集生产 → 按部署需求回烘单图集」闭环；默认 2K 预算，严格单 4K 只用在
--budget-res 4096 的等纹素 A/B。

用法:
  python3 texgen/texgen_atlas_pipeline.py <model.obj> --out-dir <dir> [--basecolor tex.jpg]
      [--route min_repair|preserve|xatlas] [--budget-res 2048] [--final-res 2048] [--max-groups 5]
"""
from __future__ import annotations
import argparse
import json
import os as _os
import re as _re
import sys as _sys
import time
import numpy as np
from PIL import Image

_R = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
_sys.path.insert(0, _R)
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

from proc_io import write_json  # noqa: E402
from uv import uv_semantic_core as core  # noqa: E402
from uv import uv_swap_core as SW  # noqa: E402
from uv import uv_weld_view as WV  # noqa: E402
from uv import uv_minimal_repair as MR  # noqa: E402
from uv import uv_policy as POL  # noqa: E402
from mesh.mesh_topo import lazy_union_find  # noqa: E402
import texgen_atlas as TA  # noqa: E402


# ---------------- OBJ material / geometry helpers ----------------

def obj_material_of_faces(path):
    """返回 (mats, face_material_names)：按 OBJ 面行顺序（与 core.load_obj 的 F 顺序一致）。"""
    mats, face_mats, cur = [], [], None
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                s = line.strip()
                if s.startswith("usemtl "):
                    cur = s[7:].strip()
                    if cur and cur not in mats:
                        mats.append(cur)
                elif s.startswith("f "):
                    face_mats.append(cur or "")
    except OSError:
        pass
    return mats, face_mats


def _face_area3(V, F, fi):
    fv = [int(x) for x in F[int(fi)]]
    if len(fv) < 3:
        return 0.0
    p0 = V[fv[0]]; a = 0.0
    for k in range(1, len(fv) - 1):
        a += 0.5 * float(np.linalg.norm(np.cross(V[fv[k]] - p0, V[fv[k + 1]] - p0)))
    return a


def _guess_kind(y0, y1, H):
    frac = 0.5 * (y0 + y1) / max(H, 1e-9)
    span = (y1 - y0) / max(H, 1e-9)
    if span > 0.45:
        return "body"
    if frac > 0.78:
        return "hair"
    if frac > 0.40:
        return "clothes"
    return "accessories"


def _components_by_weld(V, F):
    """按 0.1mm 焊接三维顶点求 3D 连通壳；返回 face_component 数组。"""
    view = WV.weld_topology_view(V, np.zeros((1, 2)), F, [[0] * len(f) for f in F], vertex_digits=4, uv_digits=4)
    remap = view["remap_vertex"]
    find, union, _cnt = lazy_union_find()
    for fi, f in enumerate(F):
        ws = [int(remap[int(v)]) for v in f]
        find(ws[0])
        for w in ws[1:]:
            union(ws[0], w)
    root_map = {}
    comp = np.empty(len(F), dtype=int)
    for fi, f in enumerate(F):
        r = find(int(remap[int(f[0])]))
        if r not in root_map:
            root_map[r] = len(root_map)
        comp[fi] = root_map[r]
    return comp


def build_atlas_groups(V, VT, F, FT, material_of_face=None, *, max_groups=5):
    """把面划成 Atlas Group。多材质按材质；单材质回退 0.1mm 3D 连通壳（大壳保留 + 小壳按高度归组）。"""
    V = np.asarray(V, float); F = np.asarray(F, dtype=object)
    nf = len(F)
    areas = np.array([_face_area3(V, F, fi) for fi in range(nf)], dtype=float)
    meta = {}
    for fi in range(nf):
        fv = [int(x) for x in F[fi]]
        if fv:
            pts = V[fv]
            bb = [float(pts[:, k].min()) for k in range(3)] + [float(pts[:, k].max()) for k in range(3)]
            meta[fi] = bb
    H = max((meta[fi][4] for fi in meta), default=1.0) - min((meta[fi][1] for fi in meta), default=0.0)
    mats = sorted({m for m in (material_of_face or []) if m})
    groups = []
    if len(mats) >= 2:
        by_mat = {}
        for fi, m in enumerate(material_of_face):
            by_mat.setdefault(m, []).append(fi)
        for m, faces in by_mat.items():
            kind = TA.infer_kind(m)
            groups.append(dict(name="mat_" + _re.sub(r"[^0-9A-Za-z_]+", "_", m)[:28], kind=kind,
                               faces=sorted(faces), material=m,
                               area3=float(sum(areas[fi] for fi in faces))))
        # 超预算组数时合并面积最小的组到 accessories（保留最大组）
        while len(groups) > int(max_groups):
            groups.sort(key=lambda g: -g["area3"])
            small = groups.pop()
            groups[-1]["faces"] = sorted(groups[-1]["faces"] + small["faces"])
            groups[-1]["area3"] += small["area3"]
        return groups
    # 单材质：3D 连通壳
    comp = _components_by_weld(V, F)
    nc = int(comp.max()) + 1 if nf else 0
    comp_faces = [[] for _ in range(nc)]
    comp_area = np.zeros(nc); comp_y0 = np.full(nc, 1e18); comp_y1 = np.full(nc, -1e18)
    for fi in range(nf):
        c = int(comp[fi]); comp_faces[c].append(fi); comp_area[c] += float(areas[fi])
        bb = meta[fi]; comp_y0[c] = min(comp_y0[c], bb[1]); comp_y1[c] = max(comp_y1[c], bb[4])
    order = sorted(range(nc), key=lambda c: -comp_area[c])
    keep_n = max(1, int(max_groups) - 2) if nc > int(max_groups) else nc
    for rank, c in enumerate(order[:keep_n]):
        kind = _guess_kind(comp_y0[c], comp_y1[c], H)
        groups.append(dict(name="part%02d_%s" % (rank, kind), kind=kind, faces=sorted(comp_faces[c]),
                           area3=float(comp_area[c]), source="weld_shell"))
    rest = order[keep_n:]
    if rest:
        slots = max(1, int(max_groups) - len(groups))
        if slots == 1:
            faces = sorted(fi for c in rest for fi in comp_faces[c])
            kind = _guess_kind(min(comp_y0[c] for c in rest), max(comp_y1[c] for c in rest), H)
            groups.append(dict(name="small_parts", kind="accessories" if kind != "accessories" else kind,
                               faces=faces, area3=float(sum(comp_area[c] for c in rest)), source="weld_shell"))
        else:
            mids = sorted(rest, key=lambda c: 0.5 * (comp_y0[c] + comp_y1[c]))
            half = len(mids) // 2
            for nm, sub, kind in (("small_lower", mids[:half], "accessories"),
                                  ("small_upper", mids[half:], "hair" if slots == 2 else "other")):
                if not sub:
                    continue
                faces = sorted(fi for c in sub for fi in comp_faces[c])
                groups.append(dict(name=nm, kind=kind, faces=faces,
                                   area3=float(sum(comp_area[c] for c in sub)), source="weld_shell"))
    return groups


# ---------------- multi-atlas UV / textures / bake ----------------

def _fit_uv_to_atlas(uv, pad=0.02):
    """把一组 UV 等比缩放平移到 [pad, 1-pad]（保留组内形状/相对布局）。"""
    uv = np.asarray(uv, float)
    if not len(uv):
        return uv
    lo = uv.min(0); hi = uv.max(0); span = hi - lo
    room = 1.0 - 2.0 * pad
    s = min(room / max(span[0], 1e-12), room / max(span[1], 1e-12))
    out = (uv - lo) * s
    ext = out.max(0) - out.min(0)
    out += (1.0 - ext) * 0.5
    return out


def _tris_uv(VT, F, FT, faces):
    """把面（三角/多边）展成 (m,3,2) 的 UV 三角列表。"""
    out = []
    for fi in faces:
        ft = [int(t) for t in FT[int(fi)]]
        if len(ft) < 3:
            continue
        pts = np.asarray(VT, float)[ft]
        for k in range(1, len(pts) - 1):
            out.append(np.array([pts[0], pts[k], pts[k + 1]], dtype=np.float32))
    return np.asarray(out, np.float32) if out else np.zeros((0, 3, 2), np.float32)


def _load_rgb_v0(path):
    """PIL 图 → float32 (h,w,3) 0..1，行 0 = v≈0（与 bake_by_faces 约定一致）。"""
    im = Image.open(path).convert("RGB")
    arr = np.asarray(im, np.float32) / 255.0
    return arr[::-1].copy()


def _save_rgb_v0(arr, path):
    a = np.clip(np.asarray(arr, np.float32), 0.0, 1.0)
    Image.fromarray((a[::-1] * 255.0 + 0.5).astype(np.uint8)).save(path)


def _write_multi_obj(path, group_data, mtl_name):
    """group_data: [{mat, V, VT, F}]，每组独立 0-1 图集（三角网格，已由 xatlas 重排紧密打包）。"""
    lines = ["# texgen_atlas_pipeline multi-atlas", "mtllib %s" % mtl_name]
    v_off = []; vt_off = []
    for g in group_data:
        v_off.append(len([l for l in lines if l.startswith("v ")]))
        for v in np.asarray(g["V"], float):
            lines.append("v %.6f %.6f %.6f" % (v[0], v[1], v[2]))
    for g in group_data:
        vt_off.append(len([l for l in lines if l.startswith("vt ")]))
        for t in np.asarray(g["VT"], float):
            lines.append("vt %.6f %.6f" % (float(t[0]), float(t[1])))
    for gi, g in enumerate(group_data):
        lines.append("usemtl %s" % g["mat"])
        Fp = np.asarray(g["F"], dtype=int)
        for row in Fp:
            a, b, c = (int(x) for x in row)
            lines.append("f %d/%d %d/%d %d/%d" % (
                a + 1 + v_off[gi], a + 1 + vt_off[gi],
                b + 1 + v_off[gi], b + 1 + vt_off[gi],
                c + 1 + v_off[gi], c + 1 + vt_off[gi]))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def run_pipeline(model, out_dir, *, basecolor="", route="min_repair",
                 budget_res=2048, final_res=2048, max_groups=5, pad_px=2, verbose=True):
    t0 = time.time()
    _os.makedirs(out_dir, exist_ok=True)
    V, VT, F, FT = core.load_obj(model)
    mats, face_mats = obj_material_of_faces(model)
    mat_of_face = face_mats if len(face_mats) == len(F) else None

    # 1) UV 路线：保留 / 最小干预（默认）/ xatlas 完整合法化
    route_log = {"route": route}
    if route == "min_repair":
        r = MR.minimal_repair_uv(V, VT, F, FT, res=final_res)
        VT, F, FT = r["VT"], r["F"], r["FT"]
        route_log.update({k: r["log"][k] for k in ("charts_before", "charts_after", "mirrored_charts",
                                                   "fixed_faces", "verdict")})
        route_log["overlap_fixes"] = len(r["log"].get("overlap_fixes", []))
    elif route == "xatlas":
        from uv import uv_legalize as LG
        VT2, FT2, log = LG.legalize_atlas_pipeline(V, VT, F, FT, padding=pad_px, resolution=budget_res, use_xatlas=True)
        VT, FT = VT2, FT2
        route_log.update(charts_after=int(log.get("charts_after", 0)))
    elif route != "preserve":
        raise ValueError("unknown route: %s" % route)

    # 2) 部件分组 + 等纹素预算规划（组数不超过预算能容纳的最小分辨率贴图数）
    min_res = min(TA.DEFAULT_ALLOWED_RES)
    cap_groups = max(1, min(int(max_groups), (int(budget_res) // min_res) ** 2))
    groups = build_atlas_groups(V, VT, F, FT, mat_of_face, max_groups=cap_groups)
    parts = [dict(name=g["name"], kind=g["kind"], area3=g["area3"]) for g in groups]
    plan = TA.plan_atlas_groups(parts, budget_res=int(budget_res))
    res_by_name = {g["name"]: int(g["res"]) for g in plan["groups"]}

    # 3) 每组独立 0-1 图集 + 独立分辨率贴图
    src_img = _load_rgb_v0(basecolor) if basecolor and _os.path.isfile(basecolor) else None
    single_uv_tris = _tris_uv(VT, F, FT, list(range(len(F))))
    tex_dir = _os.path.join(out_dir, "textures")
    _os.makedirs(tex_dir, exist_ok=True)
    group_data = []
    group_metrics = []
    for gi, g in enumerate(groups):
        faces = g["faces"]
        # 把该组拆成 (3D 顶点, UV 角点) 成对顶点的三角网格（xatlas packer 要求 V/UV 对齐）
        pairs = {}; tri_uv_ids = []; tri_v_ids = []
        faceset = set(int(fi) for fi in faces)
        for fi in faces:
            fv = [int(v) for v in F[fi]]; ft = [int(t) for t in FT[fi]]
            ids = []
            for v, t in zip(fv, ft):
                key = (v, t)
                if key not in pairs:
                    pairs[key] = len(pairs)
                ids.append(pairs[key])
            for k in range(1, len(fv) - 1):
                tri_v_ids.append([ids[0], ids[k], ids[k + 1]])
                tri_uv_ids.append([ft[0], ft[k], ft[k + 1]])
        pairs_list = list(pairs.keys())
        Vc = np.asarray(V, float)[[v for v, _t in pairs_list]]
        UVc = np.asarray(VT, float)[[t for _v, t in pairs_list]]
        Ft = np.asarray(tri_v_ids, dtype=np.uint32)
        src_tris = np.asarray(VT, float)[np.asarray(tri_uv_ids, dtype=int)].astype(np.float32)
        res = res_by_name.get(g["name"], int(budget_res))
        # 用 xatlas 原生 packer 把组内 chart 紧密重排到独立 0-1 图集（保留形状，仅平移/旋转/整体缩放）
        from uv import uv_legalize as _LG
        pk = _LG.xatlas_pack_existing(Vc, UVc, Ft, None, padding=pad_px, resolution=res)
        Vg = np.asarray(pk["V"], float)
        Fp = np.asarray([[int(x) for x in row] for row in pk["F"]], dtype=int)
        VTg = np.asarray(pk["VT"], float)
        dst_tris = VTg[Fp].astype(np.float32)
        util = float(pk["meta"].get("utilization", 0.0))
        mat_name = "atlas_" + _re.sub(r"[^0-9A-Za-z_]+", "_", g["name"])
        rec = dict(name=g["name"], mat=mat_name, res=res, V=Vg, VT=VTg, F=Fp)
        group_data.append(rec)
        tex_path = _os.path.join(tex_dir, "%s_basecolor.png" % mat_name)
        if src_img is not None:
            out, mask = SW.bake_by_faces(src_tris, dst_tris, src_img, res, pad_iters=pad_px)
            _save_rgb_v0(out, tex_path)
            cov = float(mask.mean())
        else:
            chk = np.zeros((res, res, 3), np.float32)
            yy, xx = np.mgrid[0:res, 0:res]
            cells = (xx // max(res // 16, 1) + yy // max(res // 16, 1)) % 2
            col = np.array([0.75, 0.55, 0.45] if gi % 2 == 0 else [0.45, 0.6, 0.75], np.float32)
            chk[:] = col * (0.75 + 0.25 * cells[..., None])
            out, mask = SW.bake_by_faces(dst_tris, dst_tris, chk, res, pad_iters=pad_px)
            _save_rgb_v0(out, tex_path)
            cov = float(mask.mean())
        group_metrics.append(dict(name=g["name"], kind=g["kind"], faces=len(faces), tris=int(len(Fp)),
                                  area3=round(g["area3"], 4), res=res, texels=int(res * res),
                                  xatlas_utilization=round(util, 4), atlas_coverage=round(cov, 4),
                                  texture=tex_path, src_tris=src_tris, dst_tris=dst_tris))
        if verbose:
            print("  group %d/%d %-16s kind=%-11s faces=%d tris=%d res=%d util=%.3f cov=%.3f" % (
                gi + 1, len(groups), g["name"], g["kind"], len(faces), len(Fp), res, util, cov), flush=True)

    # 4) 导出多图集 OBJ/MTL
    multi_obj = _os.path.join(out_dir, "multi_atlas.obj")
    mtl_name = "multi_atlas.mtl"
    _write_multi_obj(multi_obj, group_data, mtl_name)
    with open(_os.path.join(out_dir, mtl_name), "w", encoding="utf-8") as fh:
        for rec, gm in zip(group_data, group_metrics):
            fh.write("newmtl %s\nKa 0 0 0\nKd 1 1 1\nmap_Kd textures/%s_basecolor.png\n\n" % (
                rec["mat"], rec["mat"]))

    # 5) 多图集 → 单图集回烘，并与单图集直接采样比较
    bake_stats = {}
    if src_img is not None:
        direct_img, direct_mask = SW.bake_by_faces(single_uv_tris, single_uv_tris, src_img, final_res, pad_iters=pad_px)
        _save_rgb_v0(direct_img, _os.path.join(out_dir, "direct_single_%d.png" % final_res))
        round_img = np.zeros((final_res, final_res, 3), np.float32)
        round_mask = np.zeros((final_res, final_res), bool)
        for rec, gm in zip(group_data, group_metrics):
            g_img = _load_rgb_v0(gm["texture"])
            dst_uv = _tris_uv(VT, F, FT, gm["_faces"]) if "_faces" in gm else None
            # 按组建立原始面→三角顺序映射：直接用 group 保存的 faces 顺序
            faces = next(gg["faces"] for gg in groups if gg["name"] == gm["name"])
            dst_uv = _tris_uv(VT, F, FT, faces)
            b, m = SW.bake_by_faces(gm["dst_tris"], dst_uv, g_img, final_res, pad_iters=pad_px)
            round_img[m] = b[m]; round_mask |= m
        _save_rgb_v0(round_img, _os.path.join(out_dir, "single_baked_%d.png" % final_res))
        common = direct_mask & round_mask
        if common.any():
            d = np.abs(direct_img[common] - round_img[common]) * 255.0
            mae = float(d.mean()); rmse = float(np.sqrt(((direct_img[common] - round_img[common]) ** 2).mean()) * 255.0)
            p95 = float(np.percentile(d, 95)); p99 = float(np.percentile(d, 99))
        else:
            mae = rmse = p95 = p99 = None
        bake_stats = dict(final_res=int(final_res), direct_coverage=round(float(direct_mask.mean()), 4),
                          roundtrip_coverage=round(float(round_mask.mean()), 4),
                          common_coverage=round(float(common.mean()), 4),
                          mae_255=round(mae, 3) if mae is not None else None,
                          rmse_255=round(rmse, 3) if rmse is not None else None,
                          p95_255=round(p95, 3) if p95 is not None else None,
                          p99_255=round(p99, 3) if p99 is not None else None,
                          direct_image=_os.path.join(out_dir, "direct_single_%d.png" % final_res),
                          roundtrip_image=_os.path.join(out_dir, "single_baked_%d.png" % final_res))
        # 对比预览：direct | roundtrip | 差异×4
        try:
            diff = np.clip(np.abs(direct_img - round_img) * 4.0, 0, 1)
            gap = np.array([0.12, 0.12, 0.14], np.float32)
            panels = []
            for arr in (direct_img, round_img, diff):
                a = arr.copy(); a[~direct_mask & ~round_mask] = gap
                panels.append(Image.fromarray((np.clip(a[::-1], 0, 1) * 255).astype(np.uint8)))
            wsum = sum(p.width for p in panels); h = panels[0].height
            montage = Image.new("RGB", (wsum, h))
            x = 0
            for p in panels:
                montage.paste(p, (x, 0)); x += p.width
            montage.save(_os.path.join(out_dir, "preview_compare.png"))
            bake_stats["preview"] = _os.path.join(out_dir, "preview_compare.png")
        except Exception as exc:  # pragma: no cover
            bake_stats["preview_error"] = str(exc)

    # 6) 汇总
    sim = TA.simulate_budget({gm["res"]: sum(1 for x in group_metrics if x["res"] == gm["res"]) for gm in group_metrics})
    baseline = TA.simulate_budget({int(budget_res): 1})
    manifest = dict(
        schema="texgen_atlas_pipeline/1", model=_os.path.abspath(model), basecolor=_os.path.abspath(basecolor) if basecolor else None,
        route=route_log, uv_route=route,
        parts=[dict(name=g["name"], kind=g["kind"], area3=round(g["area3"], 4), faces=len(g["faces"])) for g in groups],
        budget_res=int(budget_res), final_res=int(final_res),
        budget=sim, baseline=baseline, budget_used_frac=round(float(sim["total_texels"]) / float(baseline["total_texels"]), 4),
        material_slots=len(groups), draw_call_estimate=len(groups),
        group_metrics=[{k: v for k, v in gm.items() if k not in ("src_tris", "dst_tris")} for gm in group_metrics],
        bake=bake_stats, files=dict(multi_atlas_obj=multi_obj,
                                     single_baked=_os.path.join(out_dir, "single_baked_%d.png" % final_res),
                                     manifest=_os.path.join(out_dir, "manifest.json")),
        elapsed_s=round(time.time() - t0, 2),
    )
    write_json(_os.path.join(out_dir, "manifest.json"), manifest)
    if verbose:
        print("ATLAS_PIPE %s route=%s groups=%d texels=%d/%d (%.1f%%) base_mip=%.1fMiB bake=%s elapsed=%.1fs" % (
            _os.path.basename(model), route, len(groups), sim["total_texels"], baseline["total_texels"],
            100.0 * manifest["budget_used_frac"], sim["mipmap_mib"],
            ("mae=%.2f rmse=%.2f p99=%.2f" % (bake_stats.get("mae_255") or 0, bake_stats.get("rmse_255") or 0,
                                               bake_stats.get("p99_255") or 0)) if bake_stats else "skip(no basecolor)",
            manifest["elapsed_s"]))
    return manifest


def main(argv=None):
    ap = argparse.ArgumentParser(description="Atlas Group 纹理生产闭环（多图集生产 + 单图集回烘）")
    ap.add_argument("model")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--basecolor", default="")
    ap.add_argument("--route", default="min_repair", choices=("min_repair", "preserve", "xatlas"))
    ap.add_argument("--budget-res", type=int, default=2048)
    ap.add_argument("--final-res", type=int, default=2048)
    ap.add_argument("--max-groups", type=int, default=5)
    ap.add_argument("--pad-px", type=int, default=2)
    a = ap.parse_args(argv)
    m = run_pipeline(a.model, a.out_dir, basecolor=a.basecolor, route=a.route,
                     budget_res=a.budget_res, final_res=a.final_res, max_groups=a.max_groups, pad_px=a.pad_px)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
