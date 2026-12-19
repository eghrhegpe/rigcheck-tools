# -*- coding: utf-8 -*-
"""orient_components.py — 3B 证据融合层：绕向连通块 + 双层面 + Jacobian 辅助，只报不判

## 为什么是「融合层」而不是第四个判据

现在有三条独立测量线，它们回答的是不同问题，不能加成同一个「异常面数」：

| 线 | 测什么 | 单源 |
|---|---|---|
| 拓扑绕向 | 面与邻域的绕向关系 | `orient_audit.face_codes`（唯一分类源，公开契约） |
| 双层面 / 贴回 | 几何上的自贴合与薄片两层 | `core/quad_oriented.py`（`double_layer`） |
| 参数化质量 | 面内局部 Jacobian | `core/quad_oriented.py`（契约口径 g9，只做辅助） |

本工具**不重写**上面任何一条：绕向分类调用 `face_codes()`（公开契约，返回体带 `orient_rev`），
双层面与 k 分级调用 `quad_oriented.analyze`。它只做三件在单源工具里做不到的事：

1. 把「面」升级成「连通块」：`orientation_component_report`（T20 的闭合性/非流形/镜像配对）；
2. 在同一块上交叉三种证据，**不相加**，逐项列出各自说了什么（含互相矛盾的情形）；
3. 给 `--flip-probe`：把候选块翻面写到副本，比较翻面前后的读数（T21）。

## 纪律

- `verdict` 恒为 `MEASURED_ONLY`。块大不等于错——开放片没有天然内外方向。
- 开放子壳 / 碰非流形边的块，`confidence` 压到 `low`，不出「整块反绕」措辞。
- OBJ 没有 `vn` 通道：法线是下游（Blender）按绕向算出来的，所以「翻面」必然改变法线，
  那是操作 b，不是操作 a 的副作用——T21 表里单列，不许混算。

## 用法

    python _rigcheck/orient_components.py x.obj [--json out.json] [--flip-probe outdir] [--blocks 3]
"""
from __future__ import annotations

import json
import os
import sys
from collections import defaultdict

import numpy as np

_HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from proc_io import write_json  # noqa: E402

from tools.geometry import orient_audit as OA             # noqa: E402  唯一拓扑分类源
from core import quad_oriented as QO           # noqa: E402  双层面 / k 分级 / jacobian

BANDS = ((0.00, 0.06, "鞋"), (0.06, 0.22, "小腿"), (0.22, 0.38, "膝"),
         (0.38, 0.50, "大腿"), (0.50, 0.58, "胯腰"), (0.58, 0.66, "腹"),
         (0.66, 0.74, "胸"), (0.74, 0.80, "肩颈"), (0.80, 1.00, "头发饰"))


def _band(h):
    for lo, hi, name in BANDS:
        if lo <= h < hi:
            return name
    return "头饰"


def _area(V, f):
    P = V[f]
    if len(f) < 3:
        return 0.0
    s = 0.0
    for i in range(1, len(f) - 1):
        s += 0.5 * float(np.linalg.norm(np.cross(P[i] - P[0], P[i + 1] - P[0])))
    return s


def _block_of(codes, F, code="I"):
    """把同类别面按「共享流形边」并成连通块 → {块号: [面号]}。"""
    em = defaultdict(list)
    for fi, f in enumerate(F):
        k = len(f)
        for i in range(k):
            a, b = f[i], f[(i + 1) % k]
            em[(min(a, b), max(a, b))].append(fi)
    want = {fi for fi, c in enumerate(codes) if c == code}
    seen, out = set(), []
    for s in want:
        if s in seen:
            continue
        stack, mem = [s], []
        seen.add(s)
        while stack:
            fi = stack.pop()
            mem.append(fi)
            f = F[fi]
            k = len(f)
            for i in range(k):
                a, b = f[i], f[(i + 1) % k]
                for g in em[(min(a, b), max(a, b))]:
                    if g in want and g not in seen:
                        seen.add(g)
                        stack.append(g)
        out.append(sorted(mem))
    out.sort(key=len, reverse=True)
    return out, em


