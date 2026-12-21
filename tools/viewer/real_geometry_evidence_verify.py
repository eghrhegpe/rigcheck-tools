# -*- coding: utf-8 -*-
"""真实 G1 evidence 的几何身份复核：OBJ 面号 → 舞台三角 → 缺陷几何 → 高亮坐标。

验证的是「高亮的是报告指的那块缺陷几何」，而不只是面号在范围内：
  · 原始 OBJ 哈希 / 三角化面序与报告、舞台完全一致；
  · 每条 evidence 的两面都不相邻且确实跨越彼此平面，position 同时落在两面上；
  · 报告 pen_mm/out_mm 与原始三角独立复算一致；
  · 舞台三角坐标、浏览器实际叠加层三角形坐标与 OBJ 推导出的缺陷面一致。
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

_HERE = Path(__file__).resolve()
_ROOT = _HERE.parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.mesh_io import load_obj_faces  # noqa: E402
from core.self_intersect import triangulate  # noqa: E402

UNIT_MM = 1000.0
DEFAULT_EPS_REL = 1e-6


def _load_obj(path):
    _nv, (xs, ys, zs), faces, _remap, _weld_nv = load_obj_faces(path)
    coords = np.stack([xs, ys, zs], axis=1).astype(float)
    return coords, triangulate(faces).astype(np.int64)


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _faces_sha(triangles):
    flat = np.asarray(triangles, dtype="<u4").reshape(-1)
    return hashlib.sha256(flat.tobytes()).hexdigest()


def _pt_in_tri(pt, tri, eps):
    v0, v1, v2 = tri
    e1, e2 = v1 - v0, v2 - v0
    n = np.cross(e1, e2)
    ln = float(np.linalg.norm(n))
    if ln <= 0:
        return False
    ax, ay, az = abs(n[0]), abs(n[1]), abs(n[2])
    if ax >= ay and ax >= az:
        p2, t2 = (pt[1], pt[2]), [(v0[1], v0[2]), (v1[1], v1[2]), (v2[1], v2[2])]
    elif ay >= az:
        p2, t2 = (pt[0], pt[2]), [(v0[0], v0[2]), (v1[0], v1[2]), (v2[0], v2[2])]
    else:
        p2, t2 = (pt[0], pt[1]), [(v0[0], v0[1]), (v1[0], v1[1]), (v2[0], v2[1])]

    def cross2(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    signs = [cross2(t2[i], t2[(i + 1) % 3], p2) for i in range(3)]
    tol = eps * max(ln, 1.0)
    return all(s >= -tol for s in signs) or all(s <= tol for s in signs)


def _pt_tri_dist(pt, tri):
    a, b, c = tri
    n = np.cross(b - a, c - a)
    n2 = float(n @ n)
    if n2 <= 1e-24:
        return 1e9, False
    proj = pt - n * float((pt - a) @ n) / n2
    inside = _pt_in_tri(proj, tri, 1e-9)
    if inside:
        return float(np.linalg.norm(pt - proj)), True
    best = 1e9
    for p, q in ((a, b), (b, c), (c, a)):
        e = q - p
        ee = float(e @ e)
        t = 0.0 if ee <= 0 else max(0.0, min(1.0, float((pt - p) @ e) / ee))
        best = min(best, float(np.linalg.norm(pt - (p + t * e))))
    return best, False


def _penetration_components(tri_a, tri_b, eps):
    best_depth = best_pen = best_out = 0.0

    def into(t_from, t_plane):
        nonlocal best_depth, best_pen, best_out
        n = np.cross(t_plane[1] - t_plane[0], t_plane[2] - t_plane[0])
        ln = float(np.linalg.norm(n))
        if ln <= 0:
            return
        u = n / ln
        vals = [float((t_from[i] - t_plane[0]) @ u) for i in range(3)]
        if not (min(vals) < -eps and max(vals) > eps):
            return
        for i in range(3):
            di = vals[i]
            proj = t_from[i] - di * u
            if _pt_in_tri(proj, t_plane, eps):
                best_depth = max(best_depth, abs(di))
                if di < 0:
                    best_pen = max(best_pen, -di)
                elif di > 0:
                    best_out = max(best_out, di)

    into(tri_a, tri_b)
    into(tri_b, tri_a)
    return best_depth, best_pen, best_out


def _seg_tri_hit(p, q, tri, eps):
    v0, v1, v2 = tri
    n = np.cross(v1 - v0, v2 - v0)
    ln = float(np.linalg.norm(n))
    if ln <= 0:
        return None
    u = n / ln
    dp, dq = float((p - v0) @ u), float((q - v0) @ u)
    if (dp > eps and dq > eps) or (dp < -eps and dq < -eps):
        return None
    den = dp - dq
    if abs(den) <= 1e-18:
        candidates = [p, q]
    else:
        t = dp / den
        if t < -1e-6 or t > 1.0 + 1e-6:
            return None
        candidates = [p + t * (q - p)]
    for pt in candidates:
        if _pt_in_tri(pt, tri, eps):
            return pt
    return None


def _triangle_intersection_points(a, b, eps):
    pts = []
    for tri, other in ((a, b), (b, a)):
        for i in range(3):
            hit = _seg_tri_hit(tri[i], tri[(i + 1) % 3], other, eps)
            if hit is not None:
                pts.append(hit)
    return pts


def _stage_coords(stage):
    pos = np.asarray(stage.get("positions") or [], dtype=float)
    if pos.ndim != 2 or pos.shape[1] != 3:
        pos = pos.reshape(-1, 3) if pos.size else np.zeros((0, 3))
    tris = np.asarray(stage.get("triangles") or [], dtype=np.int64)
    return pos, tris


def verify_geometry(obj_path, report, stage=None):
    """返回带逐 evidence 明细的复核结果；任何身份/几何不一致都写进 errors。"""
    errors = []
    obj_path = Path(obj_path)
    full_sha = _sha256_file(obj_path)
    report_sha = str(report.get("src_sha") or "")
    row = next((c for c in (report.get("checks") or [])
                if isinstance(c, dict) and c.get("code") == "SELF_INTERSECT"), None)
    if not row:
        return {"ok": False, "errors": ["报告缺 SELF_INTERSECT 行"]}
    coords, tris = _load_obj(str(obj_path))
    diag = float(np.linalg.norm(coords.max(0) - coords.min(0))) if len(coords) else 0.0
    eps = max(diag, 1e-12) * DEFAULT_EPS_REL
    face_count = int(len(tris))
    order = row.get("face_order") or {}

    checks = {
        "source_sha_matches_report": bool(report_sha) and full_sha.startswith(report_sha),
        "readout_face_count_matches_obj": (report.get("readouts") or {}).get("tri_equiv") == face_count,
        "report_face_order_matches_obj": order.get("source_sha256") == full_sha
                                          and order.get("indices_sha256") == _faces_sha(tris),
    }
    for name, passed in checks.items():
        if not passed:
            errors.append(name)

    evidence = row.get("evidence") or []
    items = []
    for i, e in enumerate(evidence):
        fa, fb = e.get("face_a"), e.get("face_b")
        rec = {"index": i, "face_a": fa, "face_b": fb, "type": e.get("type")}
        if not isinstance(fa, int) or not isinstance(fb, int) or not (0 <= fa < face_count and 0 <= fb < face_count):
            rec["ok"] = False
            rec["errors"] = ["面号缺失或越界"]
            items.append(rec)
            errors.append(f"evidence[{i}] 面号无效")
            continue
        ta, tb = tris[fa], tris[fb]
        shared = set(ta.tolist()) & set(tb.tolist())
        a, b = coords[ta], coords[tb]
        pos = np.asarray(e.get("position") or [], dtype=float)
        pos_ok = pos.shape == (3,)
        dist_a, _inside_a = _pt_tri_dist(pos, a) if pos_ok else (1e9, False)
        dist_b, _inside_b = _pt_tri_dist(pos, b) if pos_ok else (1e9, False)
        hits = _triangle_intersection_points(a, b, eps)
        hit_dist = min((float(np.linalg.norm(pos - h)) for h in hits), default=1e9) if pos_ok else 1e9
        depth, pen, out = _penetration_components(a, b, eps)
        exp_pen = round(pen * UNIT_MM, 2)
        exp_out = round(out * UNIT_MM, 2)
        rec.update({
            "non_adjacent": not shared,
            "position_on_face_a": dist_a <= max(1e-5, diag * 1e-4),
            "position_on_face_b": dist_b <= max(1e-5, diag * 1e-4),
            "triangles_intersect": bool(hits),
            "position_is_intersection_point": hit_dist <= max(1e-5, diag * 1e-4),
            "pen_depth_box_mm": [round(max(0.0, pen * UNIT_MM - 0.02), 2),
                                 round((pen + out) * UNIT_MM + 0.02, 2)],
            "computed_pen_mm": exp_pen,
            "computed_out_mm": exp_out,
            "report_pen_mm": e.get("pen_mm"),
            "report_out_mm": e.get("out_mm"),
            "pen_matches_geometry": isinstance(e.get("pen_mm"), (int, float))
            and abs(float(e["pen_mm"]) - exp_pen) <= 0.03,
            "out_matches_geometry": isinstance(e.get("out_mm"), (int, float))
            and abs(float(e["out_mm"]) - exp_out) <= 0.03,
        })
        sub_errors = [k for k in (
            "non_adjacent", "position_on_face_a", "position_on_face_b",
            "triangles_intersect", "position_is_intersection_point",
            "pen_matches_geometry", "out_matches_geometry") if not rec.get(k)]
        rec["ok"] = not sub_errors
        rec["errors"] = sub_errors
        if sub_errors:
            errors.append(f"evidence[{i}] 几何对不上：{','.join(sub_errors)}")
        items.append(rec)

    stage_summary = None
    if stage is not None:
        stage_sha = str(stage.get("stage_source_sha256") or "")
        stage_pos, stage_tris = _stage_coords(stage)
        st_checks = {
            "stage_source_sha_matches_obj": stage_sha == full_sha,
            "stage_triangles_match_obj_triangulation": stage_tris.size == tris.size
                                                       and np.array_equal(stage_tris.reshape(-1), tris.reshape(-1)),
            "stage_positions_match_obj_with_rounding": stage_pos.shape == coords.shape
                                                       and float(np.max(np.abs(stage_pos - coords))) <= 1e-4,
        }
        if stage_pos.shape == coords.shape:
            for rec in items:
                fa, fb = rec["face_a"], rec["face_b"]
                if not isinstance(fa, int) or not isinstance(fb, int):
                    continue
                rec["stage_positions_match_obj"] = (
                    float(np.max(np.abs(stage_pos[stage_tris[fa * 3:fa * 3 + 3]]
                                         - coords[tris[fa]]))) <= 1e-4
                    and float(np.max(np.abs(stage_pos[stage_tris[fb * 3:fb * 3 + 3]]
                                         - coords[tris[fb]]))) <= 1e-4)
                if not rec["stage_positions_match_obj"]:
                    st_checks["evidence_face_stage_positions_match_obj"] = False
        stage_summary = {"checks": st_checks}
        for name, passed in st_checks.items():
            if not passed:
                errors.append(name)

    faces = sorted({int(f) for e in evidence for f in (e.get("face_a"), e.get("face_b"))
                    if isinstance(f, int) and 0 <= f < face_count})
    return {
        "ok": not errors,
        "errors": errors,
        "obj": str(obj_path),
        "source_sha256": full_sha,
        "face_count": face_count,
        "faces": faces,
        "evidence": items,
        "face_order": order,
        "checks": checks,
        "stage": stage_summary,
        "max_pen_mm": max((r.get("computed_pen_mm") for r in items), default=None),
    }


def verify_highlight(highlight, stage, faces):
    """浏览器实际叠加层三角形坐标 vs 舞台中报告面号对应的三角形坐标。"""
    pos, tris = _stage_coords(stage)
    faces = sorted(int(f) for f in faces)
    expected = []
    for f in faces:
        for vi in tris[f * 3:f * 3 + 3]:
            expected.extend(float(x) for x in pos[int(vi)])
    got = [float(x) for x in (highlight or {}).get("positions") or []]
    is_mesh = bool((highlight or {}).get("isMesh"))
    ok = (is_mesh and len(got) == len(expected) and len(expected) == len(faces) * 9
          and (not expected or max(abs(a - b) for a, b in zip(got, expected)) <= 1e-4))
    return {"ok": ok, "isMesh": is_mesh, "highlighted_triangles": len(got) // 9,
            "expected_triangles": len(faces), "faces": faces,
            "max_abs_diff": (max(abs(a - b) for a, b in zip(got, expected))
                             if got and len(got) == len(expected) else None)}


def main(argv=None):
    ap = argparse.ArgumentParser(description="真实 G1 evidence 几何身份复核")
    ap.add_argument("--obj", required=True)
    ap.add_argument("--g1gate-json", required=True)
    ap.add_argument("--stage-json", default="", help="可选：/api/obj-three 返回 JSON")
    ap.add_argument("--json", default="")
    a = ap.parse_args(argv)
    rep = json.loads(Path(a.g1gate_json).read_text(encoding="utf-8"))
    stage = json.loads(Path(a.stage_json).read_text(encoding="utf-8")) if a.stage_json else None
    out = verify_geometry(a.obj, rep, stage)
    txt = json.dumps(out, ensure_ascii=False, indent=1)
    if a.json:
        Path(a.json).write_text(txt + "\n", encoding="utf-8")
    print(txt)
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())