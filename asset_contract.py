"""asset_contract.py — L0 资产卫生契约：五项一次全出，一个退出码

    blender -b x.blend -P _rigcheck/asset_contract.py -- [--json r.json] [--tiny-mode info|strict]

五项（docs/1121 C7 的 L0 剩余项）：

  1. transforms  变换未应用：scale 偏离 1 或 rotation 非零（导出后节点 transform 会污染碰撞/LOD/贴图尺度）
  2. pivot       枢轴在自身 bbox 内（跑到外面 → 引擎里绕体外一点转）
  3. zero_area   零面积面（poly.area < 1e-10，NaN 法线的来源）
  4. material    面缺材质：material_index 越界，或槽位 .material 为 None
  5. islands     微小孤岛：连通分量里面积/对角线小到不构成资产的碎屑

分级：前四项默认 critical（定义性判据，无阈值可调）；第五项默认只读数（`--tiny-mode strict`
才参与判红，hard line 由 `--tiny-area` mm² / `--tiny-diag` mm 给）。

豁免：`WGT-`（Rigify 控形件，非交付件）默认跳过；`--ignore` 再补件名前缀。
已知边界：本脚本只看「卫生」，不看语义（件名/组标签/是否该合并），也不看权重形变。
"""
import argparse
import json
import os
import sys
from collections import defaultdict

import bpy
import bmesh

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import verdict_map as qa  # noqa: E402  六档 QA 结论（docs/1157，additive）


def parse():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default="")
    ap.add_argument("--ignore", default="", help="额外跳过的件名前缀（逗号分隔）")
    ap.add_argument("--scale-tol", type=float, default=1e-6)
    ap.add_argument("--rot-tol", type=float, default=1e-6, help="弧度")
    ap.add_argument("--zero-area", type=float, default=1e-10)
    ap.add_argument("--tiny-mode", choices=["info", "warn", "strict"], default="warn",
                    help="info=只读数；warn=读数+判 WARN（默认，标定期口径）；strict=判红")
    ap.add_argument("--tiny-scope", choices=["delivery", "unskinned", "all"], default="delivery",
                    help="孤岛候选集：delivery=可见交付件（除 WGT-）｜unskinned=与枢轴同一套｜all")
    ap.add_argument("--pivot-mode", choices=["warn", "critical"], default="warn",
                    help="枢轴默认 warning：允许合法外置枢轴，标定后再决定是否升 critical")
    ap.add_argument("--report-only", action="store_true",
                    help="只读数不判红（退出码恒 0），标定期用")
    ap.add_argument("--pivot-allow", default="",
                    help="枢轴豁免白名单（件名前缀，逗号分隔）")
    ap.add_argument("--tiny-allow", default="",
                    help='孤岛豁免（"件名:材质名:面积下限-上限"，逗号分隔；只给人工签过的真实小件，不预填）')
    ap.add_argument("--skip-transforms", action="store_true",
                    help="跳过变换项（角色链：蒙皮件变换恒为空，留给静态件分支查）")
    ap.add_argument("--rc-mode", choices=["bool", "mask"], default="bool",
                    help="退出码：bool=0/1 ｜ mask=按位（1 变换 2 枢轴 4 零面积 8 缺材质 16 孤岛）")
    ap.add_argument("--tiny-area", type=float, default=1.0, help="strict 下判碎屑的面积阈值 mm²")
    ap.add_argument("--tiny-diag", type=float, default=2.0, help="strict 下判碎屑的对角线阈值 mm")
    ap.add_argument("--top", type=int, default=8)
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    return ap.parse_args(argv)


def mesh_objs(ignore):
    ign = ["WGT-"] + [s for s in ignore.split(",") if s]
    return [o for o in bpy.data.objects
            if o.type == "MESH" and len(o.data.vertices) > 0
            and not any(o.name.startswith(p) for p in ign)]


def check_unit_scale(tol=1e-6):
    """场景单位尺度（§二十三）：scale 是 1 但 scene.scale_length=0.01 时，
    remove_doubles/collapse/碰撞壳全在错空间里执行，且脚本静默 exit 0。"""
    import bpy as _b
    sl = float(_b.context.scene.unit_settings.scale_length)
    if abs(sl - 1.0) > tol:
        return [{"scene_scale_length": sl}]
    return []


