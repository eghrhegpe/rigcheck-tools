"""骨-网格兼容性体检（预警器，不是裁判）。

用途：新资产进 S6 前跑一遍，回答「这份骨架和这份网格是不是同一套比例」。
明确不做硬性 PASS/FAIL —— 宽袍、长摆、多壳会让几何指标产生假信号，最终由人判断。

三个指标（每根 DEF 骨）：
1. nw        该骨权重 ≥0.2 的顶点数；nw==0 → EMPTY（硬缺陷，必报）
2. near_mm   骨段到「它自己权重顶点」的最近距离；> far_mm → FAR（硬预警）
3. in_hull   骨中点（1/4、1/2、3/4 三点）落在自有权重顶点凸包内的个数（0–3）；<3 → HULL（软预警）

confidence：low 表示「自有权重顶点来自多个件、且点云体积远大于骨长」——
大概率是宽袍/长摆造成的几何假信号，别当成绑错。

边界（实测，2026-12-09）：
- EMPTY 是唯一零假阳的硬信号（与权重定义同源）。
- FAR 只对「薄壳/短骨/贴骨区域」有效：把 DEF-shin.L 横移 40mm 不报、80mm 只报 HULL（near 27.8mm）——
  腿是厚肉，权重云包着骨，横移检不出。别拿它判「骨在肉里错位」。
- DRAPE / HULL 单条命中都是线索不是结论；宽袍（袖/裙）稳定产生 3.7–5.9 倍骨长的 DRAPE 噪声。
- 只吃 rest pose：依赖约束（如 STRETCH_TO）在姿态下才暴露的问题，这里测不到。

用法（blender 内）：
    blender -b <blend> --python _rigcheck/diagnostics/probes/fit_probe.py -- --out report.json [--far-mm 60]
"""
# path bootstrap: repo root + script dir (moved into diagnostics/probes)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import bpy
import bmesh
import json
import os
import sys
from mathutils import Vector
from mathutils.bvhtree import BVHTree

WMIN = 0.2          # 认定「这根骨真的在管这个顶点」的权重门
PROBE_FAR_MM = 60.0   # 骨到自己顶点的最近距离超过这个值就预警（--far-mm 可覆盖）
# 长骨放宽系数：允许的距离 = max(PROBE_FAR_MM, 0.35×骨长)。裙摆/披风这类长发骨，
# 顶点本来就在骨尾以外几十厘米，用 60mm 一刀切会把正常件判成没盖住。
# 这是 docs/1031 §八「骨-网格兼容」那个 0.35，与 SUSPECT_BONE_SHARE（跨半身骨）、
# LEG_FACE_W（腿面权重）是三个不同判据，只是数字相同。
BONE_LEN_FAR_RATIO = 0.35
CONF_VOL_RATIO = 8.0  # 点云包围盒最长边 / 骨长，超过即降置信度


def _opt(name, default=None):
    argv = _argv()
    return argv[argv.index(name) + 1] if name in argv else default


def _nopt(name, default):
    v = _opt(name)
    return float(v) if v is not None else default


def find_arm():
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    return max(arms, key=lambda a: sum(1 for b in a.data.bones if b.use_deform))


def skinned_meshes():
    return [o for o in bpy.data.objects
            if o.type == "MESH" and o.vertex_groups
            and any(m.type == "ARMATURE" for m in o.modifiers)]


__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import os as _os, sys as _sys
import os as _os, sys as _sys  # noqa: E402  （Blender -P 下脚本目录不在 sys.path）
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from core.cli import payload as _argv  # noqa: E402
from core.weight import group_name_map  # noqa: E402
from rigcheck_util import write_json  # noqa: E402  （读数落盘唯一写法：tmp+fsync+replace）
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from core.geom import seg_dist  # noqa: E402  （唯一实现在 core/geom.py；原本地副本已删）


def hull_inside(pts, mids):
    """返回 (在凸包内的中点数, 凸包最长边/骨长 之外的体积指标由调用方算)。"""
    bm = bmesh.new()
    try:
        vs = [bm.verts.new(p) for p in pts]
        bm.verts.ensure_lookup_table()
        bmesh.ops.convex_hull(bm, input=vs)
        bm.faces.ensure_lookup_table()
        if not bm.faces:
            return None
        bvh = BVHTree.FromBMesh(bm)
        ins = 0
        for m in mids:
            # 射线奇偶判内外（法向判据在凸包法向翻转时会整根骨误报）
            hit, orig = 0, m.copy()
            d = Vector((1.0, 0.0, 0.0))
            for _ in range(32):
                loc, _n, _i, _d2 = bvh.ray_cast(orig + d * 1e-5, d)
                if loc is None:
                    break
                hit += 1
                orig = loc
            if hit % 2 == 1:
                ins += 1
        return ins
    except Exception:
        return None
    finally:
        bm.free()


