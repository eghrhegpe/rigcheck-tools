#!/usr/bin/env python3
"""C 组主实验：5 条路线在同一批资产上的逐资产测量。

路线定义（同一低模几何、同一测量口径）：
  R1 Decimate + 原 UV 属性保留：Blender COLLAPSE 塌陷，UV 属性插值保留；
  R2 Decimate + 高模表面 UV 对应迁移：纯几何低模，面内 chart 种子一致投影迁移；
  R3 Decimate + UV 接缝保护：顶点组保护原 UV 接缝顶点，再做表面迁移；
  R4 可信 UV 保留 + 缺陷区域局部重展：R2 基础上探针挑缺陷面，xatlas 局部重展；
  R5 全量 uvunwrap 对照：同一纯几何低模全量重展（新图集，接缝口径 N/A）。

输出：
  models/<uid>__<route>.obj
  measurements/results.csv  逐资产 × 路线
  measurements/results.json  完整读数
  measurements/unverified_routes.json  未覆盖、未参与比较的路线
"""
import csv
import json
import os
import subprocess
import sys

import numpy as np

ROOT = "/home/user/dev/AI-3d-model-library/upstream/bench-2026-12-19/round2/C"
WORKTREE = "/home/user/dev/AI-3d-model-library/upstream/bench-2026-12-19/round2/worktrees/C"
BLENDER = "/home/user/blender-5.2.5-linux-x64/blender"
UVENV_PY = "/tmp/uvenv/bin/python"
MODELS = os.path.join(ROOT, "models")
MEAS = os.path.join(ROOT, "measurements")

sys.path.insert(0, WORKTREE)
from uv import uv_transfer_surface as ts  # noqa: E402
from uv import uv_defect_probe as probe  # noqa: E402
from uv import uv_local_rewrap as rewrap  # noqa: E402
from uv import uv_reuse_metrics as reuse  # noqa: E402
from uv import uv_seam_metrics as sm  # noqa: E402
from uv import uv_raster_coverage as raster  # noqa: E402
from uv import uv_semantic_check as sem  # noqa: E402
from proc_io import write_json  # noqa: E402


def read_pairs():
    rows = []
    with open(os.path.join(ROOT, "asset_pairs.csv"), encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            rows.append(r)
    return rows


def to_vtft(UVc):
    """角点 UV (nf,3,2) → (VT, FT)：去重 vt，FT 为每角点 vt 索引。"""
    seen, VT, FT = {}, [], []
    for fi in range(len(UVc)):
        row = []
        for ki in range(3):
            key = tuple(np.round(UVc[fi, ki], 6))
            if key not in seen:
                seen[key] = len(VT)
                VT.append(UVc[fi, ki])
            row.append(seen[key])
        FT.append(row)
    return np.array(VT, float), np.array(FT, int)


def write_uv_obj(path, V, F, UVc):
    if not np.isfinite(UVc).all():
        raise ValueError("cannot export OBJ with unverified UV corners")
    VT, FT = to_vtft(UVc)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        for p in V:
            fh.write("v %.6f %.6f %.6f\n" % tuple(p))
        for p in VT:
            fh.write("vt %.6f %.6f\n" % (p[0], p[1]))
        for f, row in zip(F, FT):
            fh.write("f %s\n" % " ".join("%d/%d" % (a, b + 1) for a, b in zip(f + 1, row)))


def decimate(src, geo, r1, protect):
    cmd = [BLENDER, "-b", "--python", os.path.join(ROOT, "scripts", "blender_decimate.py"),
           "--", "--src", src, "--out-geo", geo, "--out-r1", r1,
           "--protect", str(int(protect)), "--target", "5000"]
    env = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=600, env=env)
    if p.returncode != 0:
        raise RuntimeError("decimate failed: %s" % (p.stderr[-500:]))
    return p.stdout


def nearest_deviation(Vh, Fh, Vl, Fl):
    """低模面质心到高模表面最近距（几何偏差）。顶点是高模子集故不按顶点算。"""
    import trimesh
    mesh = trimesh.Trimesh(vertices=Vh, faces=Fh, process=False)
    q = trimesh.proximity.ProximityQuery(mesh)
    cent = Vl[Fl].mean(axis=1)
    _, d, _ = q.on_surface(cent)
    d = np.asarray(d, float)
    return dict(mean=round(float(d.mean()), 5), median=round(float(np.median(d)), 5),
                p95=round(float(np.percentile(d, 95)), 5), rms=round(float(np.sqrt((d ** 2).mean())), 5))


