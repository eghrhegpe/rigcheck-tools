# -*- coding: utf-8 -*-
"""quad_orient.py — 有向 scaled Jacobian 基线（3A：只修测量，不动门禁，只读，纯 Python）

## 它回答什么

`quadq` 的 `sj` 用四边形**自己的 Newell 法向**当参考，面一折叠，参考跟着翻 → 负值消失。
本工具用 `core.quad_oriented`（参考方向取自**该面之外**的角点法向）重算同一批四边面，并把
两套读数并排：旧的叫 `scaled_jacobian_legacy`（`quadq.sj_min`，欠计），新的叫
`scaled_jacobian_oriented`。**旧值不覆盖、不重写**。

## 输出怎么读（4 个数一起看）

| 字段 | 含义 | 陷阱 |
|---|---|---|
| `legacy_flipped_quads` | 旧口径 sj<0 的面数 | 欠计（参考自指） |
| `oriented_negative_quads` | 新口径下有负采样点的面数 | 变大是**修好**的迹象，不是资产变差 |
| `newly_negative` | 新抓、旧口径没抓到的面（按面号列） | 要逐面看落在哪：折叠带 / 接缝 / 部件边界 |
| `reference_invalid_faces` / `_quads` | 参考方向不可信的面（按原因分；两套面口径都出） | **不是通过**；`1`=邻面不足 `2`=法向相消 `3`=碰非流形边 |

`verdict` 恒为 `MEASURED_ONLY`——3A 不产生验收结论（3B 才谈 `INVERTED_FACE` 门禁）。

## 用法

    python _rigcheck/quad_orient.py <x.obj|y.glb> [...] [--json out.json] [--top 12]

退出码：0 跑通；2 参数错/文件不存在。
"""
from __future__ import annotations