def check_transforms(objs, a):
    rows = []
    for o in objs:
        ds = max(abs(o.scale[i] - 1.0) for i in range(3))
        dr = max(abs(v) for v in o.rotation_euler)
        if ds > a.scale_tol or dr > a.rot_tol:
            sc = [abs(v) for v in o.scale]
            spread = (max(sc) - min(sc)) / max(max(sc), 1e-9)
            rows.append({"obj": o.name, "scale": [round(v, 6) for v in o.scale],
                         "rot_deg": [round(v * 57.29578, 2) for v in o.rotation_euler],
                         "non_uniform": bool(spread > 1e-3),
                         "note": "非均匀缩放：apply 后还需复查骨骼继承链剪切" if spread > 1e-3
                         else "均匀缩放/旋转：apply 即可"})
    return rows


def pivot_candidates(objs):
    """枢轴只对「会作为独立节点被引擎旋转」的件有意义：
    绑在骨架上的网格（有 ARMATURE 修改器或父级到骨/物体）由父变换驱动，原点在世界 0 是常态。"""
    out = []
    for o in objs:
        if o.parent is not None:
            continue
        if any(m.type == "ARMATURE" for m in o.modifiers):
            continue
        out.append(o)
    return out


def check_pivot(objs, eps=1e-6, allow=()):
    rows = []
    for o in objs:
        if any(o.name.startswith(p) for p in allow):
            continue
        bb = o.bound_box  # 8 个角点，物体局部空间
        lo = [min(p[i] for p in bb) for i in range(3)]
        hi = [max(p[i] for p in bb) for i in range(3)]
        out = [i for i in range(3) if not (lo[i] - eps <= 0.0 <= hi[i] + eps)]
        if out:
            rows.append({"obj": o.name,
                         "axis": "XYZ"[out[0]],
                         "lo_mm": round(lo[out[0]] * 1000, 2),
                         "hi_mm": round(hi[out[0]] * 1000, 2)})
    return rows


def check_zero_area(objs, thr):
    rows = []
    for o in objs:
        n = sum(1 for p in o.data.polygons if p.area < thr)
        if n:
            rows.append({"obj": o.name, "faces": n})
    return rows


def check_material(objs):
    rows = []
    for o in objs:
        slots = len(o.material_slots)
        bad_idx = 0
        bad_none = 0
        for p in o.data.polygons:
            if p.material_index >= slots:
                bad_idx += 1
            elif o.material_slots[p.material_index].material is None:
                bad_none += 1
        if bad_idx or bad_none:
            rows.append({"obj": o.name, "slots": slots,
                         "idx_out_of_range": bad_idx, "slot_none": bad_none})
    return rows


def tiny_candidates(objs, scope):
    if scope == "all":
        return objs
    if scope == "unskinned":
        return pivot_candidates(objs)
    return [o for o in objs if not o.hide_viewport and not o.hide_render]


def islands_of(o):
    """返回每岛 (面积 mm², 对角线 mm)；用 bmesh 连通分量，避免依赖外部库。"""
    bm = bmesh.new()
    bm.from_mesh(o.data)
    bm.faces.ensure_lookup_table()
    seen = set()
    out = []
    for f0 in bm.faces:
        if f0.index in seen:
            continue
        stack = [f0]
        seen.add(f0.index)
        faces = []
        while stack:
            f = stack.pop()
            faces.append(f)
            for e in f.edges:
                for nf in e.link_faces:
                    if nf.index not in seen:
                        seen.add(nf.index)
                        stack.append(nf)
        mats = {f.material_index for f in faces}
        area = sum(f.calc_area() for f in faces)
        vs = [v.co for f in faces for v in f.verts]
        if vs:
            lo = [min(v[i] for v in vs) for i in range(3)]
            hi = [max(v[i] for v in vs) for i in range(3)]
            diag = sum((hi[i] - lo[i]) ** 2 for i in range(3)) ** 0.5
        else:
            diag = 0.0
        cen = (sum(v.x for v in vs) / len(vs) if vs else 0.0,
               sum(v.y for v in vs) / len(vs) if vs else 0.0,
               sum(v.z for v in vs) / len(vs) if vs else 0.0)
        out.append((area * 1e6, diag * 1000, cen, sorted(mats)))  # m²→mm², m→mm
    bm.free()
    return out


def parse_tiny_allow(spec):
    """"件名:材质名:min-max" → [(mesh, mat, lo, hi)]；材质名可为 * 通配。"""
    out = []
    for item in spec.split(","):
        parts = item.split(":")
        if len(parts) != 3 or "-" not in parts[2]:
            continue
        lo, hi = parts[2].split("-", 1)
        out.append((parts[0].strip(), parts[1].strip(), float(lo), float(hi)))
    return out


