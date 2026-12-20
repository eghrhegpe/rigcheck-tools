#!/usr/bin/env python3
"""split_contract.py — 拆件出口契约：L0 五项 + 两条诊断，一次全出

    blender -b 01_parts.blend --python-exit-code 1 -P _rigcheck/split_contract.py -- [--report-only] [--json r.json] [--src 00_src.blend]

五项直接复用 asset_contract.py 的实现（单一事实源），本脚本只多做两件事：

  D1 零面积面来源判定：对每个含零面积面的件，复制网格跑 `bmesh.ops.dissolve_degenerate`，
     给出 dissolve 前 / 后计数。前有后无 = 可清理的退化；前后都有 = 几何真坏。
     若给了 --src（导入原始 blend），再报该件在源里的零面积面数，区分「导入自带」vs「切件产生」。
  D2 微小孤岛隔离度：对每件的最小岛，算其质心到**其余几何**的最近距离（mm）。
     <1.5 mm 且无拓扑连接 ≈ 贴在同处的合法小件（睫毛/毛边）；>2 mm 悬空 ≈ 碎屑。

退出码：critical 计数 > 0 且未 --report-only → 1；否则 0。
"""
import argparse
import json
import os
import sys
import time

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bmesh
import bpy
from mathutils.bvhtree import BVHTree

from rigcheck_util import read_json  # noqa: E402
import rigcheck_util as _ru  # noqa: E402  （原子写：崩溃/断电不留半截 JSON）
from tools.asset import asset_contract as ac  # noqa: E402  五项的唯一实现
from tools.gate import verdict_map as qa       # noqa: E402  六档 QA 结论（docs/1157，additive）
from tools.gate import gate_rc                # noqa: E402  退出码语义唯一事实源
from tools.geometry import topology               # noqa: E402  壳连通唯一实现
from proc_io import write_json  # noqa: E402


def parse():
    ap = argparse.ArgumentParser()
    ap.add_argument("--report-only", action="store_true")
    ap.add_argument("--block", default="zero_area",
                    help="哪几项进 critical（逗号：transforms,zero_area,material；本轮只开 zero_area）")
    ap.add_argument("--json", default="")
    ap.add_argument("--ignore", default="WGT-")
    ap.add_argument("--top", type=int, default=8)
    ap.add_argument("--src", default="", help="导入原始 blend，用于判零面积面来源")
    ap.add_argument("--baseline", default="", help="孤岛基线 json；给了就只报「超出基线的新增」")
    ap.add_argument("--tiny-area", type=float, default=1.0, help="mm²")
    ap.add_argument("--tiny-diag", type=float, default=2.0, help="mm")
    ap.add_argument("--zero-area", type=float, default=1e-10)
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    return ap.parse_args(argv)


def diag_degenerate(objs, src_path):
    """D1：每件零面积面的 dissolve 前后计数。"""
    rows = []
    for o in objs:
        n0 = sum(1 for p in o.data.polygons if p.area < 1e-10)
        if not n0:
            continue
        bm = bmesh.new()
        bm.from_mesh(o.data)
        bmesh.ops.dissolve_degenerate(bm, dist=1e-6, edges=bm.edges[:])
        n1 = sum(1 for f in bm.faces if f.calc_area() < 1e-10)
        tot1 = len(bm.faces)
        bm.free()
        rows.append({"obj": o.name, "before": n0, "after": n1, "faces_after": tot1})

    src_rows = []
    if src_path and os.path.isfile(src_path):
        names = {r["obj"] for r in rows}
        bpy.ops.wm.open_mainfile(filepath=src_path)
        for ob in bpy.data.objects:
            if ob.type != "MESH" or len(ob.data.vertices) == 0:
                continue
            n = sum(1 for p in ob.data.polygons if p.area < 1e-10)
            src_rows.append({"obj": ob.name, "src_zero_area": n,
                             "same_name": ob.name in names})
    return rows, src_rows


def poly_islands(me):
    """面-边连通分量；实现在 topology.face_groups()（唯一口径，见 SHELL_DEF）。"""
    return {i: g for i, g in enumerate(topology.face_groups(me))}


