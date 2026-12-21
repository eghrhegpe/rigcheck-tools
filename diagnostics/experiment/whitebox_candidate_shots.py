# -*- coding: utf-8 -*-
"""whitebox_candidate_shots.py — 候选级局部几何截图与人工标注模板（只读资产）。

    python diagnostics/experiment/whitebox_candidate_shots.py \
        --sheet out/白模候选证据标注表.json --out-dir out/shots \
        --ids '<id1>,<id2>' 或 --limit 12 [--rules SELF_INTERSECT,WELD_STUCK]

## 做什么

- 按候选 ID 读取标注表，打开对应资产（只读），用与 g1gate/标注表相同的
  `mesh_topology` + `self_intersect.triangulate` 面号，渲染：
  - `<base>_local.png`：A+B 同时高亮的局部特写；
  - `<base>_local_a.png` / `<base>_local_b.png`：A/B 单显（双方分组都有映射时生成）；
  - `<base>_context.png`：整模上下文。
- 高亮实际涉及的几何：SELF_INTERSECT 的 face_a（红）/ face_b（青），
  WELD_STUCK / BURIED_SHEET 双方分组（红/青，位置近邻三角，非精确接触面），
  PART/CONTROL 按候选中心选分件局部邻域（保留淡琥珀完整分件轮廓）。
- 证据身份硬校验：资产 SHA256 + 三角化面序摘要 + `candidate_ref` 先由快照校验；
  render 前再校验 `source_mesh_sha256`，SELF_INTERSECT 另校验 `triangulation_rev`、
  `face_a/b_vertex_ids` 与 `face_a/b_geometry_sha256`。任一不匹配即 IDENTITY_REJECTED，
  不生成/覆盖可信定位图。
- 证据等级写入 manifest：EXACT（精确面号）/ APPROX（位置近邻三角，非精确面）/
  PART_ONLY（仅分件或局部邻域）/ UNLOCATED。
- 输出 `manifest.json`、`index.md`（候选 ID 可点击跳到截图）和
  `labels_template.json`（含 candidate_ref/candidate_id/source_mesh_sha256/evidence_grade
  及 label/annotator/reviewer/review_status/reviewed_at/evidence/basis），填好后可传给
  `whitebox_label_sheet.py --labels`。
- 不修改资产、旧报告、生产 if 规则与阈值；不改现有标注表。
"""

from __future__ import annotations

import argparse
import json
import math
import os as _boot_os, sys as _boot_sys  # noqa: E402
from pathlib import Path

_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _ROOT)

from paths_hash import sha256_file, text_digest  # noqa: E402

import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H = 1200, 900
BG = (245, 246, 248)
C_A = (229, 57, 53)      # face_a / part_a / source
C_B = (0, 172, 193)      # face_b / part_b / target


class IdentityError(ValueError):
    """候选几何身份与当前资产/三角化不一致：拒绝生成可信定位图。"""


