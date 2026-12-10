# -*- coding: utf-8 -*-
"""pmx_fit.py — 拿 PMX 骨架当**参照模板**，量它落到别的网格上还差多少

    blender -b --factory-startup --python _rigcheck/pmx_fit.py -- <ref.pmx> <target.obj|blend>
        [--roles auto] [--json out.json] [--yaw auto|0|90|180|270] [--no-scale]

回答的问题（2026-12-11，医学生物阶段）：
  「PMX 能不能当参考骨架、直接套到别的角色的生成网格上？」
  不能靠印象答。这里把 PMX 骨位按**身高归一 + 底面贴齐 + 朝向择优**投到目标网格，
  再逐骨量到网格表面的最近距离与内外，给出「哪些骨能当模板、哪些必须逐件重定」。

口径：
  · PMX 是左手 Y-up、单位非米；转到 Blender 右手 Z-up：x→x, y→-z, z→y。
  · 尺度只用**身高比**（PMX 网格 z 跨度 → 目标网格稳健 z 跨度），不猜 cm。
  · 朝向：0/90/180/270 四档各跑一遍，取关键骨到表面距离之和最小那档，并**报出来**。
  · 对齐：横向按包围盒中心对齐，纵向底面贴齐。不做非刚性变形 —— 一旦要变形才能贴，
    这套模板就不能直接复用。
  · 内外：射线 +X 命中次数奇偶判内外（网格不闭合时该项不可信，会标 OPEN_SHELL）。

判定（只描述，不设门禁）：
  dist_pctH ≤ 2%  → FIT   骨贴着网格表面，位置可用
  2–5%            → NEAR  近似可用，摆姿时会带偏
  > 5%            → OFF   模板不能用，必须按该件重定
  inside 只作参考列：开壳/薄片/自交网格上射线奇偶会假阴（蕾娜那件闭合网格也给出一片 False）
"""
import json
import math
import os
import sys

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pmx_peek  # noqa: E402
from pathlib import Path  # noqa: E402

# 参照骨（角色无关的那批）：MMD 标准名，腿优先 D 变体（承重）再退回普通名
ROLES = {
    "hips": ("下半身",),
    "spine": ("上半身",),
    "chest": ("上半身2", "上半身"),
    "neck": ("首",),
    "head": ("頭",),
    "shoulder.L": ("左肩",), "shoulder.R": ("右肩",),
    "upper_arm.L": ("左腕",), "upper_arm.R": ("右腕",),
    "forearm.L": ("左ひじ",), "forearm.R": ("右ひじ",),
    "hand.L": ("左手首",), "hand.R": ("右手首",),
    "thigh.L": ("左足D", "左足"), "thigh.R": ("右足D", "右足"),
    "shin.L": ("左ひざD", "左ひざ"), "shin.R": ("右ひざD", "右ひざ"),
    "foot.L": ("左足首D", "左足首"), "foot.R": ("右足首D", "右足首"),
}


def load_pmx(path):
    d = pmx_peek.parse(Path(os.path.abspath(path)), detail=True)   # parse 要 Path，str 会炸在 read_bytes
    if not d.get("bones_detail"):
        raise SystemExit("PMXFIT-NO-BONES %s" % path)
    return d


def pmx_to_blender(p):
    """PMX 左手 Y-up → Blender 右手 Z-up。"""
    return Vector((p[0], -p[2], p[1]))


def pick_joints(bd):
    by_name = {}
    for b in bd:
        by_name.setdefault(b["name"], b)
    out = {}
    for role, cands in ROLES.items():
        for nm in cands:
            if nm in by_name:
                out[role] = (nm, pmx_to_blender(by_name[nm]["pos"]))
                break
    return out


def load_target(path):
    if path.lower().endswith(".blend"):
        bpy.ops.wm.open_mainfile(filepath=path)
        obs = [o for o in bpy.data.objects if o.type == 'MESH']
    else:
        bpy.ops.wm.obj_import(filepath=path)
        obs = [o for o in bpy.data.objects if o.type == 'MESH']
    if not obs:
        raise SystemExit("PMXFIT-NO-MESH %s" % path)
    for o in bpy.data.objects:
        o.select_set(o.type == 'MESH')
    bpy.context.view_layer.objects.active = obs[0]
    if len(obs) > 1:
        bpy.ops.object.join()
    ob = bpy.context.view_layer.objects.active
    verts = [ob.matrix_world @ v.co for v in ob.data.vertices]
    faces = [tuple(p.vertices) for p in ob.data.polygons]
    bvh = BVHTree.FromPolygons(verts, faces, all_triangles=False)
    # 闭合性：只用一次的面边 = 边界边。不闭合时射线奇偶判内外是**不可信**的，
    # 这一项必须报出来，否则 1mm 的"inside=False"会被读成"骨在网格外"。
    use = {}
    for f in faces:
        k = len(f)
        for i in range(k):
            e = tuple(sorted((f[i], f[(i + 1) % k])))
            use[e] = use.get(e, 0) + 1
    open_edges = sum(1 for c in use.values() if c == 1)
    return ob, verts, bvh, open_edges


def robust_range(vals, lo=0.002, hi=0.998):
    vs = sorted(vals)
    return vs[int(lo * (len(vs) - 1))], vs[int(hi * (len(vs) - 1))]


