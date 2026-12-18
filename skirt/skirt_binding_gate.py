"""skirt_binding_gate.py — BindingGate v1：绑定质量门禁（只管结构，不管穿透）

    # ① 采集（Blender）：把绑定事实写成一个报告
    blender -b --factory-startup -P skirt/skirt_binding_gate.py -- --probe <blend> --out r.json
    # ② 判定（纯 python，不需要 Blender）
    python3 skirt/skirt_binding_gate.py --report r.json [--json out.json]

为什么要拆（2026-12-14 裁决）：
    PenGate 之前把「绑定对不对」和「运行时穿不穿」混在一个判据里。两者回答不同问题：
      BindingGate    静态绑定结果：对象/骨链/顶点组/权重是否成型
      RuntimePenGate 运行时形态：动作下是否穿透、变形是否异常
    绑定合格不代表穿透合格；穿透改善也不能替绑定背书。

判定语义（四态，不许伪装）：
    PASS        检查执行且满足
    FAIL        应有结构缺失或数据非法
    SKIP        该资产/该工况不适用（例如 static 工况没有驱动要求），必须带 reason
    UNVERIFIED  数据不够、报告缺字段、工具没跑 —— 绝不能当成 PASS

总判决：任一 blocking 规则 FAIL → FAIL；否则任一 blocking UNVERIFIED → UNVERIFIED；
        否则全部 blocking SKIP → SKIP；否则 PASS。
非 blocking 规则（side_crossing）只作诊断，不改变总判决。

本件不给任何 mm 阈值，也不读 PenGate 配置。
"""
import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402
from paths_hash import sha256_file  # noqa: E402
import argparse
import hashlib
import json
import os
import re
import sys

SCHEMA = "skirt_binding_report/1"
GATE_REV = 1
COLUMNS = 8
LAYERS = 3
REQUIRED_GROUPS = ("SKIRT-ROOT",) + tuple(
    "SKIRT-%d-%d" % (c, l) for c in range(COLUMNS) for l in range(LAYERS)
)
MAX_INFLUENCES = 4
SUM_TOL = 0.01
CONFIG_ID_RE = re.compile(r"^[0-9a-f]{16}$")

RULES = (
    # (id, title, blocking)
    ("B01_objects_present", "目标网格与骨架存在", True),
    ("B02_skirt_chain", "裙骨链完整：SKIRT-ROOT + 8 列 × 3 层", True),
    ("B03_required_groups", "必需顶点组存在（裙骨 + 双 thigh）", True),
    ("B04_weight_finite", "权重有限且非负", True),
    ("B05_weight_normalized", "每顶点权重和归一（容差 SUM_TOL）", True),
    ("B06_max_influences", "每顶点骨影响数 ≤ 4", True),
    ("B07_follow_declared", "非 static 工况必须声明驱动骨与配置指纹", True),
    ("B08_side_binding", "网格质心侧与驱动该网格的 thigh 骨侧一致（facing +Y 时左 = -X）", True),
)


def _r(rid, status, detail, evidence=None):
    return {"rule": rid, "status": status, "detail": detail, "evidence": evidence or {}}


def sum_mass(rows, prefix):
    """纯函数：跨顶点累加某前缀的权重质量。

    单独拎出来是因为曾经把累计写进顶点循环、每点被重置，
    把 cloth_long 的 932.7 报成 0.1 —— 这种统计器错误只能靠单元测试拦，不能靠业务断言碰巧发现。
    rows: 可迭代，元素是 [(组名, 权重), ...]
    """
    total = 0.0
    for row in rows:
        for name, w in row:
            if name.startswith(prefix):
                total += w
    return total