def _font(size=18, bold=False):
    name = "NotoSansCJK-Bold.ttc" if bold else "NotoSansCJK-Regular.ttc"
    for path in ("/usr/share/fonts/opentype/noto/" + name,
                 "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _verify_source_identity(item, source_sha):
    from core.evidence_version import sha256_problem
    rule = item.get("rule")
    stored = item.get("source_mesh_sha256")
    if stored is None:
        if rule == "SELF_INTERSECT":
            raise IdentityError("source_mesh_sha256_missing")
        return {"verified": False, "source_mesh_sha256": source_sha}
    problem = sha256_problem(stored)
    if problem:
        raise IdentityError("source_mesh_sha256_invalid:" + problem)
    if stored != source_sha:
        raise IdentityError("source_mesh_sha256_mismatch")
    return {"verified": True, "source_mesh_sha256": source_sha}


def _verify_face_identity(item, coords, tri, source_sha):
    from diagnostics.experiment.whitebox_label_sheet import (
        TRIANGULATION_REV, triangle_geometry_sha256)
    info = _verify_source_identity(item, source_sha)
    if item.get("rule") != "SELF_INTERSECT":
        return info
    if item.get("triangulation_rev") != TRIANGULATION_REV:
        raise IdentityError("triangulation_rev_mismatch")
    if coords is None or tri is None:
        raise IdentityError("mesh_not_loaded")
    face_sha = {}
    for role in ("a", "b"):
        fi = item.get("face_" + role)
        vids = item.get("face_%s_vertex_ids" % role)
        want_sha = item.get("face_%s_geometry_sha256" % role)
        if (not isinstance(fi, int) or isinstance(fi, bool)
                or fi < 0 or fi >= len(tri)):
            raise IdentityError("face_%s_index_invalid" % role)
        actual_vids = [int(v) for v in tri[fi]]
        if vids != actual_vids:
            raise IdentityError("face_%s_vertex_ids_mismatch" % role)
        actual_sha = triangle_geometry_sha256(coords, actual_vids)
        if not want_sha or want_sha != actual_sha:
            raise IdentityError("face_%s_geometry_sha256_mismatch" % role)
        face_sha[role] = actual_sha
    info.update({"triangulation_rev": TRIANGULATION_REV, "face_sha256": face_sha})
    return info


def _verify_identity(item, coords, tri, source_sha):
    return _verify_face_identity(item, coords, tri, source_sha)


def safe_base(candidate_id, rule):
    h = text_digest(str(candidate_id), "sha1", short=12)
    return "%s_%s" % (str(rule or "CAND").lower(), h)


def _load_mesh(asset):
    from core import mesh_topology, part_peek
    from core import self_intersect as SI
    topo = mesh_topology.build(asset)
    pa = part_peek.analyze(asset, vertex_maps=True, topo=topo, with_bowtie=False)
    coords = np.asarray(topo.coords, dtype=float)
    tri = SI.triangulate(topo.faces)
    vc = pa.get("vertex_comp") or []
    tri_parts = np.full(len(tri), -1, dtype=np.int32)
    for i, t in enumerate(tri):
        for v in t:
            iv = int(v)
            if 0 <= iv < len(vc) and vc[iv] is not None and int(vc[iv]) >= 0:
                tri_parts[i] = int(vc[iv])
                break
    return topo, pa, coords, tri, tri_parts


def _tri_centers(coords, tri):
    return coords[tri].mean(axis=1)


def _select_highlight(item, coords, tri, tri_parts):
    """返回 {a_idx, b_idx, faint_idx, anchor, local_r, desc, grade, grade_detail}。"""
    rule = item.get("rule")
    n = len(tri)
    a_idx, b_idx, faint_idx = set(), set(), set()
    pos = None
    desc = []
    grade = "UNLOCATED"
    grade_detail = ""
    if rule == "SELF_INTERSECT":
        fa, fb = item.get("face_a"), item.get("face_b")
        if isinstance(fa, int) and 0 <= fa < n:
            a_idx.add(fa)
        if isinstance(fb, int) and 0 <= fb < n:
            b_idx.add(fb)
        pos = item.get("position")
        if pos is None and (a_idx or b_idx):
            ids = list(a_idx | b_idx)
            pos = coords[tri[ids]].reshape(-1, 3).mean(axis=0).tolist()
        local_r = 0.03
        if a_idx or b_idx:
            pts = coords[tri[list(a_idx | b_idx)]].reshape(-1, 3)
            span = float(np.linalg.norm(pts.max(axis=0) - pts.min(axis=0)))
            local_r = min(0.25, max(0.02, span * 2.0))
        desc.append("face_a=%s  face_b=%s  %s" % (
            fa, fb, item.get("type") or ""))
        desc.append("pen=%s mm  out=%s mm  parts=%s" % (
            item.get("pen_mm"), item.get("out_mm"), item.get("parts")))
        if a_idx and b_idx:
            grade = "EXACT"
            grade_detail = "exact face_a/face_b triangle indices (contract-verified)"
        elif a_idx or b_idx or item.get("parts"):
            grade = "PART_ONLY"
            grade_detail = "face index invalid; only part mapping available"
        else:
            grade = "UNLOCATED"
            grade_detail = "no face or part mapping"
    elif rule == "WELD_STUCK":
        pa_i, pb_i = item.get("part_a"), item.get("part_b")
        pos = item.get("position")
        if pos is not None and pa_i is not None and pb_i is not None:
            p = np.asarray(pos, dtype=float)
            cen = _tri_centers(coords, tri)
            for pid, bucket in ((pa_i, a_idx), (pb_i, b_idx)):
                cand = np.flatnonzero(tri_parts == int(pid))
                if len(cand):
                    d = np.linalg.norm(cen[cand] - p, axis=1)
                    near = cand[np.argsort(d)[:60]]
                    bucket.update(int(x) for x in near)
        local_r = 0.06
        desc.append("gap=%s mm  part_a=%s  part_b=%s" % (
            item.get("gap_mm"), item.get("part_a"), item.get("part_b")))
        if a_idx and b_idx:
            grade = "APPROX"
            grade_detail = "seam position + nearest 60 triangles per part (not exact contact faces)"
        elif a_idx or b_idx:
            grade = "PART_ONLY"
            grade_detail = "only one side's triangles mapped from seam position"
        else:
            grade = "UNLOCATED"
            grade_detail = "no triangles mapped"
    elif rule == "BURIED_SHEET":
        pa_i, pb_i = item.get("source_part"), item.get("target_shell")
        pos = item.get("center")
        if pos is not None:
            p = np.asarray(pos, dtype=float)
            cen = _tri_centers(coords, tri)
            for pid, bucket in ((pa_i, a_idx), (pb_i, b_idx)):
                if pid is None:
                    continue
                cand = np.flatnonzero(tri_parts == int(pid))
                if len(cand):
                    d = np.linalg.norm(cen[cand] - p, axis=1)
                    near = cand[np.argsort(d)[:80]]
                    bucket.update(int(x) for x in near)
        local_r = 0.09
        from diagnostics.experiment.whitebox_label_sheet import buried_readout
        desc.append(buried_readout(item))
        desc.append("source=#%s  target=#%s  src_tris=%s" % (
            pa_i, pb_i, item.get("source_triangles")))
        if a_idx and b_idx:
            grade = "APPROX"
            grade_detail = "buried center + nearest 80 triangles per part (not exact buried triangles)"
        elif a_idx or b_idx:
            grade = "PART_ONLY"
            grade_detail = "only one side's triangles mapped from buried center"
        else:
            grade = "UNLOCATED"
            grade_detail = "no triangles mapped"
    else:
        pid = item.get("part")
        pos = item.get("center")
        local_r = 0.15
        if pid is not None:
            cand = np.flatnonzero(tri_parts == int(pid))
            if len(cand):
                cen = _tri_centers(coords, tri)
                anchor = (np.asarray(pos, dtype=float) if pos is not None
                          else cen[cand].mean(axis=0))
                bb = coords[tri[cand]].reshape(-1, 3)
                diag = float(np.linalg.norm(bb.max(axis=0) - bb.min(axis=0)))
                local_r = min(0.35, max(0.06, diag * 0.18))
                d = np.linalg.norm(cen[cand] - anchor, axis=1)
                near = cand[d <= local_r]
                if len(near) < 24:
                    near = cand[np.argsort(d)[:min(80, len(cand))]]
                elif len(near) > 350:
                    near = cand[np.argsort(d)[:350]]
                a_idx.update(int(x) for x in near)
                faint_idx.update(int(x) for x in cand)
                if pos is None:
                    pos = anchor.tolist()
                grade = "PART_ONLY"
                grade_detail = "part-local neighborhood %d/%d triangles within %.3f m; full part outline tinted" % (
                    len(a_idx), len(cand), local_r)
                desc.append("part=#%s local %d/%d tris  %s" % (
                    pid, len(a_idx), len(cand),
                    item.get("reason") or item.get("severity") or rule))
            else:
                grade = "UNLOCATED"
                grade_detail = "part has no triangles mapped"
                desc.append("part=#%s  no triangles mapped" % pid)
        else:
            grade = "UNLOCATED"
            grade_detail = "candidate has no part index"
            desc.append("part=None")
    if pos is None:
        pos = [float(x) for x in coords.mean(axis=0)]
    else:
        pos = [float(x) for x in pos]
    return {
        "a_idx": a_idx, "b_idx": b_idx, "faint_idx": faint_idx,
        "anchor": np.asarray(pos, dtype=float), "local_r": local_r,
        "desc": desc, "grade": grade, "grade_detail": grade_detail,
    }


def _camera(coords, target, radius, margin=0.88):
    """等轴正交相机：返回 (right, up, forward, target, half_h, aspect)。"""
    back = np.array([1.0, -1.0, 0.72], dtype=float)
    back /= np.linalg.norm(back)
    forward = -back
    world_up = np.array([0.0, 0.0, 1.0])
    right = np.cross(forward, world_up)
    right /= max(1e-9, np.linalg.norm(right))
    up = np.cross(right, forward)
    rel = coords - target
    x = rel @ right
    y = rel @ up
    half_w = max(abs(float(x.min())), abs(float(x.max()))) / margin
    half_h = max(abs(float(y.min())), abs(float(y.max()))) / margin
    if radius is not None:
        half_w = max(half_w, radius)
        half_h = max(half_h, radius)
    aspect = W / float(H)
    half_h = max(half_h, half_w / aspect)
    half_w = half_h * aspect
    return right, up, forward, target, half_h, aspect, half_w


def _render(coords, tri, tri_parts, a_idx, b_idx, anchor, radius,
            title, lines, out_path, label_a="A", label_b="B",
            draw_b_first=False, faint_idx=None, show_a=True, show_b=True,
            view_label=None):
    """软件光栅化：画家算法 + 高亮面顶层叠画；radius=None 为整模上下文。"""
    faint_idx = faint_idx or set()
    target = anchor if radius is not None else coords.mean(axis=0)
    # 局部视图按锚点取景；上下文按全模型取景。
    if radius is None:
        right, up, forward, target, half_h, aspect, half_w = _camera(
            coords, target, None, margin=0.90)
    else:
        back = np.array([1.0, -1.0, 0.72], dtype=float)
        back /= np.linalg.norm(back)
        forward = -back
        world_up = np.array([0.0, 0.0, 1.0])
        right = np.cross(forward, world_up)
        right /= max(1e-9, np.linalg.norm(right))
        up = np.cross(right, forward)
        aspect = W / float(H)
        half_h = max(radius * 0.78, radius / aspect)
        half_w = half_h * aspect
    scale = min((W * 0.94) / (2.0 * max(half_w, 1e-9)),
                (H * 0.86) / (2.0 * max(half_h, 1e-9)))

    rel = coords - target
    px = rel @ right
    py = rel @ up
    pz = rel @ forward
    vx = W * 0.5 + px * scale
    vy = H * 0.52 - py * scale

    img = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(img)
    # 背景网格帮助判断尺度
    step = 60
    for gx in range(0, W, step):
        draw.line([(gx, 0), (gx, H)], fill=(234, 236, 240), width=1)
    for gy in range(0, H, step):
        draw.line([(0, gy), (W, gy)], fill=(234, 236, 240), width=1)

    v = coords[tri]
    nrm = np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0])
    nlen = np.linalg.norm(nrm, axis=1)
    nlen[nlen < 1e-12] = 1.0
    nrm = nrm / nlen[:, None]
    light = np.array([0.35, -0.45, 0.82])
    light /= np.linalg.norm(light)
    shade = 0.55 + 0.45 * np.abs(nrm @ light)

    order = np.argsort(-pz[tri].mean(axis=1))
    order = order[:200000]
    hidden = set()
    if show_a:
        hidden.update(a_idx)
    if show_b:
        hidden.update(b_idx)
    for ti in order:
        xs = vx[tri[ti]]
        ys = vy[tri[ti]]
        if xs.max() < 0 or xs.min() > W or ys.max() < 0 or ys.min() > H:
            continue
        if ti in hidden:
            continue
        if faint_idx and ti in faint_idx:
            k = 0.55 + 0.45 * float(shade[ti])
            fill = (int(255 * k), int(205 * k), int(150 * k))
        else:
            g = int(200 * float(shade[ti]))
            fill = (g, g + 2, g + 5)
        pts = [(float(xs[0]), float(ys[0])), (float(xs[1]), float(ys[1])),
               (float(xs[2]), float(ys[2]))]
        draw.polygon(pts, fill=fill)
    # 高亮面顶层叠画（红色 a / 青色 b），确保被包裹的相交面也能看到。
    groups = []
    if show_a:
        groups.append((a_idx, C_A))
    if show_b:
        groups.append((b_idx, C_B))
    if draw_b_first:
        groups.reverse()
    for idxs, color in groups:
        for ti in sorted(idxs):
            xs = vx[tri[ti]]
            ys = vy[tri[ti]]
            pts = [(float(xs[0]), float(ys[0])), (float(xs[1]), float(ys[1])),
                   (float(xs[2]), float(ys[2]))]
            draw.polygon(pts, fill=color)
            draw.line(pts + [pts[0]], fill=(30, 30, 30), width=3)
    # 锚点标记（仅局部视图）
    if radius is not None:
        ax = W * 0.5 + float((anchor - target) @ right) * scale
        ay = H * 0.52 - float((anchor - target) @ up) * scale
        r = 16
        draw.ellipse([ax - r, ay - r, ax + r, ay + r], outline=(255, 193, 7), width=3)
        draw.line([(ax - r - 8, ay), (ax + r + 8, ay)], fill=(255, 193, 7), width=2)
        draw.line([(ax, ay - r - 8), (ax, ay + r + 8)], fill=(255, 193, 7), width=2)

    # A/B 面指示气泡（避免相交面重叠时看不清哪块是 face_a / face_b）
    def _callout(text, pt, bg, dx, dy):
        f = _font(17, True)
        tw = draw.textlength(text, font=f) + 14
        x0 = min(max(8, pt[0] + dx), W - tw - 8)
        y0 = min(max(100, pt[1] + dy), H - 140)
        draw.rectangle([x0, y0, x0 + tw, y0 + 28], fill=bg)
        draw.text((x0 + 7, y0 + 3), text, fill=(255, 255, 255), font=f)
        draw.line([(x0 + tw / 2, y0 + 28), (pt[0], pt[1])], fill=bg, width=2)
    if a_idx and show_a:
        ids = sorted(a_idx)
        c = coords[tri[ids]].reshape(-1, 3).mean(axis=0)
        pa2 = (W * 0.5 + float((c - target) @ right) * scale,
               H * 0.52 - float((c - target) @ up) * scale)
        _callout("%s (%d tris)" % (label_a, len(ids)) if len(ids) != 1 else label_a,
                 pa2, (200, 35, 32), -120, -80)
    if b_idx and show_b:
        ids = sorted(b_idx)
        c = coords[tri[ids]].reshape(-1, 3).mean(axis=0)
        pb2 = (W * 0.5 + float((c - target) @ right) * scale,
               H * 0.52 - float((c - target) @ up) * scale)
        _callout("%s (%d tris)" % (label_b, len(ids)) if len(ids) != 1 else label_b,
                 pb2, (0, 130, 150), 40, 45)

    f_big = _font(22, True)
    f_mid = _font(17)
    draw.rectangle([16, 14, W - 16, 96], fill=(255, 255, 255), outline=(205, 210, 216))
    draw.text((28, 22), title[:150], fill=(25, 28, 33), font=f_big)
    shown_txt = "A+B" if (show_a and show_b) else ("A only" if show_a else "B only")
    if view_label is None:
        view_label = "LOCAL" if radius is not None else "CONTEXT"
    legend = "red=A   cyan=B   amber ring=anchor   %s [%s]" % (view_label, shown_txt)
    if faint_idx:
        legend += "   pale amber=full part outline"
    draw.text((28, 56), legend, fill=(70, 75, 84), font=f_mid)
    y0 = H - 28 * (len(lines) + 1) - 12
    draw.rectangle([16, y0, W - 16, H - 12], fill=(255, 255, 255), outline=(205, 210, 216))
    for i, ln in enumerate(lines[:5]):
        draw.text((28, y0 + 8 + i * 26), ln[:170], fill=(35, 40, 48), font=f_mid)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path)
    return str(out_path)