def fit(ref_verts, joints, tverts, bvh, yaw, closed=True):
    rx = [v[0] for v in ref_verts]
    ry = [v[1] for v in ref_verts]
    rz = [v[2] for v in ref_verts]
    tz0, tz1 = robust_range([v.z for v in tverts])
    tx0, tx1 = robust_range([v.x for v in tverts])
    ty0, ty1 = robust_range([v.y for v in tverts])
    Hp = max(rz) - min(rz)
    Ht = tz1 - tz0

    def core_xy(vs, z_lo, z_hi, band=(0.35, 0.65)):
        lo = z_lo + band[0] * (z_hi - z_lo)
        hi = z_lo + band[1] * (z_hi - z_lo)
        sel = [v for v in vs if lo <= v.z <= hi]
        if len(sel) < 50:
            sel = vs
        xs = sorted(v.x for v in sel)
        ys = sorted(v.y for v in sel)
        return xs[len(xs) // 2], ys[len(ys) // 2]

    rx_med, ry_med = core_xy([Vector(v) for v in ref_verts], min(rz), max(rz))
    R = Vector((rx_med, ry_med, min(rz)))
    s = Ht / Hp if Hp > 1e-9 else 1.0
    tx_med, ty_med = core_xy(tverts, tz0, tz1)
    T = Vector((tx_med, ty_med, tz0))
    th = math.radians(yaw)
    ca, sa = math.cos(th), math.sin(th)

    def xf(p):
        q = p - R
        q = Vector((q.x * ca - q.y * sa, q.x * sa + q.y * ca, q.z))
        return Vector((q.x * s, q.y * s, q.z * s)) + T

    mapped, rows = {}, []
    for role, (nm, p) in joints.items():
        w = xf(p)
        loc, nrm, idx, dist = bvh.find_nearest(w)
        # 内外：射线命中奇偶
        hits, org = 0, w.copy()
        for _ in range(32):
            r = bvh.ray_cast(org + Vector((1e-5, 0, 0)), Vector((1, 0, 0)))
            if r[0] is None:
                break
            hits += 1
            org = r[0]
        inside = (hits % 2 == 1) if closed else None
        d = dist if dist is not None else 9.9
        rows.append(dict(role=role, pmx_bone=nm, world_mm=[round(c * 1000, 1) for c in w],
                         dist_mm=round(d * 1000, 2), dist_pctH=round(100.0 * d / Ht, 2),
                         inside=inside))
        mapped[role] = w
    return s, Ht, rows, mapped


def verdict(rows):
    for r in rows:
        # 定档只看距离：inside 在开壳/薄片/自交网格上不可信（射线奇偶会假阴），只作参考列
        r["verdict"] = ("FIT" if r["dist_pctH"] <= 2.0
                        else ("NEAR" if r["dist_pctH"] <= 5.0 else "OFF"))
    bad = [r["role"] for r in rows if r["verdict"] == "OFF"]
    return bad


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if len(argv) < 2 or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    ref, target = argv[0], argv[1]
    js = None
    yaws = [0, 90, 180, 270]
    i = 2
    while i < len(argv):
        if argv[i] == "--json":
            js = argv[i + 1]; i += 2; continue
        if argv[i] == "--yaw":
            v = argv[i + 1]
            yaws = [0, 90, 180, 270] if v == "auto" else [int(v)]
            i += 2; continue
        i += 1

    pmx = load_pmx(ref)
    joints = pick_joints(pmx["bones_detail"])
    bpy.ops.wm.read_factory_settings(use_empty=True)
    ob, tverts, bvh, open_edges = load_target(target)
    closed = open_edges == 0
    if not closed:
        print("PMXFIT target OPEN_SHELL 边界边=%d → inside 列不可信（只按距离判）" % open_edges)

    best = None
    ref_verts = [pmx_to_blender(v) for v in pmx["verts_xyz"]]
    for yaw in yaws:
        # 顶点也要换轴：PMX 的 Y 才是"上"，直接用原数组会让身高取成深度跨度
        s, Ht, rows, mapped = fit(ref_verts, joints, tverts, bvh, yaw, closed)
        score = sum(r["dist_pctH"] for r in rows)
        if best is None or score < best[0]:
            best = (score, yaw, s, Ht, rows)
    score, yaw, s, Ht, rows = best
    bad = verdict(rows)
    ok = sum(1 for r in rows if r["verdict"] == "FIT")
    print("PMXFIT ref=%s target=%s scale=%.4f yaw=%d H=%.1fmm" % (
        os.path.basename(ref)[:26], os.path.basename(target)[:26], s, yaw, Ht * 1000))
    for r in rows:
        print("PMXFIT %-12s %-14s d=%6.1fmm %5.2f%%H inside=%-5s %s" % (
            r["role"], r["pmx_bone"], r["dist_mm"], r["dist_pctH"], r["inside"], r["verdict"]))
    print("PMXFIT verdict FIT=%d/%d mean=%.2f%%H worst=%.2f%%H bad=%s" % (
        ok, len(rows), score / len(rows), max(r["dist_pctH"] for r in rows), ",".join(bad) or "-"))
    if js:
        open(js, "w").write(json.dumps(dict(ref=ref, target=target, yaw=yaw, scale=s,
                                            H_mm=round(Ht * 1000, 2), rows=rows,
                                            fit=ok, total=len(rows), bad=bad,
                                            open_edges=open_edges),
                                       ensure_ascii=False, indent=1))
        print("PMXFIT json -> " + js)
    return 0


if __name__ == "__main__":
    sys.exit(main())