def report(path, blocks=3):
    subs = OA.face_codes(path)
    codes = subs["face_codes"]
    V, F, _ = OA.load_obj(path)
    V = np.asarray(V, dtype=float)
    r = QO.analyze(V, F)
    qid = np.asarray(r["quad_face_ids"])
    qpos = {int(fi): j for j, fi in enumerate(qid)}
    anti = np.asarray(r["corner_antiparallel"])
    dl = np.asarray(r["double_layer"])
    nar9 = np.asarray(r["neg_area_ratio_g9"])

    hi = float(V[:, 1].max() - V[:, 1].min()) or 1.0
    lo = float(V[:, 1].min())

    inv_blocks, em = _block_of(codes, F, "I")
    junc_blocks, _ = _block_of(codes, F, "J")

    recs = []
    for bi, mem in enumerate(inv_blocks):
        pts = np.concatenate([V[F[fi]] for fi in mem])
        bbox = [[round(float(x), 4) for x in pts.min(0)], [round(float(x), 4) for x in pts.max(0)]]
        cent = [round(float(x), 4) for x in pts.mean(0)]
        h = (cent[1] - lo) / hi
        free = sum(1 for fi in mem for e in [(F[fi][i], F[fi][(i + 1) % len(F[fi])])
                                             for i in range(len(F[fi]))]
                   if len(em[(min(e), max(e))]) == 1)
        nm = sum(1 for fi in mem for i in range(len(F[fi]))
                 if len(em[(min(F[fi][i], F[fi][(i + 1) % len(F[fi])]),
                             max(F[fi][i], F[fi][(i + 1) % len(F[fi])]))]) > 2)
        # 块内「四角参考不一致」的**四边面**数（k∈{1,2,3}：局部不一致/跨折缝/多数反向）。
        # 三角面 anti=-1 不计 → 口径是 quads 不是 faces，键名必须带 _quads。
        kbad = sum(1 for fi in mem if int(anti[fi]) in (1, 2, 3))
        recs.append({
            "component_id": bi, "face_count": len(mem),
            "area_mm2": round(sum(_area(V, F[fi]) for fi in mem) * 1e6, 2),
            "bbox": bbox, "centroid": cent,
            "spatial_region": "%s（y %.2f）" % (_band(h), h),
            "winding_consistency": 1.0,
            "reference_conflict_quads": kbad,
            "double_layer_overlap": int(sum(1 for fi in mem if dl[fi])),
            "uv_island_overlap": None,
            "uv_note": "OBJ 无 vt 通道，UV 岛边界对不上",
            "closed_subshell": free == 0,
            "open_shell": free > 0,
            "touch_nonmanifold": nm > 0,
            "confidence": ("high" if free == 0 and nm == 0 else
                           "medium" if free == 0 else "low"),
            "faces": mem if len(mem) <= 400 else mem[:400],
            "verdict": "MEASURED_ONLY",
        })

    # 镜像配对（T22）：z 反向 + 体积/面数相近
    for a in recs:
        best, bestscore = None, 1e9
        za = a["centroid"][2]
        for b in recs:
            if b is a:
                continue
            if abs(b["centroid"][2] + za) > max(0.02, 0.25 * abs(za) + 0.005):
                continue
            if abs(b["centroid"][1] - a["centroid"][1]) > 0.03:
                continue
            ratio = a["face_count"] / max(b["face_count"], 1)
            if not (0.6 <= ratio <= 1.67):
                continue
            score = abs(ratio - 1.0)
            if score < bestscore:
                best, bestscore = b["component_id"], score
        a["mirror_partner"] = best

    return {
        "file": os.path.abspath(path),
        "topology_source": "orient_audit.face_codes",
        "orient_rev": subs["orient_rev"],
        "measurement_contract": r["measurement_contract"],
        "readouts": {
            "classes": subs["classes"],
            "coverage_ratio": subs["coverage_ratio"],
            # 口径是 faces（orient_audit 的传播冲突面集合，全模）；与块内的 _quads 不是同一个量
            "reference_conflict_faces": subs["reference_conflict_faces"],
            "shell_inside_out_count": subs["shell_inside_out_count"],
            "inverted_blocks": len(inv_blocks),
            "inverted_blocks_ge10": sum(1 for b in inv_blocks if len(b) >= 10),
            "junction_blocks": len(junc_blocks),
            "junction_faces": int(sum(1 for c in codes if c == "J")),
            "double_layer_faces": int(dl.sum()),
            "jacobian_folded_quads": subs["jacobian"]["folded_quads"],
            "jacobian_min_det": subs["jacobian"]["min_det"],
        },
        "components": recs[:blocks],
        "verdict": "MEASURED_ONLY",
    }