def tiny_allowed(name, mats, area, allow):
    for mesh, mat, lo, hi in allow:
        if name != mesh:
            continue
        if mat != "*" and mat not in mats:
            continue
        if lo <= area <= hi:
            return True
    return False


def geom_sig(o):
    """几何复制件指纹：顶点/面数 + 包围盒对角线 + 质心（镜像件因质心不同不会误判）。"""
    vs = [v.co for v in o.data.vertices]
    lo = [min(v[i] for v in vs) for i in range(3)]
    hi = [max(v[i] for v in vs) for i in range(3)]
    diag = round(sum((hi[i] - lo[i]) ** 2 for i in range(3)) ** 0.5, 4)
    cen = [round(sum(v[i] for v in vs) / len(vs), 3) for i in range(3)]
    return (len(vs), len(o.data.polygons), diag, tuple(cen))


def check_islands(objs, a):
    """读数：每件岛数、最小岛面积/对角线、最大岛面积；strict 下按 hard line 判红。"""
    detail, fails = [], []
    sigs = {}
    for o in objs:
        isl = islands_of(o)
        if len(isl) <= 1:
            continue
        sig = geom_sig(o)
        dup_of = sigs.get(sig)
        if dup_of:
            detail.append({"obj": o.name, "dup_of": dup_of, "islands": len(isl)})
            print("  ISLANDS 几何复制件 %s ≡ %s（不重复计数）" % (o.name, dup_of))
            continue
        sigs[sig] = o.name
        small = sorted(isl, key=lambda t: t[0])
        c0 = small[0][2]
        row = {"obj": o.name, "islands": len(isl),
               "min_area_mm2": round(small[0][0], 6),
               "min_diag_mm": round(small[0][1], 4),
               "max_area_mm2": round(max(t[0] for t in isl), 3),
               "n_lt_1": sum(1 for ar, _d, _c, _m in isl if ar < 1.0),
               "n_lt_2": sum(1 for ar, _d, _c, _m in isl if ar < 2.0),
               "n_lt_5": sum(1 for ar, _d, _c, _m in isl if ar < 5.0),
               "n_lt_10": sum(1 for ar, _d, _c, _m in isl if ar < 10.0),
               "smallest": [[round(ar, 4), round(dg, 3),
                             [round(c * 1000, 1) for c in cen],
                             [o.data.materials[m].name if m < len(o.data.materials) and o.data.materials[m] else "?"
                              for m in ms]]
                            for ar, dg, cen, ms in small[:8]]}
        detail.append(row)
        if a.tiny_mode == "strict":
            allow = parse_tiny_allow(a.tiny_allow)
            hits = []
            for ar, dg, cen, ms in isl:
                if not (ar < a.tiny_area or dg < a.tiny_diag):
                    continue
                mnames = [o.data.materials[m].name if m < len(o.data.materials) and o.data.materials[m] else "?"
                          for m in ms]
                if tiny_allowed(o.name, mnames, ar, allow):
                    continue
                hits.append((ar, dg, cen, ms))
            if hits:
                hits.sort(key=lambda t: t[0])
                fails.append({"obj": o.name, "tiny_islands": len(hits),
                              "islands": len(isl), "min_area_mm2": row["min_area_mm2"],
                              "hits": [[round(ar, 4), round(dg, 3),
                                        [round(c * 1000, 1) for c in cen],
                                        [o.data.materials[m].name if m < len(o.data.materials) and o.data.materials[m] else "?"
                                         for m in ms]] for ar, dg, cen, ms in hits[:8]]})
    return detail, fails