def measure_route(uid, route, Vh, Fh, UVh, Vl, Fl, UVc, route_obj,
                  transfer=None, atlas_new=False, defect_area_frac=None,
                  defect_faces=None):
    if UVc is None:
        Vl, Fl, UVc = ts.read_obj_uv(route_obj)
    if not np.isfinite(UVc).all():
        raise ValueError("cannot measure complete atlas metrics with unverified UV corners")
    VT, FT = to_vtft(UVc)
    res, root, dist = sm.measure(Vl, Fl, VT, FT, label="%s-%s" % (uid, route))
    sem_res = sem.semantic_audit(Vl, VT, Fl.tolist(), FT.tolist(), res=2048)
    cov = raster.raster_coverage(route_obj)
    reuse_f = reuse.face_reuse(Vh, Fh, UVh, Vl, Fl, UVc, alpha_texel=1.0, res=512,
                               transfer=transfer)
    reuse_t = reuse.texel_reuse(Fl, UVc, Fh, UVh, res=512)
    seam = reuse.seam_breakage(Vh, Fh, UVh, Vl, Fl, UVc, atlas_new=atlas_new)
    dev = nearest_deviation(Vh, Fh, Vl, Fl)
    return dict(
        uid=uid, route=route,
        faces=int(len(Fl)), charts=int(res["charts"]),
        dist_p50=res["dist_p50"], dist_p95=res["dist_p95"], dist_p99=res["dist_p99"],
        dist_max=res["dist_max"], seam_len_mm=res["seam_len_mm"],
        seam_per_sqrt_area=res["seam_per_sqrt_area"],
        seam_vis_frac=res["seam_vis_frac"], seam_on_crease_frac=res["seam_on_crease_frac"],
        flipped_faces=sem_res["flipped_faces"], bad_charts=sem_res["bad_charts"],
        cross_chart_pairs=sem_res["cross_chart_pairs"],
        dormant_pairs=sem_res["dormant_pairs"],
        needle_gt_1k=sem_res["needle_faces_aspect_gt_1000"],
        out_canvas=sem_res["out_of_canvas_faces"],
        covered_frac=cov["covered_frac"], overlap_frac=cov["overlap_cells_over_covered"],
        face_reuse_frac=reuse_f["face_reuse_frac"],
        area_weighted_reuse=reuse_f["area_weighted_reuse"],
        texel_valid_hit=reuse_t["valid_hit_frac"],
        reuse_dev_texel_mean=reuse_f["dev_texel_mean"],
        reuse_dev_texel_median=reuse_f["dev_texel_median"],
        uncovered=reuse_f["uncovered"], cross_chart_faces=reuse_f["cross_chart_faces"],
        cross_chart_frac=reuse_f["cross_chart_faces"] / max(len(Fl), 1),
        seam_preserved_frac=seam["preserved_frac"],
        seam_destroyed_frac=seam["destroyed_frac"],
        seam_added_frac=seam["added_frac"],
        seam_unmatched=seam["unmatched"],
        source_seams=seam["source_seams"], low_seams=seam["low_seams"],
        defect_area_frac=defect_area_frac, defect_faces=defect_faces,
        dev_mean=dev["mean"], dev_median=dev["median"], dev_rms=dev["rms"], dev_p95=dev["p95"],
    )