# ---------------------------------------------------------------- T21 翻面探针

def flip_probe(path, outdir, comp_ids, rep):
    """把指定块的面**只反转绕序**写副本，比较翻面前后的读数。

    三种操作严格分开：a=只反绕（本函数做的）；b=重算法线（OBJ 无 vn，下游必然发生）；
    c=改几何/拓扑（不做，所以拓扑指纹必须逐位相同）。
    """
    V, F, _ = OA.load_obj(path)
    V = np.asarray(V, dtype=float)
    codes = OA.face_codes(path)["face_codes"]
    blocks, _ = _block_of(codes, F, "I")
    picked = []
    for cid in comp_ids:
        if 0 <= cid < len(blocks):
            picked.extend(blocks[cid])
    if not picked:
        return None

    base = report(path, blocks=99)["readouts"]
    r0 = QO.analyze(V, F)
    qid = np.asarray(r0["quad_face_ids"])
    dl0 = int(np.asarray(r0["double_layer"]).sum())
    neg0 = int(np.nansum(np.asarray(r0["neg_area_ratio_g9"]) > 0))

    F2 = [list(f) for f in F]
    for fi in picked:
        F2[fi] = list(reversed(F2[fi]))
    name = os.path.basename(path).rsplit(".", 1)[0]
    out = os.path.join(outdir, "%s_flip%s.obj" % (name, "-".join(str(c) for c in comp_ids)))
    os.makedirs(outdir, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write("# flip probe: 只反转绕序，顶点/面数/坐标不动\n")
        for p in V:
            f.write("v %.6f %.6f %.6f\n" % (p[0], p[1], p[2]))
        for face in F2:
            f.write("f " + " ".join(str(i + 1) for i in face) + "\n")

    subs2 = OA.face_codes(out)
    r1 = QO.analyze(V, F2)
    neg1 = int(np.nansum(np.asarray(r1["neg_area_ratio_g9"]) > 0))
    dl1 = int(np.asarray(r1["double_layer"]).sum())

    def fingerprint(V, F):
        em = defaultdict(int)
        for f in F:
            k = len(f)
            for i in range(k):
                a, b = f[i], f[(i + 1) % k]
                em[(min(a, b), max(a, b))] += 1
        verts = len({i for f in F for i in f})
        return {"verts": verts, "faces": len(F), "edges": len(em),
                "euler": verts - len(em) + len(F),
                "nm_edges": sum(1 for v in em.values() if v > 2),
                "boundary_edges": sum(1 for v in em.values() if v == 1)}

    def backface(V, F):
        """面积加权 |dot(面法向, 面心−壳心)| 的符号占比——翻面最直接的下游可见量。"""
        c = V.mean(0)
        num = den = 0.0
        for f in F:
            P = V[f]
            n = np.cross(P[1] - P[0], P[2] - P[0])
            a = 0.5 * float(np.linalg.norm(n))
            if a <= 0:
                continue
            n = n / np.linalg.norm(n)
            d = float(np.dot(n, P.mean(0) - c))
            num += a * (1.0 if d >= 0 else -1.0)
            den += a
        return round(num / den, 4) if den else None

    return {
        "flipped_components": comp_ids, "flipped_faces": len(picked),
        "copy": os.path.abspath(out),
        "a_winding_only": {
            "topology_fingerprint_before": fingerprint(V, F),
            "topology_fingerprint_after": fingerprint(V, F2),
            "topology_unchanged": fingerprint(V, F) == fingerprint(V, F2),
            "backface_proxy_before": backface(V, F),
            "backface_proxy_after": backface(V, F2),
        },
        "b_normals": {"obj_has_vn": False,
                      "note": "OBJ 无 vn，法线由下游按绕向计算；翻面后法线必变，属操作 b，不是 a 的副作用"},
        "c_geometry": {"changed": False, "note": "顶点坐标与面数未改"},
        "orientation_classes_before": base["classes"],
        "orientation_classes_after": subs2["classes"],
        "inverted_blocks_before": base["inverted_blocks"],
        "inverted_blocks_after": subs2["inverted_block_count"],
        "shell_inside_out_before": base["shell_inside_out_count"],
        "shell_inside_out_after": subs2["shell_inside_out_count"],
        "jacobian_negative_quads_before": neg0,
        "jacobian_negative_quads_after": neg1,
        "double_layer_before": dl0,
        "double_layer_after": dl1,
        "verdict": "MEASURED_ONLY",
    }


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    argv = list(sys.argv[1:] if argv is None else argv)
    pos, kv, i = [], {}, 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--"):
            k = a[2:]
            v = "1"
            if "=" in k:
                k, v = k.split("=", 1)
            elif i + 1 < len(argv) and not argv[i + 1].startswith("--"):
                v = argv[i + 1]
                i += 1
            kv[k.replace("-", "_")] = v
        else:
            pos.append(a)
        i += 1
    if not pos:
        print(__doc__.strip().splitlines()[0])
        return 2

    out = []
    for p in pos:
        rep = report(p, blocks=int(kv.get("blocks", 3)))
        rd = rep["readouts"]
        print("OC %-30s %s | 面 %d | 分类 V/I/J/U %d/%d/%d/%d | 绕向块 %d（≥10 面 %d）"
              % (os.path.basename(p), rep["verdict"], rd["classes"]["ORIENTED_VALID"] +
                 rd["classes"]["INVERTED_FACE"] + rd["classes"]["FLIP_AT_JUNCTION"] +
                 rd["classes"]["FLIP_UNRESOLVED"],
                 rd["classes"]["ORIENTED_VALID"], rd["classes"]["INVERTED_FACE"],
                 rd["classes"]["FLIP_AT_JUNCTION"], rd["classes"]["FLIP_UNRESOLVED"],
                 rd["inverted_blocks"], rd["inverted_blocks_ge10"]))
        for c in rep["components"]:
            print("   #%d %5d 面 %9.1f mm² %-12s 闭合 %-5s 碰非流形 %-5s 置信 %-6s 镜像 %s 参考冲突(四边) %d 双层面 %d"
                  % (c["component_id"], c["face_count"], c["area_mm2"], c["spatial_region"],
                     c["closed_subshell"], c["touch_nonmanifold"], c["confidence"],
                     c["mirror_partner"], c["reference_conflict_quads"], c["double_layer_overlap"]))
        out.append(rep)
        if kv.get("flip_probe"):
            ids = [int(x) for x in kv.get("flip_components", "0").split(",")]
            fp = flip_probe(p, kv["flip_probe"], ids, rep)
            if fp:
                print("   T21 翻面 %d 面 → 拓扑不变 %s | 反向面 %d → %d | 背向代理 %s → %s"
                      % (fp["flipped_faces"], fp["a_winding_only"]["topology_unchanged"],
                         fp["orientation_classes_before"]["INVERTED_FACE"],
                         fp["orientation_classes_after"]["INVERTED_FACE"],
                         fp["a_winding_only"]["backface_proxy_before"],
                         fp["a_winding_only"]["backface_proxy_after"]))
                out[-1]["flip_probe"] = fp

    if kv.get("json"):
        o = os.path.abspath(kv["json"])
        os.makedirs(os.path.dirname(o) or ".", exist_ok=True)
        payload = out[0] if len(out) == 1 else {"results": out}
        write_json(o, payload, indent=1)
        print("    → %s" % o)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())