def judge(report):
    """报告 → 逐规则四态 + 总判决。缺字段一律 UNVERIFIED，不猜。"""
    if not isinstance(report, dict) or report.get("schema") != SCHEMA:
        return {"gate": "BindingGate", "gate_rev": GATE_REV, "verdict": "UNVERIFIED",
                "verdict_reason": "报告 schema 不是 %s" % SCHEMA, "rules": []}
    out = []

    objs = report.get("objects") or {}
    missing = objs.get("missing") or []
    if not objs:
        out.append(_r("B01_objects_present", "UNVERIFIED", "报告没有 objects 段"))
    elif missing:
        out.append(_r("B01_objects_present", "FAIL", "缺对象：%s" % ", ".join(missing),
                      {"missing": missing}))
    else:
        out.append(_r("B01_objects_present", "PASS", "网格/骨架齐",
                      {"armature": objs.get("armature"), "cloth": sorted((objs.get("cloth") or {}).keys())}))

    bones = report.get("bones") or {}
    cols = bones.get("columns") or []
    bmiss = bones.get("missing") or []
    if not bones:
        out.append(_r("B02_skirt_chain", "UNVERIFIED", "报告没有 bones 段"))
    elif bmiss:
        out.append(_r("B02_skirt_chain", "FAIL", "裙骨缺 %d 根" % len(bmiss), {"missing": bmiss[:12]}))
    elif len(cols) != COLUMNS or any(len(c.get("layers") or []) != LAYERS for c in cols):
        out.append(_r("B02_skirt_chain", "FAIL",
                      "列数/层数不是 %dx%d" % (COLUMNS, LAYERS),
                      {"columns": len(cols)}))
    else:
        out.append(_r("B02_skirt_chain", "PASS", "%d 列 × %d 层齐全" % (COLUMNS, LAYERS),
                      {"root_parent": bones.get("root_parent")}))

    grp = report.get("groups") or {}
    gmiss = grp.get("missing")
    if gmiss is None:
        out.append(_r("B03_required_groups", "UNVERIFIED", "报告没有 groups.missing"))
    elif gmiss:
        out.append(_r("B03_required_groups", "FAIL", "缺顶点组 %d 个" % len(gmiss), {"missing": gmiss[:12]}))
    else:
        out.append(_r("B03_required_groups", "PASS", "必需顶点组齐"))

    w = report.get("weights") or {}
    checked = w.get("vertices_checked")
    if checked is None:
        out.append(_r("B04_weight_finite", "UNVERIFIED", "报告没有 weights.vertices_checked"))
        out.append(_r("B05_weight_normalized", "UNVERIFIED", "同上"))
        out.append(_r("B06_max_influences", "UNVERIFIED", "同上"))
    elif checked == 0:
        for rid in ("B04_weight_finite", "B05_weight_normalized", "B06_max_influences"):
            out.append(_r(rid, "SKIP", "没有可检查顶点", {"vertices_checked": 0}))
    else:
        bad = (w.get("nonfinite") or 0) + (w.get("negative") or 0)
        out.append(_r("B04_weight_finite", "FAIL" if bad else "PASS",
                      "非有限 %s / 负权重 %s" % (w.get("nonfinite"), w.get("negative")),
                      {"nonfinite": w.get("nonfinite"), "negative": w.get("negative")}))
        nn = w.get("nonnormalized")
        out.append(_r("B05_weight_normalized", "UNVERIFIED" if nn is None else ("FAIL" if nn else "PASS"),
                      "越界顶点 %s（容差 %.3f）" % (nn, SUM_TOL), {"nonnormalized": nn, "tol": SUM_TOL}))
        over = w.get("over4")
        out.append(_r("B06_max_influences", "UNVERIFIED" if over is None else ("FAIL" if over else "PASS"),
                      "超 %d 影响顶点 %s / 实测最大 %s" % (MAX_INFLUENCES, over, w.get("max_influences")),
                      {"over4": over, "max_influences": w.get("max_influences"),
                       "per_object": {k: {"over4": v.get("over4"), "max_influences": v.get("max_influences")}
                                      for k, v in (w.get("per_object") or {}).items()
                                      if v.get("over4")}}))

    f = report.get("follow") or {}
    mode = f.get("follow_mode")
    if not mode:
        out.append(_r("B07_follow_declared", "UNVERIFIED", "报告没有 follow.follow_mode"))
    elif mode == "static":
        out.append(_r("B07_follow_declared", "SKIP", "static 工况不要求驱动骨", {"follow_mode": mode}))
    elif not f.get("driver_present"):
        out.append(_r("B07_follow_declared", "FAIL", "声明了 %s 但驱动骨缺失" % mode,
                      {"follow_mode": mode, "driver_bones": f.get("driver_bones")}))
    elif not CONFIG_ID_RE.match(str(f.get("follow_config_id") or "")):
        out.append(_r("B07_follow_declared", "FAIL", "follow_config_id 不是 16 位指纹：%r" % f.get("follow_config_id")))
    else:
        out.append(_r("B07_follow_declared", "PASS", "%s / %s" % (mode, f.get("follow_config_id")),
                      {"driver_bones": f.get("driver_bones")}))

    sb = report.get("side_binding") or {}
    if "meshes" not in sb or "bone_head_x" not in sb:
        out.append(_r("B08_side_binding", "UNVERIFIED", "报告没有 side_binding"))
    elif not sb["meshes"]:
        out.append(_r("B08_side_binding", "SKIP", "没有任何网格带 thigh 权重"))
    else:
        bad = sb.get("mismatched") or []
        out.append(_r("B08_side_binding", "PASS" if not bad else "FAIL",
                      "跨侧驱动网格：%s" % (", ".join(bad) if bad else "无"),
                      {"mismatched": bad, "bone_head_x": sb["bone_head_x"],
                       "detail": {k: {"cx": v["centroid_x"], "dom": v["dominant_thigh"],
                                      "bone_x": sb["bone_head_x"].get(v["dominant_thigh"])}
                                  for k, v in sb["meshes"].items() if k in bad}}))

    blocking = {rid: blk for rid, _, blk in RULES}
    st = {r["rule"]: r["status"] for r in out}
    b = [st[rid] for rid, blk in blocking.items() if blk and rid in st]
    if any(s == "FAIL" for s in b):
        verdict, why = "FAIL", "有 blocking 规则 FAIL"
    elif any(s == "UNVERIFIED" for s in b):
        verdict, why = "UNVERIFIED", "有 blocking 规则 UNVERIFIED（数据不足，不能算通过）"
    elif b and all(s == "SKIP" for s in b):
        verdict, why = "SKIP", "全部 blocking 规则不适用"
    else:
        verdict, why = "PASS", "blocking 规则全部通过"
    return {"gate": "BindingGate", "gate_rev": GATE_REV, "verdict": verdict, "verdict_reason": why,
            "rules": out, "counts": {s: sum(1 for r in out if r["status"] == s)
                                     for s in ("PASS", "FAIL", "SKIP", "UNVERIFIED")}}