def diag_tiny_islands(objs, tiny_area=1.0):
    """D2：最小岛相对其余几何的最近距离（mm）。返回 (tiny_rows, all_stats)。"""
    rows, stats = [], []
    for o in objs:
        me = o.data
        groups = poly_islands(me)
        if len(groups) <= 1:
            continue
        order = sorted(groups.values(), key=lambda ps: -sum(me.polygons[i].area for i in ps))
        small = order[-1]
        area_mm2 = sum(me.polygons[i].area for i in small) * 1e6
        stats.append({"obj": o.name, "islands": len(groups), "min_area_mm2": round(area_mm2, 4)})
        if area_mm2 >= tiny_area:
            continue
        keep = [i for ps in order[:-1] for i in ps]
        vs = [tuple(v.co) for v in me.vertices]
        tree = BVHTree.FromPolygons(vs, [list(me.polygons[i].vertices) for i in keep], all_triangles=False)
        dmin = 1e9
        for i in small:
            c = me.polygons[i].center
            hit = tree.find_nearest(c)
            if hit and hit[3] is not None:
                dmin = min(dmin, hit[3])
        rows.append({"obj": o.name, "islands": len(groups),
                     "tiny_area_mm2": round(area_mm2, 4),
                     "dist_to_rest_mm": round(dmin * 1000, 2) if dmin < 1e9 else None})
    return rows, stats


def island_baseline_diff(stats, path):
    """基线增量：只在「岛数变多」或「最小岛面积变小 20%+」时报；无基线则建立。"""
    if not path:
        return None, [], []
    base, meta = {}, {}
    fp = os.path.abspath(path)
    if os.path.isfile(fp):
        try:
            raw = read_json(fp)
            meta = raw.pop("_meta", {}) or {}
            base = {k: v for k, v in raw.items() if not k.startswith("_")}
        except Exception:
            base, meta = {}, {}
    new, lost = [], []
    for r in stats:
        b = base.get(r["obj"])
        if not b:
            continue
        if r["islands"] > b["islands"]:
            new.append(dict(r, base_islands=b["islands"], kind="岛数变多"))
        elif r["islands"] < b["islands"]:
            lost.append(dict(r, base_islands=b["islands"], kind="岛数变少"))
        elif b["min_area_mm2"] > 0 and r["min_area_mm2"] < b["min_area_mm2"] * 0.8:
            new.append(dict(r, base_min=b["min_area_mm2"], kind="最小岛变小"))
    if not base:
        base = {r["obj"]: {"islands": r["islands"], "min_area_mm2": r["min_area_mm2"]} for r in stats}
    else:
        for r in stats:
            # 岛数变少的件回写当前值：4→3→4 的序列会显示 lost 1 → new 1，而不是"一直新增"
            if r["obj"] in base and r["islands"] < base[r["obj"]]["islands"]:
                base[r["obj"]]["islands"] = r["islands"]
            base.setdefault(r["obj"], {"islands": r["islands"], "min_area_mm2": r["min_area_mm2"]})
    meta.update({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "count": len(base)})
    os.makedirs(os.path.dirname(fp), exist_ok=True)
    _ru.write_json(fp, dict(base, _meta=meta), indent=1)
    return base, new, lost