def _zoom_frame(coords, tri, indices):
    """目标三角形质心与放大半径；只用于可选放大图，不改 A/B 共同尺度。"""
    if not indices:
        return None
    pts = coords[tri[list(indices)]].reshape(-1, 3)
    center = pts.mean(axis=0)
    span = float(np.linalg.norm(pts.max(axis=0) - pts.min(axis=0)))
    radius = min(0.15, max(0.004, span * 1.8))
    return center, radius


def render_candidate(ctx, asset, item, out_dir, source_sha, zoom=False):
    topo, pa, coords, tri, tri_parts = ctx
    identity = _verify_identity(item, coords, tri, source_sha)
    sel = _select_highlight(item, coords, tri, tri_parts)
    a_idx, b_idx = sel["a_idx"], sel["b_idx"]
    faint_idx = sel["faint_idx"]
    anchor = sel["anchor"]
    local_r = sel["local_r"]
    grade = sel["grade"]
    grade_detail = sel["grade_detail"]
    desc = ["grade: %s - %s" % (grade, grade_detail)] + sel["desc"]
    cid = item.get("id")
    rule = item.get("rule")
    base = safe_base(item["candidate_ref"], rule)
    shots_dir = Path(out_dir) / "shots"
    shots_dir.mkdir(parents=True, exist_ok=True)
    cand_tail = "#".join(str(cid).split("#")[-2:])
    title = "%s  |  %s  |  %s" % (
        rule, Path(asset).stem, cand_tail)
    lines = [
        "asset: %s  sha256: %s..." % (Path(asset).name, source_sha[:16]),
        "anchor: (%.4f, %.4f, %.4f)  local_radius: %.3f m" % (
            anchor[0], anchor[1], anchor[2], local_r),
    ] + desc
    if rule == "SELF_INTERSECT":
        la, lb, b_first = "A face_a", "B face_b", False
    elif rule == "WELD_STUCK":
        la, lb, b_first = "A part_a", "B part_b", False
    elif rule == "BURIED_SHEET":
        la, lb, b_first = "A source", "B target", True
    else:
        la, lb, b_first = "A part", "B part", False
    local_png = _render(
        coords, tri, tri_parts, a_idx, b_idx, anchor, local_r,
        title + "  [local]", lines, shots_dir / (base + "_local.png"),
        la, lb, b_first, faint_idx=faint_idx, view_label="LOCAL A+B")
    ctx_png = _render(
        coords, tri, tri_parts, a_idx, b_idx, anchor, None,
        title + "  [context]", lines, shots_dir / (base + "_context.png"),
        la, lb, b_first, faint_idx=faint_idx, view_label="CONTEXT A+B")
    local_a_png = None
    local_b_png = None
    zoom_a_png = None
    zoom_b_png = None
    if a_idx and b_idx:
        local_a_png = _render(
            coords, tri, tri_parts, a_idx, b_idx, anchor, local_r,
            title + "  [local A]", lines, shots_dir / (base + "_local_a.png"),
            la, lb, b_first, faint_idx=faint_idx, show_a=True, show_b=False,
            view_label="LOCAL A only")
        local_b_png = _render(
            coords, tri, tri_parts, a_idx, b_idx, anchor, local_r,
            title + "  [local B]", lines, shots_dir / (base + "_local_b.png"),
            la, lb, b_first, faint_idx=faint_idx, show_a=False, show_b=True,
            view_label="LOCAL B only")
    if zoom:
        fa = _zoom_frame(coords, tri, a_idx)
        if fa is not None:
            ca, ra = fa
            zoom_a_png = _render(
                coords, tri, tri_parts, a_idx, b_idx, ca, ra,
                title + "  [zoom A]", lines, shots_dir / (base + "_zoom_a.png"),
                la, lb, b_first, faint_idx=faint_idx, show_a=True, show_b=False,
                view_label="TARGET ZOOM A (auto scale %.4f m)" % ra)
        fb = _zoom_frame(coords, tri, b_idx)
        if fb is not None:
            cb, rb = fb
            zoom_b_png = _render(
                coords, tri, tri_parts, a_idx, b_idx, cb, rb,
                title + "  [zoom B]", lines, shots_dir / (base + "_zoom_b.png"),
                la, lb, b_first, faint_idx=faint_idx, show_a=False, show_b=True,
                view_label="TARGET ZOOM B (auto scale %.4f m)" % rb)
    views = ["local", "context"]
    if local_a_png:
        views += ["local_a", "local_b"]
    if zoom_a_png:
        views.append("zoom_a")
    if zoom_b_png:
        views.append("zoom_b")
    return {
        "id": cid,
        "candidate_ref": item.get("candidate_ref"),
        "rule": rule,
        "asset": asset,
        "base": base,
        "anchor": [round(float(x), 4) for x in anchor],
        "local_radius": round(float(local_r), 4),
        "face_a": item.get("face_a"),
        "face_b": item.get("face_b"),
        "part_a": item.get("part_a"),
        "part_b": item.get("part_b"),
        "part": item.get("part"),
        "source_part": item.get("source_part"),
        "target_shell": item.get("target_shell"),
        "parts": item.get("parts"),
        "position": item.get("position") or item.get("center"),
        "pen_mm": item.get("pen_mm"),
        "out_mm": item.get("out_mm"),
        "gap_mm": item.get("gap_mm"),
        "fraction": item.get("fraction"),
        **({"target_shell_audit": item.get("target_shell_audit")} if rule == "BURIED_SHEET" else {}),
        "source_mesh_sha256": source_sha,
        "identity_verified": bool(identity.get("verified")),
        "triangulation_rev": identity.get("triangulation_rev"),
        "evidence_grade": grade,
        "evidence_grade_detail": grade_detail,
        "highlighted_triangles": {
            "a": len(a_idx), "b": len(b_idx), "faint": len(faint_idx)},
        "available_views": views,
        "local_png": "shots/%s_local.png" % base,
        "local_a_png": ("shots/%s_local_a.png" % base) if local_a_png else None,
        "local_b_png": ("shots/%s_local_b.png" % base) if local_b_png else None,
        "zoom_a_png": ("shots/%s_zoom_a.png" % base) if zoom_a_png else None,
        "zoom_b_png": ("shots/%s_zoom_b.png" % base) if zoom_b_png else None,
        "context_png": "shots/%s_context.png" % base,
        "description": desc,
    }