def main():
    only = set()
    for a in sys.argv[1:]:
        if a.startswith("--only="):
            only.update(x for x in a.split("=", 1)[1].split(",") if x)
    pairs = read_pairs()
    results, unverified = [], []
    for r in pairs:
        uid = r["uid"]
        if only and uid not in only:
            continue
        src = r["u_obj"]
        print("=== %s <- %s" % (uid, os.path.basename(src)), flush=True)
        Vh, Fh, UVh = ts.read_obj_uv(src)
        geo = os.path.join(MODELS, "%s__geo.obj" % uid)
        geo_prot = os.path.join(MODELS, "%s__geo_prot.obj" % uid)
        r1 = os.path.join(MODELS, "%s__R1.obj" % uid)
        r3 = os.path.join(MODELS, "%s__R3.obj" % uid)

        if not os.path.exists(geo):
            decimate(src, geo, r1, protect=0)
        if not os.path.exists(geo_prot):
            decimate(src, geo_prot, r3, protect=1)

        Vl, Fl, _ = ts.read_obj_uv(geo)
        # R2 表面迁移（面内 chart 种子一致投影）
        tr2 = ts.transfer_surface(Vh, Fh, UVh, Vl, Fl)
        uv2 = tr2["low_uvc"]
        # R3 保护几何 + 表面迁移
        Vl3, Fl3, _ = ts.read_obj_uv(geo_prot)
        tr3 = ts.transfer_surface(Vh, Fh, UVh, Vl3, Fl3)
        uv3 = tr3["low_uvc"]
        routes = {"R1": (r1, None, None, False),
                  "R2": (os.path.join(MODELS, "%s__R2.obj" % uid), uv2, tr2, False),
                  "R3": (r3, uv3, tr3, False)}
        # 未覆盖时 R4 不制造补洞，不把上一轮的 OBJ 当作本轮证据。
        if np.isfinite(uv2).all():
            rep2 = probe.probe(Vl, Fl, uv2)
            r4 = rewrap.rewrap_local(Vl, Fl, uv2, rep2["defect_faces"], density_match=True)
            uv4 = r4["UV"]
            rep4 = probe.probe(Vl, Fl, uv4)
            routes["R4"] = (os.path.join(MODELS, "%s__R4.obj" % uid), uv4, None, False)
        else:
            unverified.append(dict(uid=uid, route="R4", reason="R2_uncovered_uv"))
        r5 = os.path.join(MODELS, "%s__R5.obj" % uid)
        if not os.path.exists(r5):
            subprocess.run([UVENV_PY, os.path.join(ROOT, "scripts", "uvunwrap_run.py"),
                            geo, r5], check=True, timeout=600,
                           env=dict(os.environ, OPENBLAS_NUM_THREADS="1"))
        routes["R5"] = (r5, None, None, True)

        for route, (obj, uvc, tr, new_atlas) in routes.items():
            if route == "R3":
                Vl_r, Fl_r, uv_r = Vl3, Fl3, uv3
            else:
                Vl_r, Fl_r, uv_r = Vl, Fl, uvc
            if uv_r is None:
                Vl_r, Fl_r, uv_r = ts.read_obj_uv(obj)
            invalid = int((~np.isfinite(uv_r).all(axis=2)).sum())
            if invalid:
                unverified.append(dict(uid=uid, route=route, reason="uncovered_uv",
                                       nonfinite_corners=invalid))
                print("  %s UNVERIFIED (%d nonfinite UV corners)" % (route, invalid), flush=True)
                continue
            if route in ("R2", "R3", "R4"):
                write_uv_obj(obj, Vl_r, Fl_r, uv_r)
            if route == "R5":
                V5, F5, UV5 = ts.read_obj_uv(obj)
                rep5 = probe.probe(V5, F5, UV5)
                m = measure_route(uid, route, Vh, Fh, UVh, V5, F5, UV5, obj,
                                  atlas_new=True,
                                  defect_area_frac=rep5["defect_area_frac"],
                                  defect_faces=len(rep5["defect_faces"]))
            elif route == "R4":
                m = measure_route(uid, route, Vh, Fh, UVh, Vl_r, Fl_r, uv_r, obj,
                                  transfer=tr2,
                                  defect_area_frac=rep4["defect_area_frac"],
                                  defect_faces=len(rep4["defect_faces"]))
            else:
                rep = probe.probe(Vl_r, Fl_r, uv_r) if uv_r is not None else None
                m = measure_route(uid, route, Vh, Fh, UVh, Vl_r, Fl_r, uv_r, obj,
                                  transfer=tr,
                                  defect_area_frac=(rep["defect_area_frac"] if rep else None),
                                  defect_faces=(len(rep["defect_faces"]) if rep else None))
            results.append(m)
            print("  %s charts=%d reuse=%.3f seam_keep=%s seam_add=%.3f defect=%.3f dev_rms=%.4f"
                  % (route, m["charts"], m["face_reuse_frac"],
                     ("NA" if m["seam_preserved_frac"] is None else "%.3f" % m["seam_preserved_frac"]),
                     m["seam_added_frac"], m["defect_area_frac"] or 0.0, m["dev_rms"]),
                  flush=True)

    write_json(os.path.join(MEAS, "unverified_routes.json"), unverified, indent=1)
    if not results:
        raise RuntimeError("no verified route measurements; see unverified_routes.json")
    fields = list(results[0].keys())
    with open(os.path.join(MEAS, "results.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(results)
    json.dump(results, open(os.path.join(MEAS, "results.json"), "w"), ensure_ascii=False, indent=1)
    print("WROTE", os.path.join(MEAS, "results.csv"))


if __name__ == "__main__":
    main()