def main():
    a = parse()
    if not bpy.data.filepath and not bpy.data.objects:
        raise SystemExit(2)
    objs = ac.mesh_objs(a.ignore)
    if not objs:
        print("CONTRACT SKIP：没有可检的 mesh 件")
        raise SystemExit(2)

    a_pivot_mode, a_tiny_mode = "warn", "warn"
    ns = argparse.Namespace(ignore=a.ignore, scale_tol=1e-6, rot_tol=1e-6,
                            zero_area=a.zero_area, tiny_area=a.tiny_area, tiny_diag=a.tiny_diag,
                            top=a.top)
    t = ac.check_transforms(objs, ns)
    u = ac.check_unit_scale()
    pcs = ac.pivot_candidates(objs)
    p = ac.check_pivot(pcs)
    z = ac.check_zero_area(objs, a.zero_area)
    m = ac.check_material(objs)
    block = [x for x in a.block.split(",") if x]
    crit = [n for n, rows in (("transforms", (t or u)), ("zero_area", z), ("material", m))
            if rows and n in block]
    warn = [n for n, rows in (("transforms", (t or u)), ("zero_area", z), ("material", m))
            if rows and n not in block]

    # 顺序要紧：--src 会 open_mainfile，之后所有 RNA 引用失效；先把不依赖 src 的算完
    rows_tiny, isl_stats = diag_tiny_islands(objs, a.tiny_area)
    base, new_isl, lost_isl = island_baseline_diff(isl_stats, a.baseline)
    rows_deg, rows_src = diag_degenerate(objs, a.src)

    wtxt = ",".join([x for x in (warn + (["pivot"] if p else []) + (["islands"] if rows_tiny else []))])
    print("CONTRACT 件数=%d（枢轴候选 %d）block=%s → %s%s" % (
        len(objs), len(pcs), ",".join(block),
        ("FAIL " + ",".join(crit)) if crit else ("WARN " + wtxt if wtxt else "OK"),
        "（只报告）" if a.report_only else ""))
    for r in u[:a.top]:
        print("  FAIL UNIT_SCALE scene.scale_length=%g（不是 1.0：距离/碰撞/溶解阈值全在错空间）"
              % r["scene_scale_length"])
    for name, rows in (("TRANSFORMS", t), ("PIVOT", p), ("ZERO_AREA", z), ("MATERIAL", m)):
        for r in rows[:a.top]:
            if name == "TRANSFORMS":
                print("  FAIL %-10s %-26s scale=%s rot=%s° %s"
                      % (name, r["obj"], r["scale"], r["rot_deg"],
                         "【非均匀】" if r.get("non_uniform") else "【均匀】"))
            if r.get("non_uniform"):
                print("      复查剪切（apply 后粘贴）：")
                print("        for pb in arm.pose.bones:")
                print("            m = pb.bone.matrix_local.to_3x3()")
                print("            err = (m.transposed() @ m - Matrix.Identity(3)).determinant()")
                print("            # |err| > 1e-4 即该骨骼带剪切")
            else:
                print("  FAIL %-10s %-26s %s" % (name, r["obj"],
                      r.get("faces") or r.get("axis") or r.get("scale")))
    print("  D1 零面积面来源：%d 件" % len(rows_deg))
    if rows_src:
        print("    源 blend 零面积面合计 %d 面（%s）" % (
            sum(r["src_zero_area"] for r in rows_src),
            "；".join("%s=%d" % (r["obj"], r["src_zero_area"]) for r in rows_src if r["src_zero_area"]) or "全 0"))
    for r in rows_deg[:a.top]:
        src = None
        print("    %-26s dissolve 前 %d → 后 %d（面 %d）%s"
              % (r["obj"], r["before"], r["after"], r["faces_after"],
                 "" if src is None else "；源 blend 里 %d 面" % src))
    base_path = os.path.abspath(a.baseline) if a.baseline else ""
    if base_path:
        print("  D2 孤岛基线：%s（%d 件）；超出基线的新增 %d 件，回落 %d 件"
              % (os.path.basename(base_path), len(base or {}), len(new_isl), len(lost_isl)))
        for r in lost_isl[:a.top]:
            print("    LOST %-26s 岛 %d（基线 %d）" % (r["obj"], r["islands"], r["base_islands"]))
        for r in new_isl[:a.top]:
            print("    NEW  %-26s %s：岛 %d（基线 %d）min %s mm²"
                  % (r["obj"], r["kind"], r["islands"], r.get("base_islands", 0),
                     r["min_area_mm2"]))
    print("  D2 微小孤岛隔离度：%d 件" % len(rows_tiny))
    for r in rows_tiny[:a.top]:
        print("    %-26s 岛 %3d 最小岛 %8.4f mm² 距其余 %s mm" % (
            r["obj"], r["islands"], r["tiny_area_mm2"], r["dist_to_rest_mm"]))

    if a.json:
        payload = {"blend": bpy.data.filepath, "objects": len(objs),
                   "transforms": t, "unit_scale": u, "pivot": p, "zero_area": z, "material": m,
                   "degenerate": rows_deg, "degenerate_src": rows_src,
                   "shell_def": topology.SHELL_DEF,
                   "tiny_islands": rows_tiny, "island_stats": isl_stats,
                   "island_new": new_isl, "island_lost": lost_isl, "critical": crit, "warn": warn,
                   "rc_class": "ok_report_only" if a.report_only else
                   gate_rc.classify(0 if not crit else 1),
                   "report_only": a.report_only}
        payload["qa_verdict"] = qa.from_contract(
            {"blocking": crit, "warning": warn, "report_only": a.report_only})
        write_json(a.json, payload, indent=1)
    raise SystemExit(0 if (a.report_only or not crit) else 1)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException:
        # Blender 对 -P 脚本的未捕获异常在部分路径下只打印、仍返回 0：
        # 这里显式打死退出码，保证「脚本炸了」绝不会被下游当成 rc=0 放行。
        import traceback
        traceback.print_exc()
        sys.stdout.flush(); sys.stderr.flush()
        os._exit(97)