def select_items(sheet, ids=None, rules=None, limit=0):
    wanted = set(x.strip() for x in ids.split(",") if x.strip()) if ids else None
    rule_set = set(x.strip() for x in rules.split(",") if x.strip()) if rules else None
    out = []
    for a in sheet.get("assets") or []:
        for it in a.get("items") or []:
            if wanted is not None and it.get("id") not in wanted:
                continue
            if rule_set is not None and it.get("rule") not in rule_set:
                continue
            out.append((a.get("asset"), it))
            if limit and len(out) >= int(limit):
                return out
    return out


def build_index(manifest, out_dir, sheet_path):
    lines = ["# 白模候选局部几何截图索引", "",
             "- 标注表：`%s`" % sheet_path,
             "- 候选截图 %d 条；每条含 local (A+B) / local_a / local_b / context（无双方分组时省略 A/B 单显）；"
             "加 `--zoom` 时另出目标三角形自动放大图 zoom_a / zoom_b（不改 A/B 共同尺度）。" % len(manifest["candidates"]),
             "- 证据等级：EXACT=精确面号；APPROX=位置近邻三角（非精确接触面）；PART_ONLY=仅分件/局部邻域；UNLOCATED=未映射。",
             "- 颜色：红 = A（face_a / part_a / source）；青 = B（face_b / part_b / target）；淡琥珀 = 分件完整轮廓；琥珀圈 = 锚点。",
             "- 高亮面叠画在最上层，用于确认「检测器指向哪个几何」，不代表真值判词。", "",
             "| 候选 | 规则 | 证据等级 | 读数 | A+B | A 单显 | B 单显 | A 放大 | B 放大 | 上下文 |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for c in manifest["candidates"]:
        if c["rule"] == "SELF_INTERSECT":
            reading = "面 %s×%s；pen %s；out %s" % (
                c.get("face_a"), c.get("face_b"), c.get("pen_mm"), c.get("out_mm"))
        elif c["rule"] == "WELD_STUCK":
            reading = "gap %s mm；#%s↔#%s" % (
                c.get("gap_mm"), c.get("part_a"), c.get("part_b"))
        elif c["rule"] == "BURIED_SHEET":
            from diagnostics.experiment.whitebox_label_sheet import buried_readout
            reading = "%s；源 #%s → 壳 #%s" % (
                buried_readout(c), c.get("source_part"), c.get("target_shell"))
        else:
            reading = "分件 #%s" % (c.get("part") if c.get("part") is not None else "-")
        a_cell = ("[A](%s)" % c["local_a_png"]) if c.get("local_a_png") else "-"
        b_cell = ("[B](%s)" % c["local_b_png"]) if c.get("local_b_png") else "-"
        za_cell = ("[A 放大](%s)" % c["zoom_a_png"]) if c.get("zoom_a_png") else "-"
        zb_cell = ("[B 放大](%s)" % c["zoom_b_png"]) if c.get("zoom_b_png") else "-"
        lines.append("| `%s` | %s | %s | %s | [A+B](%s) | %s | %s | %s | %s | [context](%s) |" % (
            c["id"], c["rule"], c.get("evidence_grade", "UNLOCATED"), reading,
            c["local_png"], a_cell, b_cell, za_cell, zb_cell, c["context_png"]))
    lines += ["", "## 逐候选", ""]
    for c in manifest["candidates"]:
        lines += ["### `%s`" % c["id"], "",
                  "- 资产：`%s`" % c["asset"],
                  "- 资产 SHA256：`%s`（identity_verified=%s）" % (
                      c.get("source_mesh_sha256"), c.get("identity_verified")),
                  "- 证据等级：**%s** — %s" % (
                      c.get("evidence_grade"), c.get("evidence_grade_detail")),
                  "- 锚点：%s；局部半径 %.3f m；高亮三角 a=%d / b=%d / 分件轮廓=%d" % (
                      c["anchor"], c["local_radius"],
                      c["highlighted_triangles"]["a"], c["highlighted_triangles"]["b"],
                      c["highlighted_triangles"].get("faint", 0)),
                  "- 读数：%s" % "；".join(c.get("description") or []), "",
                  "![A+B](%s)" % c["local_png"], "",
                  "![context](%s)" % c["context_png"], ""]
        if c.get("local_a_png"):
            lines += ["![A only](%s)" % c["local_a_png"], "",
                      "![B only](%s)" % c["local_b_png"], ""]
        if c.get("zoom_a_png"):
            lines += ["![A zoom](%s)" % c["zoom_a_png"], ""]
        if c.get("zoom_b_png"):
            lines += ["![B zoom](%s)" % c["zoom_b_png"], ""]
    p = Path(out_dir) / "index.md"
    p.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return str(p)


def build_label_template(manifest):
    out = {}
    for c in manifest["candidates"]:
        evidence = [c["local_png"], c["context_png"]]
        if c.get("local_a_png"):
            evidence += [c["local_a_png"], c["local_b_png"]]
        if c.get("zoom_a_png"):
            evidence.append(c["zoom_a_png"])
        if c.get("zoom_b_png"):
            evidence.append(c["zoom_b_png"])
        out[c["id"]] = {
            "label": None,
            "candidate_ref": c.get("candidate_ref"),
            "candidate_id": c["id"],
            "source_mesh_sha256": c.get("source_mesh_sha256"),
            "evidence_grade": c.get("evidence_grade"),
            "annotator": "",
            "reviewer": "",
            "review_status": "pending",
            "annotator_label": "",
            "reviewer_label": "",
            "reviewed_at": "",
            "evidence": evidence,
            "basis": "",
        }
    return out


def _verified_mesh(asset, expected):
    from core.evidence_version import is_valid_sha256
    from core.mesh_io import mesh_source_snapshot
    from diagnostics.experiment.whitebox_label_sheet import mesh_face_order

    if not isinstance(expected, dict) or not is_valid_sha256(expected.get("source_sha256")):
        raise ValueError("missing_source_proof: 请重新生成白模标注表")
    with mesh_source_snapshot(asset) as snapshot:
        digest = sha256_file(snapshot)
        if digest != expected["source_sha256"]:
            raise ValueError("source_mismatch: 当前模型与候选标注表不是同一版本")
        ctx = _load_mesh(snapshot)
        if mesh_face_order(digest, ctx[3]) != expected:
            raise ValueError("face_order_mismatch: 三角化面序与候选标注表不一致")
        return ctx


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="白模候选局部几何截图与标注模板（只读）")
    ap.add_argument("--sheet", required=True, help="whitebox_label_sheet.py 输出的 JSON")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--ids", default=None, help="逗号分隔候选 ID；默认按筛选与 --limit")
    ap.add_argument("--rules", default=None, help="逗号分隔规则名，例如 SELF_INTERSECT,WELD_STUCK")
    ap.add_argument("--limit", type=int, default=0, help="最多渲染条数（0=全部）")
    ap.add_argument("--zoom", action="store_true",
                    help="额外生成目标三角形自动放大图（不改现有 A/B 共同坐标尺度）")
    ap.add_argument("--write-template", default=None,
                    help="标注模板输出路径（默认 <out-dir>/labels_template.json）")
    a = ap.parse_args(argv)
    sheet_path = Path(a.sheet)
    sheet = json.loads(sheet_path.read_text(encoding="utf-8"))
    pairs = select_items(sheet, ids=a.ids, rules=a.rules, limit=a.limit)
    if not pairs:
        print("没有匹配的候选")
    from collections import Counter
    from diagnostics.experiment.whitebox_label_sheet import candidate_ref
    assets = {id(item): a for a in sheet.get("assets", []) for item in a.get("items", [])}
    id_counts = Counter(item.get("id") for a in sheet.get("assets", []) for item in a.get("items", []))
    out_dir = Path(a.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    contexts, invalid_sources = {}, {}
    manifest = {"sheet": str(sheet_path), "candidates": [], "errors": [],
                "identity_rejected": 0}
    for idx, (asset, item) in enumerate(pairs):
        try:
            doc = assets[id(item)]
            proof = doc.get("face_order")
            if not item.get("id") or id_counts[item["id"]] != 1:
                raise ValueError("duplicate_or_missing_candidate_id")
            cache_key = id(doc)
            if cache_key not in contexts and cache_key not in invalid_sources:
                try:
                    contexts[cache_key] = _verified_mesh(asset, proof)
                except (OSError, ValueError) as exc:
                    invalid_sources[cache_key] = str(exc)
            if cache_key in invalid_sources:
                raise ValueError(invalid_sources[cache_key])
            ctx = contexts[cache_key]
            if candidate_ref(proof, item) != item.get("candidate_ref"):
                raise ValueError("candidate_ref_mismatch: 候选定位或读数已变")
            if item.get("rule") == "SELF_INTERSECT" and any(
                    type(item.get(k)) is not int or not 0 <= item[k] < len(ctx[3])
                    for k in ("face_a", "face_b")):
                raise ValueError("candidate_face_out_of_bounds")
            rec = render_candidate(ctx, asset, item, out_dir,
                                   proof["source_sha256"], zoom=a.zoom)
            rec["face_order"] = proof
            manifest["candidates"].append(rec)
            print("[%d/%d] %s → %s [%s]" % (
                idx + 1, len(pairs), rec["id"], rec["base"], rec["evidence_grade"]))
        except IdentityError as exc:
            manifest["identity_rejected"] += 1
            manifest["errors"].append({
                "id": item.get("id"), "error_code": str(exc),
                "error": "IDENTITY_REJECTED: %s" % exc})
            print("[%d/%d] IDENTITY_REJECTED %s: %s" % (
                idx + 1, len(pairs), item.get("id"), exc))
        except Exception as exc:  # noqa: BLE001 单候选渲染失败不拖垮整批
            manifest["errors"].append({"id": item.get("id"), "error": repr(exc)})
            print("[%d/%d] ERROR %s: %r" % (idx + 1, len(pairs), item.get("id"), exc))
    manifest["rendered"] = len(manifest["candidates"])
    manifest["failed"] = len(manifest["errors"])
    from proc_io import write_json
    write_json(out_dir / "manifest.json", manifest, indent=1)
    template = build_label_template(manifest)
    tpl_path = Path(a.write_template) if a.write_template else out_dir / "labels_template.json"
    write_json(tpl_path, template, indent=1)
    idx_md = build_index(manifest, out_dir, sheet_path)
    print("rendered=%d failed=%d identity_rejected=%d" % (
        manifest["rendered"], manifest["failed"], manifest["identity_rejected"]))
    print("manifest → %s" % (out_dir / "manifest.json"))
    print("template → %s" % tpl_path)
    print("index → %s" % idx_md)
    return 2 if not pairs else int(manifest["failed"] != 0)


if __name__ == "__main__":
    raise SystemExit(main())