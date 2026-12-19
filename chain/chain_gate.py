# -*- coding: utf-8 -*-
"""chain_gate.py — 整链摊派口径的门禁读数（glb 交付口径）。

    blender -b chain_koharu_pin3.blend --python chain_gate.py -- \
        --totals 45,60,70 --joints 6 --influences 4 --limit 2.1 \
        --out reports/.../koharu_chain_gate.json

为什么（ADR §二十.50/.52）：闸门现行「单骨 ±70」在解剖上不存在；真人前屈由 5–7 节分摊。
这里把总角**均摊**到整条 DEF 脊柱链，在 glb（无约束）上量：
  p999 / ELS / abs p99.9 / max / 最大位移，并给出 vs limit 的判词。
只读：导出 glb 后量，不改 blend。

口径（§二十.52）：
  - `--influences 4`（默认）导出时 LIMIT TOTAL=4，对齐 glTF 规范下限与 UE Interchange；
    `all` 才带 5–9 骨（Blender 自见口径，引擎不认）。
  - `--parts` 同时出逐件读数，用于定位白牙/切缝落在哪件。

锐评整改（2026-12-19）P0/P1：
  1) 缺失骨骼不再让测试强度缩水：总角按**实际存在**的骨均摊，并回读 pose 验证实际施加角度；
     请求骨缺失/无骨可摆/强度对不上 → FAIL COVERAGE/POSE（不再按原标签 PASS）。
  2) 有效样本门禁：没有任何有效边 → FAIL NO_EVIDENCE（旧版空 cls_rows 直接 PASS）；
     逐类覆盖显式报告 classes_present/classes_measured/empty_classes，有网格却没测出有效边的类
     同样计入 NO_EVIDENCE（零样本不得判 PASS，Scope Contract）。
  3) 失败退出码：任一姿态 FAIL → 返回 2（旧版 main() 只写 JSON 永远 rc 0）。
  4) 固定 /tmp/chain_gate_rest.glb 换每次运行独立临时目录（并发互不覆盖），结束即清理。
  5) 切缝检测升级：真实边界顶点 + 邻域格子哈希跨件配对（不再 1e-4 量化桶漏配），
     同时给最大值 / p99 / 静息基线 / 相对增量 / 裂口总长 / 裂口面积估计；
     p99 或 max 任一超限都判 SEAM（局部极端裂口不再被百分位掩盖）；多件却一对都没找到 → SEAM_NONE。
  6) GLB JSON chunk 直读：primitive attributes 的 JOINTS_n/WEIGHTS_n 计数与权重 accessor 分量类型，
     不再只靠重导入后的 Blender 属性反推。

退出码：0 全部 PASS；2 存在 FAIL。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import riglib  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
import struct  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402
from pathlib import Path  # noqa: E402

import bpy  # noqa: E402
import numpy as np  # noqa: E402

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from riglib import pick_arm_by_meshes  # noqa: E402

import measure_metrics as mm  # noqa: E402
from pose import pose_sweep as ps    # noqa: E402
from proc_io import write_json  # noqa: E402
from chain import chain_common as CC  # noqa: E402

SPINE = ["DEF-spine.001", "DEF-spine.002", "DEF-spine.003",
         "DEF-spine.004", "DEF-spine.005", "DEF-spine.006"]


def parse_argv():
    from core.cli import spec   # 本地导入：脚本自举顺序不受影响
    # 老写法是 for k in ("--totals", "--out", ...) 的循环匹配，等价于下面这张表
    return spec(
        defaults={"totals": "45,60,70", "joints": 6, "out": "chain_gate.json",
                  "asset": "asset", "mode": "chain", "influences": "4", "limit": 2.1,
                  "parts": False, "seams": False, "seam_mm": 2.0, "seam_tol_mm": 0.05,
                  "bones": ""},
        options={"totals": "totals", "out": "out", "asset": "asset", "mode": "mode",
                 "influences": "influences", "joints": "joints", "limit": "limit",
                 "seam-mm": "seam_mm", "seam-tol-mm": "seam_tol_mm", "bones": "bones"},
        flags={"seams": ("seams", True), "parts": ("parts", True)},
        casts={"joints": int, "limit": float, "seam_mm": float, "seam_tol_mm": float},
    )


def meshes_of(arm, classes=("skin",)):
    """挂到 arm 的受测网格：统一走 chain_common.bound_meshes（parent==arm 或 Armature 修改器指向 arm）。"""
    return [m for m in CC.bound_meshes(arm) if ps.klass(m.name) in classes]


apply_chain = riglib.apply_chain


def _rows(rest, edges, base, cur, part):
    l0s, l1s, mids, disp = [], [], [], 0.0
    for n, e in edges.items():
        if not len(e):
            continue
        k = base[n] >= mm.MIN_EDGE
        if not k.any():
            continue
        l0s.append(base[n][k])
        l1s.append(np.linalg.norm(cur[n][e[k][:, 0]] - cur[n][e[k][:, 1]], axis=1))
        # 最坏边定位：失败时直接给中点坐标（glb 导入后的世界系），不必再单写脚本找
        mids.append(0.5 * (rest[n][e[k][:, 0]] + rest[n][e[k][:, 1]]))
        disp = max(disp, float(np.linalg.norm(cur[n] - rest[n], axis=1).max()))
    if not l0s:
        return None
    l0 = np.concatenate(l0s); l1 = np.concatenate(l1s); mid = np.concatenate(mids)
    r = mm.report(l0, l1, min_edge=mm.MIN_EDGE)
    sp = int(((l1 / np.maximum(l0, 1e-9) > mm.SPIKE_RATIO)
              & (l1 - l0 > mm.SPIKE_ABS_MM * 1e-3)).sum())
    ratio = l1 / np.maximum(l0, 1e-9)
    worst = [{"ratio": round(float(ratio[t]), 2), "rest_mm": round(float(l0[t]) * 1000, 1),
              "posed_mm": round(float(l1[t]) * 1000, 1),
              "mid_mm": [round(float(x) * 1000, 1) for x in mid[t]]}
             for t in np.argsort(-ratio)[:3]]
    return {"part": part, "p999": round(float(r["p999"]), 3), "els": round(float(r["els"]), 4),
            "abs_p999_mm": round(float(r["abs_p999_mm"]), 1),
            "abs_max_mm": round(float(r["abs_max_mm"]), 1),
            "spike_rate": round(sp / max(len(l1), 1), 5),
            "max_disp_mm": round(disp * 1000, 1), "n": int(r["n"]),
            "worst_edges": worst}


# ---------------------------------------------------------------- GLB JSON chunk 直读
def glb_json(path):
    """读 GLB 的 JSON chunk 原文（不依赖 Blender 导入）。"""
    with open(path, "rb") as f:
        magic, _ver, _total = struct.unpack("<4sII", f.read(12))
        if magic != b"glTF":
            raise ValueError("非 GLB 文件：%s" % path)
        ln, typ = struct.unpack("<I4s", f.read(8))
        if typ != b"JSON":
            raise ValueError("GLB 首个 chunk 不是 JSON：%r" % typ)
        return json.loads(f.read(ln).decode("utf-8"))


def glb_weight_report(js):
    """GLB JSON chunk → primitive 的 JOINTS_n / WEIGHTS_n 覆盖与权重 accessor 口径。"""
    accessors = js.get("accessors") or []
    prims = [p for m in (js.get("meshes") or []) for p in (m.get("primitives") or [])]
    jsets, wsets = {}, {}
    for p in prims:
        for k, v in (p.get("attributes") or {}).items():
            if k.startswith("JOINTS_"):
                jsets[k] = jsets.get(k, 0) + 1
            elif k.startswith("WEIGHTS_"):
                acc = accessors[v] if 0 <= v < len(accessors) else {}
                wsets.setdefault(k, set()).add((acc.get("componentType"), bool(acc.get("normalized"))))
    return {"prims": len(prims), "skins": len(js.get("skins") or []),
            "joint_sets": sorted(jsets), "weight_sets": {k: sorted(v) for k, v in sorted(wsets.items())},
            "has_joints_1": "JOINTS_1" in jsets}


# ---------------------------------------------------------------- 切缝：真实边界 + 邻域格子配对
def _boundary(ob):
    """返回 (边界顶点 bool 掩码, 边界边列表[(a,b)]；边恰被 1 个面共享)。"""
    me = ob.data
    n = len(me.vertices)
    mask = np.zeros(n, dtype=bool)
    if not len(me.polygons):
        return mask, []
    cnt = {}
    for p in me.polygons:
        vs = p.vertices
        k = len(vs)
        for i in range(k):
            a, b = vs[i], vs[(i + 1) % k]
            if a > b:
                a, b = b, a
            key = (a, b)
            cnt[key] = cnt.get(key, 0) + 1
    be = [(a, b) for (a, b), c in cnt.items() if c == 1]
    for a, b in be:
        mask[a] = mask[b] = True
    return mask, be


def seam_pairs(P, owner, boundary, tol):
    """跨件边界顶点配对（邻域 27 格哈希，不因量化边界漏配）。返回 (i0, i1, rest_d_mm)。"""
    idx = np.nonzero(boundary)[0]
    if not len(idx):
        return np.zeros(0, dtype=int), np.zeros(0, dtype=int), np.zeros(0)
    cell = np.floor(P[idx] / tol).astype(np.int64)
    buckets = {}
    for k, c in zip(idx, map(tuple, cell)):
        buckets.setdefault(c, []).append(int(k))
    offsets = [(dx, dy, dz) for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)]
    pairs = {}
    for k, c in zip(idx, map(tuple, cell)):
        k = int(k)
        for dx, dy, dz in offsets:
            for j in buckets.get((c[0] + dx, c[1] + dy, c[2] + dz), ()):
                if j == k or owner[j] == owner[k]:
                    continue
                d = float(np.linalg.norm(P[k] - P[j]))
                if d <= tol:
                    a, b = (k, j) if k < j else (j, k)
                    if (a, b) not in pairs or d < pairs[(a, b)]:
                        pairs[(a, b)] = d
    keys = sorted(pairs)
    i0 = np.array([p[0] for p in keys], dtype=int)
    i1 = np.array([p[1] for p in keys], dtype=int)
    return i0, i1, np.array([pairs[p] for p in keys], dtype=np.float64) * 1000.0


def seam_is_bad(sm, seam_mm):
    """切缝判据：p99 超限 或 最大值超过 2×limit（局部极端裂口不再被百分位掩盖）。"""
    return bool(sm) and "seam_p99_mm" in sm and (
        sm["seam_p99_mm"] > seam_mm or sm["seam_max_mm"] > 2.0 * seam_mm)


def _applied_strength_deg(arm, applied):
    """回读 pose：实际施加到每根骨上的局部旋转角之和的绝对值（度）。"""
    tot = 0.0
    for b in applied:
        pb = arm.pose.bones.get(b)
        if pb is None:
            continue
        q = pb.rotation_quaternion if pb.rotation_mode == "QUATERNION" else pb.rotation_euler.to_quaternion()
        w = max(-1.0, min(1.0, abs(float(q.w))))
        tot += math.degrees(2.0 * math.acos(w))
    return tot


def _seam_setup(rest, names_all, tol_mm, meshes):
    """从静息 rest 建跨件边界配对与基线；无可配对返回 None。"""
    P = np.concatenate([rest[n] for n in names_all])
    owner = np.concatenate([np.full(len(rest[n]), k) for k, n in enumerate(names_all)])
    bmask, gedge, off = [], [], 0
    for m in meshes:
        bm, be = _boundary(m)
        bmask.append(bm)
        gedge.extend((off + a, off + b) for a, b in be)
        off += len(bm)
    bmask = np.concatenate(bmask)
    glen, deg = [], {}
    for ga, gb in gedge:
        L = float(np.linalg.norm(P[ga] - P[gb])) * 1000.0
        glen.append(L)
        deg.setdefault(ga, []).append(L)
        deg.setdefault(gb, []).append(L)
    i0, i1, rest_d = seam_pairs(P, owner, bmask, tol_mm * 1e-3)
    if not len(i0):
        return None
    vsp = {v: sum(ls) / len(ls) for v, ls in deg.items()}
    bedges = [(ga, gb, glen[k], vsp.get(ga, 0.0), vsp.get(gb, 0.0)) for k, (ga, gb) in enumerate(gedge)]
    return dict(i0=i0, i1=i1, rest_d=rest_d, bedges=bedges)


def _seam_now(cur_all, setup):
    i0, i1, rest_d, bedges = setup["i0"], setup["i1"], setup["rest_d"], setup["bedges"]
    d = np.linalg.norm(cur_all[i0] - cur_all[i1], axis=1) * 1000.0
    delta = d - rest_d
    opened = d > 1.0
    open_len = 0.0
    if opened.any():
        open_v = set(i0[opened].tolist()) | set(i1[opened].tolist())
        seen_e = set()
        for ga, gb, L, _sa, _sb in bedges:
            key = (ga, gb) if ga < gb else (gb, ga)
            if (ga in open_v or gb in open_v) and key not in seen_e:
                seen_e.add(key)
                open_len += L
    vsp = {}
    for ga, gb, _L, sa, sb in bedges:
        vsp.setdefault(ga, sa); vsp.setdefault(gb, sb)
    sp = np.array([0.5 * (vsp.get(int(a), 0.0) + vsp.get(int(b), 0.0))
                   for a, b in zip(i0, i1)], dtype=np.float64)
    area = float(np.sum(d[opened] * sp[opened])) if opened.any() else 0.0
    return {"seam_p99_mm": round(float(np.quantile(d, 0.99)), 2),
            "seam_max_mm": round(float(d.max()), 2),
            "seam_gt1": int((d > 1.0).sum()), "seam_n": int(len(d)),
            "seam_rest_max_mm": round(float(rest_d.max()), 3),
            "seam_delta_max_mm": round(float(delta.max()), 2),
            "seam_open_len_mm": round(float(open_len), 1),
            "seam_open_area_mm2": round(area, 1)}


def main():
    o = parse_argv()
    totals = [float(x) for x in o["totals"].split(",") if x.strip()]
    any_fail = False
    with tempfile.TemporaryDirectory(prefix="chain_gate_") as tmpdir:
        glb = str(Path(tmpdir) / "rest.glb")
        bpy.ops.export_scene.gltf(
            filepath=glb, export_format="GLB",
            export_skins=True, export_all_influences=(o["influences"] == "all"),
            export_materials="NONE", use_selection=False)
        glb_rep = glb_weight_report(glb_json(glb))
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=glb)
    arm = pick_arm_by_meshes()
    meshes = meshes_of(arm, ("skin", "cloth", "hair"))
    has_extra = any(m.data.attributes.get("JOINTS_1") is not None for m in meshes)
    print("CHAIN glb %d 件｜%s｜skin+cloth+hair 顶点 %d"
          % (len(meshes), "含 JOINTS_1+（>4 骨）" if has_extra else "4 骨（只有 JOINTS_0）",
             sum(len(m.data.vertices) for m in meshes)))
    print("CHAIN glb-json prims=%d skins=%d joint_sets=%s weight_sets=%s"
          % (glb_rep["prims"], glb_rep["skins"], ",".join(glb_rep["joint_sets"]) or "-",
             glb_rep["weight_sets"]))
    if arm is None or not meshes:
        # 零样本：glb 里没有任何可测件（导不出 primitive / 全部被过滤）→ FAIL NO_EVIDENCE，rc 2
        print("CHAIN FAIL NO_EVIDENCE｜glb 里没有 skin/cloth/hair 网格（prims=%d）" % glb_rep["prims"])
        out = Path(o["out"]); out.parent.mkdir(parents=True, exist_ok=True)
        write_json(out, {"asset": o["asset"], "mode": o["mode"], "joints": o["joints"],
                         "influences": o["influences"], "rows": [], "parts": [], "glb": glb_rep,
                         "classes_present": [], "seam_status": "no_mesh", "limit": o["limit"],
                         "verdict": "FAIL NO_EVIDENCE"}, indent=1)
        return 2

    rest = {m.name: ps._co(m) for m in meshes}
    edges = ps._edges(meshes)
    base = {n: np.linalg.norm(rest[n][e[:, 0]] - rest[n][e[:, 1]], axis=1)
            for n, e in edges.items()}

    groups = {}
    for m in meshes:
        groups.setdefault(ps.klass(m.name), []).append(m.name)
    classes_present = sorted(groups)

    # 跨件边界贴合点（拆件切缝）：真实边界 + 邻域格子配对；静息基线一并记录
    names_all = [m.name for m in meshes]
    seam_setup = None
    seam_status = "not_requested"
    if o["seams"]:
        if len(meshes) < 2:
            seam_status = "single_part"
        else:
            seam_setup = _seam_setup(rest, names_all, o["seam_tol_mm"], meshes)
            seam_status = "ok" if seam_setup else "none"
        print("CHAIN 切缝对 %d（跨件边界贴合点，status=%s）"
              % (len(seam_setup["i0"]) if seam_setup else 0, seam_status))

    def _seam(cur_all):
        if seam_setup is None:
            return {"seam_status": seam_status}
        r = _seam_now(cur_all, seam_setup)
        r["seam_status"] = seam_status
        return r

    rows, part_rows = [], []
    for total in totals:
        for sgn in (+1, -1):
            if o["mode"] == "single":
                requested = ["DEF-spine.002"]
            else:
                requested = (list(dict.fromkeys(b.strip() for b in o["bones"].split(",") if b.strip()))
                             if o["bones"] else SPINE[:o["joints"]])
            applied = [b for b in requested if b in arm.pose.bones]
            missing = [b for b in requested if b not in arm.pose.bones]
            # 总角按实际存在的骨均摊，保持测试总强度不缩水；缺骨本身记为 COVERAGE 失败
            each = (total * sgn / len(applied)) if applied else 0.0
            ps._clear(arm)
            apply_chain(arm, applied, each)
            actual_deg = _applied_strength_deg(arm, applied)
            want_deg = abs(total) if applied else 0.0
            pose_ok = bool(applied) and abs(actual_deg - want_deg) <= max(0.5, want_deg * 0.01)
            cur = {m.name: ps._co(m) for m in meshes}
            if o["parts"]:
                for m in meshes:
                    r = _rows({m.name: rest[m.name]}, {m.name: edges[m.name]},
                              {m.name: base[m.name]}, {m.name: cur[m.name]}, m.name)
                    if r:
                        r.update({"total_deg": total * sgn, "deg_each": round(each, 1),
                                  "class": ps.klass(m.name)})
                        part_rows.append(r)
            cls_rows, measured = [], []
            for cls, names in groups.items():
                r = _rows({n: rest[n] for n in names}, {n: edges[n] for n in names},
                          {n: base[n] for n in names}, {n: cur[n] for n in names}, "*union*")
                if r:
                    r.update({"class": cls, "total_deg": total * sgn,
                              "joints": len(applied), "joints_requested": len(requested),
                              "missing_bones": missing, "deg_each": round(each, 1),
                              "applied_total_deg": round(actual_deg, 2)})
                    cls_rows.append(r)
                    measured.append(cls)
            empty_classes = [c for c in classes_present if c not in measured]
            sm = _seam(np.concatenate([cur[n] for n in names_all]))
            bad = [r for r in cls_rows if r["p999"] > o["limit"]]
            seam_bad = bool(seam_setup) and seam_is_bad(sm, o["seam_mm"])
            reasons = []
            if not cls_rows:
                reasons.append("NO_EVIDENCE")
            elif empty_classes:
                reasons.append("NO_EVIDENCE(" + ",".join(empty_classes) + ")")
            if missing or not applied:
                reasons.append("COVERAGE")
            elif not pose_ok:
                reasons.append("POSE")
            reasons += [r["class"].upper() for r in bad]
            if seam_bad:
                reasons.append("SEAM")
            if o["seams"] and len(meshes) >= 2 and seam_setup is None:
                reasons.append("SEAM_NONE")
            verdict = ("FAIL " + "+".join(sorted(set(reasons)))) if reasons else "PASS"
            if reasons:
                any_fail = True
            for r in cls_rows:
                r.update(sm); r["verdict"] = verdict
                r["pose_ok"] = pose_ok
                r["classes_present"] = classes_present
                r["classes_measured"] = sorted(measured)
                r["empty_classes"] = empty_classes
                rows.append(r)
            w = max(cls_rows, key=lambda r: r["p999"]) if cls_rows else {"p999": 0, "els": 0,
                                                                        "abs_p999_mm": 0,
                                                                        "abs_max_mm": 0,
                                                                        "max_disp_mm": 0,
                                                                        "spike_rate": 0}
            if empty_classes and cls_rows:
                print("CHAIN WARN 未测出有效边的类：%s（计入 NO_EVIDENCE）" % ",".join(empty_classes))
            print("CHAIN %-5s %5.1f° / %d/%d 节，每节 %+.1f°（实测 %.1f°） p999 %.2f（%s）ELS %.3f  "
                  "abs %.1fmm  max %.1fmm  disp %.1fmm  spike %.2f%%%s"
                  % (verdict, total * sgn, len(applied), len(requested), each, actual_deg,
                     w["p999"], w.get("class", "-"),
                     w["els"], w["abs_p999_mm"], w["abs_max_mm"], w["max_disp_mm"],
                     100 * w["spike_rate"],
                     ("  切缝 p99 %.1fmm max %.1fmm 增量 %.1fmm 裂口长 %.1fmm >1mm %d/%d"
                      % (sm["seam_p99_mm"], sm["seam_max_mm"], sm["seam_delta_max_mm"],
                         sm["seam_open_len_mm"], sm["seam_gt1"], sm["seam_n"])
                      if seam_setup else "  切缝 %s" % seam_status)))
            ps._clear(arm)

    if part_rows:
        worst = {}
        for r in part_rows:
            k = r["class"]
            if k not in worst or r["p999"] > worst[k]["p999"]:
                worst[k] = r
        for c, r in sorted(worst.items()):
            print("CHAIN part worst %-6s %-22s p999 %.2f  abs %.1fmm  @%+.0f°（每节 %+.1f°）"
                  % (c, r["part"], r["p999"], r["abs_p999_mm"], r["total_deg"], r["deg_each"]))

    out = Path(o["out"]); out.parent.mkdir(parents=True, exist_ok=True)
    data = {"asset": o["asset"], "mode": o["mode"], "joints": o["joints"],
            "influences": o["influences"], "rows": rows, "glb": glb_rep,
            "classes_present": classes_present, "seam_status": seam_status,
            "parts": part_rows, "limit": o["limit"]}
    write_json(out, data, indent=1)
    print("CHAIN -> %s" % out)
    return 2 if any_fail else 0


if __name__ == "__main__":
    raise SystemExit(main())