import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (_HERE, os.path.join(_HERE, "part"), os.path.join(_HERE, "core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

DETECTOR_ID = "L2-02b_ORIENTED_JACOBIAN"
REVISION = "qo_v1"


def _load(path):
    from part import part_peek
    import numpy as np

    if path.lower().endswith(".glb"):
        nv, (xs, ys, zs), faces = part_peek.load_glb_mesh(path)
        V = np.column_stack([xs, ys, zs]).astype(float)
        faces = [list(f) for f in faces]                    # GLB 已是 0-based
    else:
        nv, coords, faces = part_peek.load_obj(path)
        V = (np.column_stack(coords) if isinstance(coords, tuple) else np.asarray(coords)).astype(float)
        faces = [[int(i) - 1 for i in f] for f in faces]    # OBJ 1-based → 0-based
    return V, faces


def analyze_file(path, top=12):
    import numpy as np
    from core import quad_oriented as QO
    from core import quadq
    from rigcheck_util import sha256_of

    V, faces = _load(path)
    r = QO.analyze(V, faces)

    qid = np.asarray(r["quad_face_ids"], dtype=np.int64)
    dl = np.asarray(r["double_layer"])[qid] if qid.size else np.zeros(0, dtype=bool)
    Q = np.asarray([faces[i] for i in qid], dtype=np.int64) if qid.size else np.zeros((0, 4), np.int64)
    legacy = quadq.quad_fields(V, Q)["sj_min"] if qid.size else np.zeros(0)
    legacy_neg = legacy < 0
    new_neg = np.asarray(r["negative_samples_per_quad"]) > 0

    # 契约口径（3A-v2）：9 点内点 + 面积加权；5 点只作历史对照
    nar = np.asarray(r["neg_area_ratio_g9"], dtype=float)
    nar5 = np.asarray(r["neg_area_ratio_p5"], dtype=float)
    trust = np.asarray(r["reference_valid"])[qid] if qid.size else np.zeros(0, dtype=bool)
    anti = np.asarray(r["corner_antiparallel"])[qid] if qid.size else np.zeros(0, dtype=np.int64)
    k_hist = {int(k): int((anti == k).sum()) for k in range(5)}
    # 原因 4/5 是「全部面」口径（analyze 的循环覆盖三角面），k_hist 只数四边面。
    # 两者不同分母，差额正好是三角面里 k=2 / k∈{1,3} 的张数（本资产 108–295 / 374–448）；
    # 因此另给一份四边面口径，报告里引用时说明用的是哪一套。
    rr = np.asarray(r["reference_reason"])
    reason4_q = int((rr[qid] == 4).sum()) if qid.size else 0
    reason5_q = int((rr[qid] == 5).sum()) if qid.size else 0
    # 双层面（薄片正反两层在接缝焊死）的参考方向本身是偏的：单列，不混进倒置统计
    inverted_quads = int(np.nansum((nar >= 0.5) & ~dl))
    partial = int(np.nansum((nar > 0.05) & (nar < 0.5) & ~dl))
    inverted_on_double_layer = int(np.nansum((nar >= 0.5) & dl))
    only_new = qid[new_neg & ~legacy_neg]
    only_old = qid[legacy_neg & ~new_neg]
    both = qid[new_neg & legacy_neg]

    # 落点画像：是否碰到开口边（接缝/部件边界的代理）+ 高度十分位
    boundary_faces = set()
    edge_count = {}
    for fi, f in enumerate(faces):
        k = len(f)
        for i in range(k):
            a, b = f[i], f[(i + 1) % k]
            key = (a, b) if a < b else (b, a)
            edge_count[key] = edge_count.get(key, 0) + 1
    for fi, f in enumerate(faces):
        k = len(f)
        for i in range(k):
            a, b = f[i], f[(i + 1) % k]
            if edge_count[(a, b) if a < b else (b, a)] == 1:
                boundary_faces.add(fi)
                break

    ys = V[:, 1] if V.size else np.zeros(0)
    lo, hi = (float(ys.min()), float(ys.max())) if ys.size else (0.0, 1.0)
    span = (hi - lo) or 1.0

    def _prof(ids):
        ids = np.asarray(ids, dtype=np.int64)
        if not ids.size:
            return {"count": 0, "on_open_boundary": 0, "height_deciles": [0] * 10}
        cent = np.array([V[faces[i]].mean(axis=0) for i in ids])
        h = np.clip((cent[:, 1] - lo) / span, 0, 0.999999)
        hist = np.histogram(h, bins=10, range=(0, 1))[0].tolist()
        return {"count": int(ids.size),
                "on_open_boundary": int(sum(1 for i in ids if int(i) in boundary_faces)),
                "height_deciles": hist}

    pop = r["sample_population"]
    neg_samples = int(r["negative_samples_per_quad"].sum())
    # 面口径分清：*_quads 只数四边面；*_faces 数全部面（含三角）。两套分母不同，不可相减。
    rr = np.asarray(r["reference_reason"])
    rq = rr[qid] if qid.size else np.zeros(0, dtype=np.int64)
    n_reason = {k: int((rr == k).sum()) for k in range(1, 6)}
    n_reason_q = {k: int((rq == k).sum()) for k in range(1, 6)}
    meas = {
        "schema": "quad-orient/2",
        "field_scope": {"*_quads": "只数四边面", "*_faces": "全部面（含三角）",
                        "*_count": "计数，不分面型"},
        "face_count": int(len(faces)),
        "quad_count": int(len(qid)),
        "samples": int(pop.size),
        "measurement_contract": r["measurement_contract"],
        "scaled_jacobian_oriented_p1_area_weighted": (round(float(r["sample_p1_g9_area_weighted"]), 4)
                                                      if r["sample_p1_g9_area_weighted"] is not None else None),
        "scaled_jacobian_oriented_p1_p5": round(float(r["sample_p1"]), 4) if r["sample_p1"] is not None else None,
        "negative_samples_total": neg_samples,
        "oriented_negative_quads": int(new_neg.sum()),
        "oriented_inverted_quads_area_ge50pct": inverted_quads,
        "oriented_partial_5to50pct": partial,
        "neg_area_ratio_p50": (round(float(np.nanpercentile(nar, 50)), 4) if np.isfinite(nar).any() else None),
        "inverted_quads_by_legacy_p5": int(np.nansum((nar5 >= 0.5) & ~dl)),
        "corner_antiparallel_hist_quads": k_hist,
        "inversion_candidates_k4_quads": int(np.nansum(np.asarray(r["inversion_candidate"])[qid] & ~dl)),
        "reference_trusted_quads": int(trust.sum()),
        "reason1_no_neighbour_faces": n_reason[1],
        "reason2_cancelled_faces": n_reason[2],
        "reason3_nonmanifold_faces": n_reason[3],
        "reason4_crosses_fold_faces": n_reason[4],
        "reason5_mixed_faces": n_reason[5],
        "reason1_no_neighbour_quads": n_reason_q[1],
        "reason2_cancelled_quads": n_reason_q[2],
        "reason3_nonmanifold_quads": n_reason_q[3],
        "reason4_crosses_fold_quads": n_reason_q[4],
        "reason5_mixed_quads": n_reason_q[5],
        "reference_invalid_faces": int((rr > 0).sum()),
        "reference_invalid_quads": int((rq > 0).sum()),
        # 不变量：四边面口径下 可信 + 不可用 == 四边面总数（reason==0 ⟺ k∈{0,4} 对四边面成立）
        "quad_partition_ok": bool(int(trust.sum()) + int((rq > 0).sum()) == int(len(qid))),
        "double_layer_quads": int(dl.sum()),
        "inverted_on_double_layer_quads": inverted_on_double_layer,
        "legacy_flipped_quads": int(legacy_neg.sum()),
        "legacy_sj_min_p1": round(float(np.percentile(legacy, 1)), 4) if legacy.size else None,
        "winding_flipped_faces": int(r["winding_flipped_faces"]),
        "orientation_conflicts_faces": int(r["orientation_conflicts"]),
        "component_count": int(r["components"]),
        "closed_component_count": int(sum(1 for v in r["component_closed"].values() if v)),
        "inverted_component_count": int(sum(1 for v in r["component_inverted"].values() if v is True)),
    }
    cmp_ = {
        "both": int(both.size), "newly_negative": int(only_new.size),
        "only_legacy": int(only_old.size),
        "newly_negative_ids": [int(x) for x in only_new[:200]],
        "only_legacy_ids": [int(x) for x in only_old[:200]],
        "newly_negative_profile": _prof(only_new),
    }
    worst = []
    order = np.argsort(np.asarray(r["sj_min"], dtype=float))
    for j in order[:max(0, int(top))]:
        if np.isnan(r["sj_min"][j]):
            continue
        fi = int(qid[j])
        worst.append({"face": fi, "sj_min": round(float(r["sj_min"][j]), 4),
                      "neg_samples": int(r["negative_samples_per_quad"][j]),
                      "legacy_sj_min": round(float(legacy[j]), 4),
                      "y": round(float(V[faces[fi]].mean(axis=0)[1]), 3)})

    return {"detector_id": DETECTOR_ID, "revision": REVISION,
            "file": os.path.abspath(path), "src_sha16": sha256_of(path, short=16),
            "status": "ok" if meas["quad_count"] else "NO_QUADS",
            "verdict": "MEASURED_ONLY" if meas["quad_count"] else "UNVERIFIED",
            "measurements": meas, "compare": cmp_, "evidence": {"worst": worst},
            "note": ("3A-v2 测量契约 %s：读数用 3×3 内点 + 面积加权；参考方向按四角一致性分级"
                     "（k=0 一致 / k=4 倒置候选 / k=1,2,3 一律 UNVERIFIED，原因 4=跨折缝、5=局部不一致）；"
                     "5 点口径只作历史对照，不退回 Newell" % r["measurement_contract"])}


def parse_argv(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    pos, kv = [], {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--"):
            k = a[2:]
            if "=" in k:
                k, v = k.split("=", 1)
            elif i + 1 < len(argv) and not argv[i + 1].startswith("--"):
                v = argv[i + 1]
                i += 1
            else:
                v = "1"
            kv[k.replace("-", "_")] = v
        else:
            pos.append(a)
        i += 1
    return pos, kv


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio

    ensure_utf8_stdio()
    pos, kv = parse_argv(argv)
    if not pos:
        print(__doc__.strip().splitlines()[0])
        print("用法：python _rigcheck/quad_orient.py <x.obj|y.glb> [...] [--json out.json] [--top 12]")
        return 2
    miss = [p for p in pos if not os.path.exists(p)]
    if miss:
        print("quad_orient: 找不到 %s" % "、".join(miss))
        return 2

    results = []
    for p in pos:
        r = analyze_file(p, top=int(kv.get("top", 12)))
        results.append(r)
        m, c = r["measurements"], r["compare"]
        print("QO %-30s %s | 四边 %d | sj_p1 %s（5 点 %s，旧口径 %s）| 负采样面 新 %d / 旧 %d | 新抓 %d | 仅旧有 %d"
              % (os.path.basename(p), r["verdict"], m["quad_count"],
                 m["scaled_jacobian_oriented_p1_area_weighted"], m["scaled_jacobian_oriented_p1_p5"],
                 m["legacy_sj_min_p1"],
                 m["oriented_negative_quads"], m["legacy_flipped_quads"],
                 c["newly_negative"], c["only_legacy"]))
        print("        契约口径（9 点）：整片翻 %d 张 / 5–50%% %d 张 / p50 %s ｜ 5 点历史：整片翻 %d 张"
              % (m["oriented_inverted_quads_area_ge50pct"], m["oriented_partial_5to50pct"],
                 m["neg_area_ratio_p50"], m["inverted_quads_by_legacy_p5"]))
        print("        k 分布_四边面（0/1/2/3/4）%s ｜ k=4 倒置候选 %d 张 ｜ 参考可信 %d / %d 四边面"
              % (m["corner_antiparallel_hist_quads"], m["inversion_candidates_k4_quads"],
                 m["reference_trusted_quads"], m["quad_count"]))
        print("        参考不可用 %d 面（含三角；四边面口径 %d）"
              "：邻面不足 %d / 相消 %d / 非流形边 %d / 跨折缝 %d（四边 %d）/ 局部不一致 %d（四边 %d）"
              % (m["reference_invalid_faces"], m["reference_invalid_quads"],
                 m["reason1_no_neighbour_faces"], m["reason2_cancelled_faces"],
                 m["reason3_nonmanifold_faces"], m["reason4_crosses_fold_faces"],
                 m["reason4_crosses_fold_quads"], m["reason5_mixed_faces"],
                 m["reason5_mixed_quads"]))
        print("        绕向修正 %d 面 ｜ 朝向冲突 %d 面 ｜ 组件 %d（闭合 %d，反向 %d）"
              % (m["winding_flipped_faces"], m["orientation_conflicts_faces"],
                 m["component_count"], m["closed_component_count"], m["inverted_component_count"]))
        prof = c["newly_negative_profile"]
        if prof["count"]:
            print("        新抓落点：碰开口边 %d/%d，高度十分位 %s"
                  % (prof["on_open_boundary"], prof["count"], prof["height_deciles"]))
        for w in r["evidence"]["worst"][:5]:
            print("        面 %-6d sj_min %8.3f（旧 %8.3f）负采样 %d y=%.2f"
                  % (w["face"], w["sj_min"], w["legacy_sj_min"], w["neg_samples"], w["y"]))

    if kv.get("json"):
        out = os.path.abspath(kv["json"])
        os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
        payload = results[0] if len(results) == 1 else {"detector_id": DETECTOR_ID,
                                                        "revision": REVISION, "results": results}
        with open(out, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        print("    → %s" % out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())