def main():
    out = _opt("--out", "reports/fit_probe.json")
    far_mm = _nopt("--far-mm", PROBE_FAR_MM)
    arm = find_arm()
    meshes = skinned_meshes()

    cloud = {}        # 骨名 -> [(世界坐标, 件名)]
    for ob in meshes:
        idx = group_name_map(ob)
        mw = ob.matrix_world
        for v in ob.data.vertices:
            for g in v.groups:
                n = idx.get(g.group, "")
                if n.startswith("DEF-") and g.weight >= WMIN:
                    cloud.setdefault(n, []).append((mw @ v.co, ob.name))

    rows = []
    for b in arm.data.bones:
        if not b.name.startswith("DEF-"):
            continue
        h = arm.matrix_world @ b.head_local
        t = arm.matrix_world @ b.tail_local
        bone_len = (t - h).length
        mids = [h.lerp(t, k / 4.0) for k in (1, 2, 3)]
        pts = cloud.get(b.name, [])
        rec = {"bone": b.name, "nw": len(pts), "near_mm": None,
               "in_hull": None, "hull_n": 3, "cover_ratio": None,
               "pieces": sorted({p for _c, p in pts}), "confidence": "high",
               "flag": "OK", "notes": []}
        if not pts:
            rec["flag"] = "EMPTY"
            rec["notes"].append("该骨没有任何权重≥%.1f 的顶点：bone heat/手刷都没管到它" % WMIN)
            rows.append(rec)
            continue

        coords = [c for c, _p in pts]
        near = min(seg_dist(c, h, t) for c in coords) * 1000.0
        rec["near_mm"] = round(near, 1)
        hull = hull_inside(coords, mids)
        rec["in_hull"] = hull
        # 覆盖比：权重顶点沿骨轴的跨度 / 骨长
        axis = (t - h)
        if bone_len > 1e-6:
            u = axis.normalized()
            pr = [(c - h).dot(u) for c in coords]
            rec["cover_ratio"] = round((max(pr) - min(pr)) / bone_len, 2)

        # 置信度：件数多 + 点云最长边远大于骨长 ⇒ 疑似宽袍
        bbox = [max(c[i] for c in coords) - min(c[i] for c in coords) for i in range(3)]
        span = max(bbox)
        if len(rec["pieces"]) >= 2 and bone_len > 1e-6 and span / bone_len > CONF_VOL_RATIO:
            rec["confidence"] = "low"
            rec["notes"].append("自有权重顶点跨 %d 件、点云跨度 %.0fmm 远大于骨长 %.0fmm，疑似宽袍体积干扰"
                                % (len(rec["pieces"]), span * 1000, bone_len * 1000))

        thresh = max(far_mm, BONE_LEN_FAR_RATIO * bone_len * 1000.0)   # 长骨允许更远的合理距离（裙摆/披风）
        if near > thresh:
            nn = min(coords, key=lambda c: seg_dist(c, h, t))
            rec["nearest_vert"] = [round(x, 3) for x in nn]
            rec["bone_mid"] = [round(x, 3) for x in h.lerp(t, 0.5)]
            cr = rec["cover_ratio"] or 0.0
            if cr > 2.0:
                # 权重顶点沿骨轴铺开 2 倍骨长以上：多半是长摆/垂坠挂在骨上，不是骨位错
                rec["flag"] = "DRAPE"
                rec["confidence"] = "low"
                rec["notes"].append("权重顶点沿骨轴铺开 %.1f 倍骨长、最近点 %.0fmm：疑似长摆垂坠，不可当骨位错"
                                    % (cr, near))
            else:
                rec["flag"] = "FAR"
                rec["notes"].append("骨段离自己的权重顶点 %.1fmm（阈值 %.0f）：骨位与网格不匹配"
                                    % (near, thresh))
        elif hull is not None and hull < 3 and near >= 20.0 and rec["confidence"] == "high":
            rec["flag"] = "HULL"
            rec["notes"].append("骨中点有 %d/3 落在权重顶点凸包外" % (3 - hull))
        rows.append(rec)

    hard = [r for r in rows if r["flag"] in ("EMPTY", "FAR")]
    drape = [r for r in rows if r["flag"] == "DRAPE"]
    soft = [r for r in rows if r["flag"] == "HULL"]
    report = {"arm": arm.name, "def_bones": len(rows), "meshes": len(meshes),
              "wmin": WMIN, "far_mm": far_mm,
              "hard": [r["bone"] for r in hard], "soft": [r["bone"] for r in soft],
              "drape": [r["bone"] for r in drape],
              "verdict": "REVIEW" if hard else ("WARN" if soft else "OK"),
              "rows": rows}
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    write_json(out, report, indent=1)

    print("骨-网格体检：DEF %d 骨 / 蒙皮件 %d" % (len(rows), len(meshes)))
    print("  硬缺陷 EMPTY/FAR：%s" % (report["hard"] or "无"))
    print("  软预警 HULL：%s" % (report["soft"] or "无"))
    print("  长摆垂坠 DRAPE（低置信，不alert）：%s" % (report["drape"] or "无"))
    for r in rows:
        if r["flag"] != "OK":
            print("   - %-22s %-5s near=%smm in_hull=%s conf=%s  %s"
                  % (r["bone"], r["flag"], r["near_mm"], r["in_hull"], r["confidence"],
                     "；".join(r["notes"])))
    print("→ %s（verdict=%s，预警器不阻塞交付）" % (out, report["verdict"]))


if __name__ == "__main__":
    main()