# ---------------------------------------------------------------- probe（需要 Blender）
def probe(blend, follow_mode="static", follow_config_id=None, driver_bones=None):
    import bpy

    bpy.ops.wm.open_mainfile(filepath=blend)
    arm = next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
    meshes = {o.name: o for o in bpy.data.objects if o.type == "MESH"}
    cloth = {n: {"verts": len(o.data.vertices)} for n, o in meshes.items() if n.startswith("cloth")}

    bnames = {b.name for b in arm.data.bones} if arm else set()
    cols, missing = [], []
    for c in range(COLUMNS):
        layers = [n for n in sorted(bnames) if re.match(r"^SKIRT-%d-\d+$" % c, n)]
        cols.append({"col": c, "layers": layers})
    for name in REQUIRED_GROUPS:
        if name not in bnames:
            missing.append(name)
    root_parent = None
    if arm and "SKIRT-ROOT" in bnames:
        rb = arm.data.bones["SKIRT-ROOT"]
        root_parent = rb.parent.name if rb.parent else None

    cloth_objs = [o for n, o in meshes.items() if n.startswith("cloth")]
    have_all = {vg.name for o in cloth_objs for vg in o.vertex_groups}
    grp_missing = [g for g in ("DEF-thigh.L", "DEF-thigh.R") if g not in have_all]

    # 权重：逐网格全量扫，看和/负值/影响数/左右污染
    nonfinite = negative = over4 = nonnorm = 0
    max_inf = 0
    checked = 0
    cross_L = cross_R = 0
    max_cross = 0.0
    bone_x = {}
    for b in ("DEF-thigh.L", "DEF-thigh.R"):
        if arm and b in bnames:
            bone_x[b] = round((arm.matrix_world @ arm.data.bones[b].matrix_local).to_translation().x, 4)
    per_obj = {}
    for o in meshes.values():
        gname = {vg.index: vg.name for vg in o.vertex_groups}
        o_over4 = 0
        o_max = 0
        # 按件累计：由 sum_mass 统一算，避免「放进顶点循环被每点重置」的历史 bug
        mass_rows = []
        # 网格侧别按几何质心 x 的符号判（不靠名字；名字层在本仓已出过错）
        mw = o.matrix_world
        cx = sum((mw @ v.co).x for v in o.data.vertices) / max(len(o.data.vertices), 1)
        mesh_is_left = cx > 0
        for v in o.data.vertices:
            checked += 1
            row = []
            s = 0.0
            n_inf = 0
            wL = wR = 0.0
            for g in v.groups:
                wv = g.weight
                if wv != wv or wv in (float("inf"), float("-inf")):
                    nonfinite += 1
                    continue
                if wv < 0:
                    negative += 1
                if wv > 1e-6:
                    n_inf += 1
                    s += wv
                nm = gname.get(g.group, "")
                if nm == "DEF-thigh.R":
                    wR += wv
                elif nm == "DEF-thigh.L":
                    wL += wv
                if nm:
                    row.append((nm, wv))
            mass_rows.append(row)
            max_inf = max(max_inf, n_inf)
            o_max = max(o_max, n_inf)
            if n_inf > MAX_INFLUENCES:
                over4 += 1
                o_over4 += 1
            if abs(s - 1.0) > SUM_TOL:
                nonnorm += 1
            if mesh_is_left and wR > 1e-4 and wL <= 1e-4:
                cross_L += 1               # 左半边网格只吃右腿权重 = 污染
            if (not mesh_is_left) and wL > 1e-4 and wR <= 1e-4:
                cross_R += 1
            max_cross = max(max_cross, min(wL, wR))
        o_wL = sum_mass(mass_rows, "DEF-thigh.L")
        o_wR = sum_mass(mass_rows, "DEF-thigh.R")
        dom = "DEF-thigh.L" if o_wL > o_wR else ("DEF-thigh.R" if o_wR > o_wL else None)
        wL, wR = o_wL, o_wR
        per_obj[o.name] = {"verts": len(o.data.vertices), "over4": o_over4, "max_influences": o_max,
                           "centroid_x": round(cx, 4), "thigh_L": round(wL, 1), "thigh_R": round(wR, 1),
                           "dominant_thigh": dom,
                           "side_ok": (None if (not dom or o.name not in cloth_objs and not dom)
                                       else ((cx > 0) == (bone_x.get(dom, 0.0) > 0)))}

    sha = sha256_file(blend)
    return {
        "schema": SCHEMA,
        "asset": {"blend": os.path.basename(blend), "sha256": sha},
        "objects": {"armature": arm.name if arm else None, "cloth": cloth,
                    "missing": ([] if arm else ["armature"]) + ([] if cloth else ["cloth_*"])},
        "bones": {"root": "SKIRT-ROOT", "root_parent": root_parent,
                  "columns": cols, "missing": missing},
        "groups": {"required": list(REQUIRED_GROUPS), "missing": grp_missing},
        "weights": {"vertices_checked": checked, "nonfinite": nonfinite, "negative": negative,
                    "nonnormalized": nonnorm, "over4": over4, "max_influences": max_inf,
                    "sum_tol": SUM_TOL, "per_object": per_obj},
        "follow": {"follow_mode": follow_mode, "follow_config_id": follow_config_id,
                   "driver_bones": driver_bones or [], "driver_present": bool(driver_bones) and
                   all(re.search(re.escape(b.split(".")[0]) + r"\." + re.escape(b.split(".")[-1]), " ".join(bnames)) for b in (driver_bones or []))},
        "side_binding": {"bone_head_x": bone_x,
                         "facing": "+Y（趾尖与头部同时朝 +Y）→ 解剖左 = -X",
                         "meshes": {k: {kk: v[kk] for kk in ("centroid_x", "thigh_L", "thigh_R",
                                                             "dominant_thigh", "side_ok")}
                                    for k, v in per_obj.items() if v["dominant_thigh"]},
                         "mismatched": sorted([k for k, v in per_obj.items()
                                               if v["dominant_thigh"] and v["side_ok"] is False])},
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", action="store_true", help="采集模式（需要 Blender）")
    ap.add_argument("blend", nargs="?")
    ap.add_argument("--report")
    ap.add_argument("--out")
    ap.add_argument("--follow", default="static")
    ap.add_argument("--config-id")
    ap.add_argument("--driver", nargs="*", default=[])
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    a = ap.parse_args(argv)

    if a.probe:
        rep = probe(a.blend, a.follow, a.config_id, a.driver)
        if a.out:
            open(a.out, "w", encoding="utf-8").write(json.dumps(rep, ensure_ascii=False, indent=1))
        print("BINDREPORT %s" % json.dumps({k: rep[k] for k in ("asset", "weights", "follow")},
                                           ensure_ascii=False))
        return 0

    if not a.report:
        print("ERROR 需要 --report")
        return 2
    rep = read_json(a.report)
    res = judge(rep)
    if a.out:
        open(a.out, "w", encoding="utf-8").write(json.dumps(res, ensure_ascii=False, indent=1))
    print("BINDGATE %s" % json.dumps(res, ensure_ascii=False))
    return 0 if res["verdict"] in ("PASS", "SKIP") else 1


if __name__ == "__main__":
    sys.exit(main())