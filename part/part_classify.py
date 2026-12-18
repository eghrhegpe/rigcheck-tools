# AI生成
"""part_classify.py — GSD 阶段二：几何候选规则（路径 A 的弱版，只提候选不写结论）

    python3 _rigcheck/part/part_classify.py <manifest.json> [--out candidates.json]
    python3 _rigcheck/part/part_classify.py <candidates.json> --check

三条纪律（docs/904）：
  1. **不许改粒度**：只读 manifest 的 `face_runs` + 原始 OBJ 坐标；语义结论存**独立文件**
     `candidates.json`，`manifest.json` 保持 unknown 初始态（G1 的 SEMANTIC_INITIAL 才能继续生效）。
  2. **方向性语义不下结论**：前后/左右/内外必须视觉或人工（ontology.policy.visual_required）。
     几何只允许出 `waist_band / body_ring / hem_trim / lining / ribbon / torso` 这几类结构候选，
     且置信度 ≤ `max_confidence_geometry_only`（0.55）。
  3. **每条候选必须带证据**：evidence 是读数短句（角覆盖/半径离散/薄厚比/bbox 重合/有向体积符号），
     不是形容词。没有证据就不出候选，宁可全 unknown。

为什么单开一层而不是往 manifest 里塞：manifest 是版本化事实（面归属 + sha），
识别器换三代都只往 candidates 里填；基线不动，回归才有意义。
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "part"))
from proc_io import read_json  # noqa: E402
import part_manifest as PM  # noqa: E402
from rigcheck_util import ensure_utf8_stdio, load_obj_faces, repo_rel  # noqa: E402

ONTOLOGY = Path(__file__).parent.parent / "configs" / "part_ontology.json"
ANG_BINS = 72          # 5° 一格
RING_ANG_COVER = 0.85  # 角覆盖 ≥85% 才叫环状
RING_RAD_CV = 0.30     # 半径离散系数上限（环要「粗细均匀」）
THIN_MAX = 0.15        # 薄件：Y 跨度 / 水平最大跨度
ELONG_MIN = 3.0        # 窄长：水平长边 / 短边
COINCIDENT_MM = 3.0    # bbox 重合容差（内衬候选）
MIN_TRIM_FACES = 60     # 腰带/下摆装饰边的最小规模（防碎片冒充）
MIN_LINING_FACES = 300  # 内衬候选的最小规模（内衬应与主体同量级）


def load_ontology():
    return read_json(ONTOLOGY)


def _runs_faces(runs):
    return PM.decode_runs(runs)


def _shell_geometry(man, obj):
    """按 manifest 的壳分组，从原始 OBJ 取坐标，算每壳的结构读数（不改面归属）。"""
    nv, (xs, ys, zs), faces, _remap, _nq = load_obj_faces(obj)
    gbg = (min(xs), min(ys), min(zs), max(xs), max(ys), max(zs))
    h_total = (gbg[4] - gbg[1]) or 1e-9
    out = []
    for c in man["components"]:
        fis = _runs_faces(c["face_runs"])
        pts = [(xs[v - 1], ys[v - 1], zs[v - 1]) for fi in fis for v in faces[fi]]
        if not pts:
            continue
        x0, y0, z0 = min(p[0] for p in pts), min(p[1] for p in pts), min(p[2] for p in pts)
        x1, y1, z1 = max(p[0] for p in pts), max(p[1] for p in pts), max(p[2] for p in pts)
        cx, cz = (x0 + x1) / 2, (z0 + z1) / 2
        # 环状：绕 Y 轴角覆盖 + 半径离散
        bins = set()
        radii = []
        for x, y, z in pts:
            a = math.atan2(x - cx, z - cz)
            bins.add(int((a + math.pi) / (2 * math.pi) * ANG_BINS) % ANG_BINS)
            radii.append(math.hypot(x - cx, z - cz))
        ang_cover = len(bins) / ANG_BINS
        rm = sum(radii) / len(radii) or 1e-9
        rcv = math.sqrt(sum((r - rm) ** 2 for r in radii) / len(radii)) / rm
        xspan, zspan = x1 - x0, z1 - z0
        hspan = y1 - y0
        horiz_max, horiz_min = max(xspan, zspan), min(xspan, zspan) or 1e-9
        # 有向体积符号：闭合壳可用；开放壳近似为碎面堆，符号不可信 → 记 None
        vol = 0.0
        for fi in fis:
            idx = faces[fi]
            if len(idx) < 3:
                continue
            p0 = (xs[idx[0] - 1], ys[idx[0] - 1], zs[idx[0] - 1])
            for k in range(1, len(idx) - 1):
                p1 = (xs[idx[k] - 1], ys[idx[k] - 1], zs[idx[k] - 1])
                p2 = (xs[idx[k + 1] - 1], ys[idx[k + 1] - 1], zs[idx[k + 1] - 1])
                vol += (p0[0] * (p1[1] * p2[2] - p1[2] * p2[1])
                        - p0[1] * (p1[0] * p2[2] - p1[2] * p2[0])
                        + p0[2] * (p1[0] * p2[1] - p1[1] * p2[0])) / 6.0
        out.append(dict(
            component_id=c["component_id"], faces=len(fis), points=len(pts),
            bbox=[round(x0, 4), round(y0, 4), round(z0, 4), round(x1, 4), round(y1, 4), round(z1, 4)],
            ang_cover=round(ang_cover, 3), radius_cv=round(rcv, 3),
            hspan=round(hspan, 4), xspan=round(xspan, 4), zspan=round(zspan, 4),
            thin=round(hspan / horiz_max, 3), elong=round(horiz_max / horiz_min, 2),
            y_top_ratio=round((y1 - gbg[1]) / h_total, 3),
            y_low_ratio=round((y0 - gbg[1]) / h_total, 3),
            signed_vol=round(vol, 6),
        ))
    return out, dict(model_bbox=list(map(lambda v: round(v, 4), gbg)), height=round(h_total, 4))


def classify(man, obj, onto=None, manifest_path=None):
    onto = onto or load_ontology()
    geo, model = _shell_geometry(man, obj)
    max_conf = onto["policy"]["max_confidence_geometry_only"]
    allowed = set(onto["policy"]["geometry_may_name"])
    total_faces = man["asset"]["source_face_count"] or 1
    cands = {}

    def put(g, semantic, conf, evidence, role="primary"):
        if semantic not in allowed:
            raise AssertionError(f"{semantic} 属于 visual_required，几何层不许出候选")
        conf = min(round(conf, 2), max_conf)
        cands[g["component_id"]] = dict(semantic=semantic, confidence=conf,
                                         role=role, evidence=evidence, features=g)

    biggest = max(geo, key=lambda g: g["faces"])
    for g in geo:
        share = g["faces"] / total_faces
        is_ring = g["ang_cover"] >= RING_ANG_COVER and g["radius_cv"] <= RING_RAD_CV

        # 1) 腰带/腰头：环状 + 贴顶 + 薄（本批 22 套 0 命中——和服 obi 多为大件，不够薄）
        if is_ring and g["thin"] <= THIN_MAX and g["y_top_ratio"] >= 0.85 and g["faces"] >= MIN_TRIM_FACES:
            put(g, "waist_band", 0.45, ["ring(ang_cov=%.2f,cv=%.2f)" % (g["ang_cover"], g["radius_cv"]),
                                        "at_top(y_top=%.2f)" % g["y_top_ratio"], "thin(%.2f)" % g["thin"]])
            continue
        # 2) 下摆装饰边：环状 + 贴底 + 薄（本批 0 命中；下摆本体属于 visual_required 的 hem，不在此列）
        if is_ring and g["thin"] <= THIN_MAX and g["y_low_ratio"] <= 0.15 and g["faces"] >= MIN_TRIM_FACES:
            put(g, "hem_trim", 0.40, ["ring(ang_cov=%.2f,cv=%.2f)" % (g["ang_cover"], g["radius_cv"]),
                                      "at_bottom(y0=%.2f)" % g["y_low_ratio"], "thin(%.2f)" % g["thin"]], "decor")
            continue
        # 3) 主体：最大壳（≥10% 面）。环状整段 vs 非环状躯干，只到这一级
        if g is biggest and share >= 0.10:
            sem = "body_ring" if is_ring else "torso"
            put(g, sem, 0.45 if is_ring else 0.35,
                ["largest_shell(%.1f%% faces)" % (share * 100),
                 "ring(ang_cov=%.2f,cv=%.2f)" % (g["ang_cover"], g["radius_cv"])])
            continue
        # 4) 环状大段（非最大但 ≥5% 面）：分层裙/长衫的其余整段
        if is_ring and share >= 0.05:
            put(g, "body_ring", 0.40, ["ring(ang_cov=%.2f,cv=%.2f)" % (g["ang_cover"], g["radius_cv"]),
                                       "segment(%.1f%% faces)" % (share * 100)])
            continue
        # 注意：**没有 ribbon 规则**。2026-12-14 首次跑出的 41 条「飘带」全是 ≤30 面的碎片与
        # 横向平板（莲 shell_0010/0011：hspan 34mm、zspan 228mm），属噪声冒充语义，规则已删。
        # 真飘带要 hspan ≥0.15 倍身高且水平截面 ≤10% 长边，本批 22 套零命中——宁可 unknown。

    # 5) 内衬：两壳 bbox 三轴重合 ≤3mm + 其中一枚有向体积为负（法线朝内）
    for i, a in enumerate(geo):
        for b in geo[i + 1:]:
            dx = max(abs(a["bbox"][0] - b["bbox"][0]), abs(a["bbox"][3] - b["bbox"][3]))
            dz = max(abs(a["bbox"][2] - b["bbox"][2]), abs(a["bbox"][5] - b["bbox"][5]))
            dy = max(abs(a["bbox"][1] - b["bbox"][1]), abs(a["bbox"][4] - b["bbox"][4]))
            if max(dx, dz, dy) <= COINCIDENT_MM / 1000 and min(a["faces"], b["faces"]) >= MIN_LINING_FACES:
                inner = b if b["signed_vol"] < a["signed_vol"] else a
                if inner["signed_vol"] < 0:
                    put(inner, "lining", 0.40, ["bbox_coincident(≤%.1fmm)" % COINCIDENT_MM,
                                                "signed_vol<0(%.4f)" % inner["signed_vol"]], "lining")
                    break

    unknown = [g["component_id"] for g in geo if g["component_id"] not in cands]
    return {
        "schema_version": 1,
        "generator": "part_classify.py",
        "method": "geometry_only",
        "based_on": {"manifest": manifest_path or None,
                     "source_sha256": man["asset"]["source_sha256"],
                     "weld_tolerance_mm": man["asset"]["weld_tolerance_mm"]},
        "model": model,
        "candidates": [{"component_id": k, **v} for k, v in sorted(cands.items())],
        "unresolved": unknown,
        "coverage": {"components": len(geo), "candidates": len(cands),
                     "unresolved": len(unknown),
                     "candidate_face_share": round(sum(v["features"]["faces"] for v in cands.values()) / total_faces, 3)},
        "note": "候选即假设：前后/左右/内外一律留 unknown，等视觉或人工确认；本文件不是结论。",
    }


def check_candidates(c, man=None) -> list:
    """G2：候选层自身的一致性（不判语义对错，只判结构合法）。"""
    probs = []
    onto = load_ontology()
    parts = onto["parts"]
    allowed = set(onto["policy"]["geometry_may_name"])
    ids = {x["component_id"] for x in (man or {}).get("components", [])}
    seen = set()
    for cand in c.get("candidates", []):
        cid = cand.get("component_id")
        if man is not None and cid not in ids:
            probs.append(("UNKNOWN_COMPONENT", f"{cid} 不在 manifest 组件表里"))
        if cid in seen:
            probs.append(("DOUBLE_LABEL", f"{cid} 被标了两次"))
        seen.add(cid)
        sem = cand.get("semantic")
        if sem not in parts:
            probs.append(("NOT_IN_ONTOLOGY", f"{cid}: {sem} 不在词典"))
        if sem not in allowed:
            probs.append(("VISUAL_REQUIRED", f"{cid}: {sem} 属于 visual_required，几何层不许出"))
        conf = cand.get("confidence")
        if not isinstance(conf, (int, float)) or not (0 <= conf <= onto["policy"]["max_confidence_geometry_only"]):
            probs.append(("CONFIDENCE", f"{cid}: confidence={conf} 越界（上限 {onto['policy']['max_confidence_geometry_only']}）"))
        if not cand.get("evidence"):
            probs.append(("NO_EVIDENCE", f"{cid}: 无证据的候选等同于猜"))
    cov = c.get("coverage") or {}
    if cov.get("components") != cov.get("candidates", 0) + cov.get("unresolved", 0):
        probs.append(("COVERAGE", "components ≠ candidates + unresolved"))
    if man is not None:
        if c.get("based_on", {}).get("source_sha256") != man["asset"]["source_sha256"]:
            probs.append(("STALE", "candidates 绑的 sha 与 manifest 不一致"))
        if len(seen) + len(c.get("unresolved") or []) != len(man["components"]):
            probs.append(("COMPLETENESS", f"候选 {len(seen)} + 未决 {len(c.get('unresolved') or [])} ≠ {len(man['components'])} 壳"))
    return probs


def main(argv=None) -> int:
    ensure_utf8_stdio()
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    path = argv[0]
    if "--check" in argv:
        c = json.loads(Path(path).read_text(encoding="utf-8"))
        man = None
        if len(argv) > 1 and not argv[1].startswith("--"):
            man = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
        probs = check_candidates(c, man)
        if probs:
            print(f"[G2 FAIL] {len(probs)} 项")
            for code, msg in probs:
                print(f"   - {code}: {msg}")
            return 1
        print(f"[G2 PASS] 候选 {c['coverage']['candidates']} / 未决 {c['coverage']['unresolved']} / "
              f"覆盖 {c['coverage']['candidate_face_share'] * 100:.1f}% 面")
        return 0
    man = json.loads(Path(path).read_text(encoding="utf-8"))
    if PM.check_manifest(man):
        print("[G1 FAIL] manifest 本身过不了，拒绝在其上做分类")
        return 2
    obj = str(Path.cwd() / man["asset"]["source_path"])
    c = classify(man, obj, manifest_path=path)
    txt = json.dumps(c, ensure_ascii=False, indent=1, sort_keys=True)
    if "--out" in argv:
        out = argv[argv.index("--out") + 1]
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(txt + "\n", encoding="utf-8")
        print(f"[G2 {'PASS' if not check_candidates(c, man) else 'FAIL'}] "
              f"候选 {c['coverage']['candidates']} / 未决 {c['coverage']['unresolved']} / "
              f"覆盖 {c['coverage']['candidate_face_share'] * 100:.1f}% 面 → {out}")
    else:
        print(txt)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