def main():
    a = parse()
    objs = mesh_objs(a.ignore)
    if not objs:
        print("CONTRACT SKIP：没有可检的 mesh 件（全被 WGT/ignore 过滤）")
        raise SystemExit(2)

    t = [] if a.skip_transforms else check_transforms(objs, a)
    pcs = pivot_candidates(objs)
    allow = [x for x in a.pivot_allow.split(",") if x]
    p = check_pivot(pcs, allow=allow)   # 白名单：合法外置枢轴（悬挂件等）
    z = check_zero_area(objs, a.zero_area)
    m = check_material(objs)
    tcs = tiny_candidates(objs, a.tiny_scope)
    isl_detail, isl_fail = check_islands(tcs, a)

    blocking, warning = [], []
    for name, rows, lvl in (("transforms", t, "critical"), ("pivot", p, a.pivot_mode),
                            ("zero_area", z, "critical"), ("material", m, "critical")):
        if not rows:
            continue
        (blocking if lvl == "critical" else warning).append(name)
    if a.tiny_mode == "strict" and isl_fail:
        blocking.append("islands")
    elif a.tiny_mode == "warn" and isl_fail:
        warning.append("islands")

    verdict = "FAIL " + ",".join(blocking) if blocking else ("WARN " + ",".join(warning) if warning else "OK")
    if a.report_only:
        verdict += "（只报告，不判红）"
    print("CONTRACT 件数=%d（枢轴候选 %d / 孤岛候选 %d，scope=%s）tiny=%s → %s"
          % (len(objs), len(pcs), len(tcs), a.tiny_scope, a.tiny_mode, verdict))
    for name, rows in (("TRANSFORMS", t), ("PIVOT", p), ("ZERO_AREA", z), ("MATERIAL", m)):
        for r in rows[:a.top]:
            if name == "TRANSFORMS":
                print("  FAIL %-10s %-26s scale=%s rot(deg)=%s"
                      % (name, r["obj"], r["scale"], r["rot_deg"]))
            elif name == "PIVOT":
                print("  FAIL %-10s %-26s 原点在 bbox 外的 %s 轴（bbox %.1f–%.1fmm）"
                      % (name, r["obj"], r["axis"], r["lo_mm"], r["hi_mm"]))
            elif name == "ZERO_AREA":
                print("  FAIL %-10s %-26s %d 个面 < %g" % (name, r["obj"], r["faces"], a.zero_area))
            else:
                print("  FAIL %-10s %-26s 槽 %d：越界 %d 面 / 空槽 %d 面"
                      % (name, r["obj"], r["slots"], r["idx_out_of_range"], r["slot_none"]))

    if isl_detail:
        detail_sorted = sorted([r for r in isl_detail if "min_area_mm2" in r],
                               key=lambda r: r["min_area_mm2"])
        print("  ISLANDS 最小岛质心（mm）：" + "；".join(
            "%s (%s)" % (r["obj"], r["smallest"][0][2]) for r in detail_sorted[:4]))
        print("  ISLANDS（只读，%d 件多岛）最小面积 top:" % len(isl_detail))
        for r in detail_sorted[:a.top]:
            print("    %-28s 岛%3d 最小面积 %10.4f mm² 最小对角线 %8.3f mm 最大岛 %10.1f mm²"
                  % (r["obj"], r["islands"], r["min_area_mm2"], r["min_diag_mm"], r["max_area_mm2"]))
    if isl_fail:
        print("  FAIL ISLANDS strict：%d 件含碎屑（area<%gmm² 或 diag<%gmm）"
              % (len(isl_fail), a.tiny_area, a.tiny_diag))
        for r in isl_fail[:a.top]:
            print("    %-28s 碎屑 %d/%d 岛，最小面积 %g mm²"
                  % (r["obj"], r["tiny_islands"], r["islands"], r["min_area_mm2"]))
            for ar, dg, cen, ms in r.get("hits", [])[:5]:
                print("        hit area %.4f mm² diag %.2f mm 质心 %s 材质 %s"
                      % (ar, dg, cen, ",".join(ms) or "?"))

    # 退出码契约：bool=0/1；mask=按位（1 变换 2 枢轴 4 零面积 8 缺材质 16 孤岛）
    bits = {"transforms": 1, "pivot": 2, "zero_area": 4, "material": 8, "islands": 16}
    rc = 0
    if blocking and not a.report_only:
        if a.rc_mode == "mask":
            for name in blocking:
                rc |= bits.get(name, 0)
        else:
            rc = 1

    if a.json:
        payload = {"blend": bpy.data.filepath, "objects": len(objs),
                   "tiny_mode": a.tiny_mode, "tiny_scope": a.tiny_scope,
                   "transforms": t, "pivot": p, "zero_area": z, "material": m,
                   "islands": isl_detail, "islands_fail": isl_fail,
                   "blocking": blocking, "warning": warning,
                   "tiny_allow": a.tiny_allow, "skip_transforms": a.skip_transforms,
                   "report_only": a.report_only}
        payload["qa_verdict"] = qa.from_contract(payload)
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)

    # 哨兵：只有走完五项 + JSON 写出后才会打印。调用侧解析这一行，比 Blender 退出码可靠
    # （脚本异常若被 try/except 吞掉，进程仍会退 0）。
    print("__CONTRACT_RC__=%d" % rc)
    raise SystemExit(rc)


if __name__ == "__main__":
    main()
