# AI生成
"""part_region.py — G3：语义区域（region）层与人工裁决合并

    python3 _rigcheck/part/part_region.py <manifest.json> --overrides o.json [--candidates c.json] [--out r.json]
    python3 _rigcheck/part/part_region.py <reconciled.json> --manifest m.json --check

为什么必须多一层 region（docs/905）：
  实测已经否掉「壳 = 语义」：蕾娜整件 1 个壳却有五个语义区（前后片、裙摆…）；
  百可花 119 个壳里又有大量壳属于同一个「裙身」。所以关系是**多对多**，
  唯一的公共锚点是**原始面索引**——壳按焊接连通划分，region 按语义划分，
  两者只用 `face → 面集` 对应，谁也不当谁的身份。

三条硬约束：
  1. region 只由人工/视觉裁决产生；几何候选只作为该 region 的**证据**附上，不参与决定。
  2. 一个面只能被一个 region 认领；层级用 `parent` 表达，不允许重复认领。
  3. 未认领的面必须落进 `region_unknown`——UNKNOWN 是合法状态，漏面是违规。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "part"))
import part_manifest as PM  # noqa: E402
import part_classify as PC  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

#: G3.1 状态机（docs/909）：三态不够用——审核中、待拆、待并、被接替都必须能被表达，
#: 否则审核者只能「把错的直接改成另一个语义」，历史被覆盖。
REVIEW_STATUS = {"draft", "in_review", "confirmed", "rejected",
                 "needs_split", "needs_merge", "superseded"}
METHODS = {"manual", "visual", "geometry_demo", "migrated"}

#: v1 → v2 迁移（docs/912）：只补 layer=unknown，绝不按 semantic 反推 garment。
REGION_SCHEMA_VERSION = 2


def ontology_layers(onto=None) -> set:
    onto = onto or PC.load_ontology()
    return set(onto.get("layers") or ["unknown"])


def ontology_semantics(onto=None) -> set:
    """三个层级的全部合法语义（服装 parts ∪ body/hair/footwear/accessory）。"""
    onto = onto or PC.load_ontology()
    out = set(onto["parts"].keys())
    for _, sems in (onto.get("layer_semantics") or {}).items():
        out |= set(sems)
    return out


def migrate_layers(rec) -> tuple:
    """v1 → v2：补齐 layer 字段，记录迁移痕迹。返回 (rec, migrated_ids)。

    为什么不能按 semantic 推：`front_panel` 在 v1 里默认是服装件，但 v1 从未验证过
    输入对象是不是纯服装。按名字反推 garment 等于把「未验证的前提」写成事实。
    """
    rec["region_schema_version"] = REGION_SCHEMA_VERSION
    migrated = []
    for r in rec.get("regions", []):
        if "layer" not in r:
            r["layer"] = "unknown"
            r["layer_migrated_from"] = "absent"
            migrated.append(r.get("region_id"))
    for h in rec.get("history") or []:
        if "layer" not in h:
            h["layer"] = "unknown"
            h["layer_migrated_from"] = "absent"
    rec.setdefault("schema_migrations", []).append(
        {"to": REGION_SCHEMA_VERSION, "rule": "缺失 layer → unknown；不推断 garment",
         "regions": migrated})
    return rec, migrated


def _source_changed(man) -> bool:
    """源文件还在就比真哈希（不是只比 manifest 自己写的字段——那永远相等）。"""
    src = (man.get("asset") or {}).get("source_path")
    if not src:
        return False
    p = Path(src)
    if not p.exists():
        return False
    return PM.sha256_of(p) != man["asset"]["source_sha256"]


def _runs(faces):
    return PM.encode_runs(faces)


def face_to_shell(man):
    m = {}
    for c in man["components"]:
        for f in PM.decode_runs(c["face_runs"]):
            m[f] = c["component_id"]
    return m


def reconcile(man, overrides, cands=None, strict=True):
    """人工标注 → region 列表；几何候选只做证据。返回 (reconciled, problems)。"""
    probs = []
    if _source_changed(man):
        probs.append(("PROVENANCE", "源 OBJ 已改动（sha 不符）：旧标注不得复用，需重建 manifest"))
    if overrides.get("manifest_sha256") != man["asset"]["source_sha256"]:
        probs.append(("PROVENANCE", "overrides 绑的 manifest_sha256 与当前 manifest 不一致（旧标注不得复用）"))
    if overrides.get("asset_sha256") and overrides["asset_sha256"] != man["asset"]["source_sha256"]:
        probs.append(("PROVENANCE", "overrides.asset_sha256 与 manifest 不一致"))
    total = man["asset"]["source_face_count"] or 0
    f2s = face_to_shell(man)
    claimed, regions = {}, []
    cand_by_shell = {}
    if cands:
        for c in cands.get("candidates", []):
            cand_by_shell[c["component_id"]] = c

    for ann in overrides.get("annotations", []):
        rid = ann.get("region_id")
        faces = PM.decode_runs(ann.get("source_faces") or [])
        for f in faces:
            if f < 0 or f >= total:
                probs.append(("FACE_RANGE", f"{rid}: 面 {f} 越界（总数 {total}）"))
            if f in claimed:
                probs.append(("CONFLICT", f"面 {f} 同时被 {claimed[f]} 与 {rid} 认领"))
            claimed[f] = rid
        shells = sorted({f2s[f] for f in faces if f in f2s})
        ev = dict(ann.get("evidence") or {})
        method = ev.get("method")
        status = ev.get("review_status")
        if method not in METHODS:
            probs.append(("EVIDENCE", f"{rid}: evidence.method={method} 不在 {sorted(METHODS)}"))
        if status not in REVIEW_STATUS:
            probs.append(("EVIDENCE", f"{rid}: evidence.review_status={status} 不在 {sorted(REVIEW_STATUS)}"))
        if not faces:
            probs.append(("EMPTY_REGION", f"{rid}: 面集为空"))
        # 几何候选只当证据：该 region 覆盖到的壳上有候选就记下来
        cand_ev = [{"component_id": s, "semantic": cand_by_shell[s]["semantic"],
                    "confidence": cand_by_shell[s]["confidence"]}
                   for s in shells if s in cand_by_shell]
        regions.append(dict(
            region_id=rid, source_faces=ann.get("source_faces"), face_count=len(faces),
            semantic=ann.get("semantic"), layer=ann.get("layer") or "unknown",
            parent=ann.get("parent"),
            confidence=ann.get("confidence"), binding_role=ann.get("binding_role", "unknown"),
            shells=shells, shell_count=len(shells),
            evidence=ev, geometry_candidates=cand_ev,
        ))

    unknown = [f for f in range(total) if f not in claimed]
    if unknown:
        regions.append(dict(
            region_id="region_unknown", source_faces=_runs(unknown), face_count=len(unknown),
            semantic="unknown", parent=None, confidence=0.0, binding_role="unknown",
            shells=sorted({f2s[f] for f in unknown if f in f2s}),
            shell_count=len({f2s[f] for f in unknown if f in f2s}),
            evidence={"method": "auto", "review_status": "draft",
                      "reviewer_note": "reconcile 自动兜底：未被任何 region 认领的面"},
            geometry_candidates=[],
        ))

    conf = [r for r in regions if r["semantic"] != "unknown" and r["evidence"].get("review_status") == "confirmed"]
    draft = [r for r in regions if r["evidence"].get("review_status") != "confirmed"]
    unknown_faces = sum(r["face_count"] for r in regions if r["semantic"] == "unknown")
    rec = {
        "schema_version": 1,
        "generator": "part_region.py",
        "manifest_sha256": man["asset"]["source_sha256"],
        "candidates_sha256": (cands or {}).get("based_on", {}).get("source_sha256"),
        "regions": regions,
        "metrics": {
            "face_coverage": round(sum(r["face_count"] for r in regions) / total, 4) if total else 0.0,
            "unknown_rate": round(unknown_faces / total, 4) if total else 0.0,
            "conflict_rate": round(len([p for p in probs if p[0] == "CONFLICT"]) / total, 6),
            "shells_total": len(man["components"]),
            "regions_total": len(regions),
            "regions_confirmed": len(conf),
            "regions_draft": len(draft),
            "semantic_precision": None,
            "note": "semantic_precision 需金标子集才有意义，本阶段不填；未知率高不等于差，错标比 unknown 更糟",
        },
        "shell_region_map": _shell_region_map(regions),
        "problems": [{"code": c, "message": m} for c, m in probs],
    }
    if strict and probs:
        pass    # problems 已经进了 rec，调用方用 check_reconciled 判 rc
    return rec


def _shell_region_map(regions):
    """壳 → 命中的 region 列表（多对多，派生视图，不是身份）。"""
    m = {}
    for r in regions:
        for s in r["shells"]:
            m.setdefault(s, []).append(r["region_id"])
    return {k: sorted(v) for k, v in sorted(m.items())}


def check_reconciled(rec, man, cands=None) -> list:
    """G3 契约。返回 [(code, msg)]，空表 = PASS。"""
    probs = []
    onto = PC.load_ontology()
    parts = onto["parts"]
    roles = set(onto["binding_roles"])
    layers = ontology_layers(onto)
    layer_sems = onto.get("layer_semantics") or {}
    garment_sems = set(layer_sems.get("garment") or [])
    total = man["asset"]["source_face_count"] or 0
    f2s = face_to_shell(man)
    if rec.get("schema_version") != 1:
        probs.append(("SCHEMA", "schema_version != 1"))
    if _source_changed(man):
        probs.append(("PROVENANCE", "源 OBJ 已改动（sha 不符）：reconciled 不得再绑当前资产"))
    if rec.get("manifest_sha256") != man["asset"]["source_sha256"]:
        probs.append(("PROVENANCE", "reconciled 绑的 manifest_sha256 与当前 manifest 不一致"))
    if cands is not None and rec.get("candidates_sha256") != cands.get("based_on", {}).get("source_sha256"):
        probs.append(("PROVENANCE", "reconciled 绑的 candidates sha 与 candidates 不一致"))
    seen, ids = {}, set()
    for h in rec.get("history") or []:
        st = (h.get("review") or {}).get("status")
        if st not in ("rejected", "superseded"):
            probs.append(("HISTORY", f"{h.get('region_id')}: history 里的状态只能是 rejected/superseded，实为 {st}"))
        if not h.get("source_faces"):
            probs.append(("HISTORY", f"{h.get('region_id')}: history 条目缺原面集（历史必须可复核）"))
    for r in rec.get("regions", []):
        rid = r.get("region_id")
        if rid in ids:
            probs.append(("DUPLICATE_REGION", f"{rid} 重复"))
        ids.add(rid)
        faces = PM.decode_runs(r.get("source_faces") or [])
        if not faces:
            probs.append(("EMPTY_REGION", f"{rid} 面集为空"))
        for f in faces:
            if not (0 <= f < total):
                probs.append(("FACE_RANGE", f"{rid}: 面 {f} 越界（总数 {total}）"))
            elif f in seen:
                probs.append(("DUPLICATE_FACE", f"面 {f} 被 {seen[f]} 与 {rid} 同时认领"))
            else:
                seen[f] = rid
        if r.get("face_count") != len(faces):
            probs.append(("COUNT", f"{rid}: face_count={r.get('face_count')} ≠ {len(faces)}"))
        sem = r.get("semantic")
        if sem not in parts and sem not in ontology_semantics(onto):
            probs.append(("ONTOLOGY", f"{rid}: {sem} 不在词典"))
        # LAYER_SEMANTIC_COMPATIBILITY（docs/912）：层与部件必须同类，且 unknown 层不得 confirmed
        lay = r.get("layer")
        if isinstance(lay, (list, tuple, set)):
            probs.append(("LAYER_SEMANTIC_COMPATIBILITY", f"{rid}: layer 只能是单值，不能是 {type(lay).__name__}"))
        elif lay is None:
            probs.append(("LAYER_SEMANTIC_COMPATIBILITY", f"{rid}: 缺 layer（v1 文件未迁移？）"))
        elif lay not in layers:
            probs.append(("LAYER_SEMANTIC_COMPATIBILITY", f"{rid}: layer={lay} 不在 {sorted(layers)}"))
        else:
            # 兼容性只对「要签字/已签字」的 region 硬判：draft 允许暂挂（layer=unknown + 旧语义），
            # 但它永远进不了 confirmed —— 这条正是 docs/912 的约束。
            st = ((r.get("review") or {}).get("status")
                  or (r.get("evidence") or {}).get("review_status") or "draft")
            if st == "confirmed":
                allowed = set(layer_sems.get(lay) or []) | {"unknown"}
                if sem not in allowed:
                    probs.append(("LAYER_SEMANTIC_COMPATIBILITY",
                                  f"{rid}: layer={lay} 不允许语义 {sem}（允许 {sorted(allowed)}）"))
                if lay == "unknown":
                    probs.append(("LAYER_SEMANTIC_COMPATIBILITY", f"{rid}: layer=unknown 不得 confirmed"))
        if r.get("binding_role") not in roles:
            probs.append(("BINDING_ROLE", f"{rid}: binding_role={r.get('binding_role')} 不在 {sorted(roles)}"))
        if r.get("parent") and r["parent"] not in ids and r["parent"] != "region_unknown":
            # parent 必须存在（允许指向随后出现的 region，所以只记告警式错误）
            later = [x.get("region_id") for x in rec.get("regions", [])]
            if r["parent"] not in later:
                probs.append(("PARENT", f"{rid}: parent={r['parent']} 不存在"))
        shells = sorted({f2s[f] for f in faces if f in f2s})
        if shells != (r.get("shells") or []):
            probs.append(("SHELL_LINK", f"{rid}: shells 派生不一致（记 {r.get('shells')}，实为 {shells}）"))
        if sem != "unknown":
            ev = r.get("evidence") or {}
            if ev.get("review_status") == "rejected":
                probs.append(("REVIEW", f"{rid}: 已 rejected 的语义不得再挂非 unknown"))
            if not ev.get("method"):
                probs.append(("EVIDENCE", f"{rid}: 缺 evidence.method"))
    missing = [f for f in range(total) if f not in seen]
    if missing:
        probs.append(("COVERAGE", f"未归属面 {len(missing)}（前 5 {missing[:5]}）"))
    cov = (rec.get("metrics") or {}).get("face_coverage")
    if cov != 1.0 and total:
        probs.append(("COVERAGE", f"metrics.face_coverage={cov} ≠ 1.0"))
    if len(seen) != total:
        probs.append(("COVERAGE", f"已归属 {len(seen)} ≠ 总数 {total}"))
    return probs


def g3_report(rec, man, cands=None, label="") -> str:
    probs = check_reconciled(rec, man, cands)
    m = rec.get("metrics") or {}
    if not probs:
        return (f"[G3 PASS] {label} region {m.get('regions_total')}（confirmed {m.get('regions_confirmed')} / "
                f"draft {m.get('regions_draft')}）/ 面覆盖 {m.get('face_coverage') * 100:.1f}% / "
                f"unknown {m.get('unknown_rate') * 100:.1f}% / 冲突 0")
    lines = [f"[G3 FAIL] {label}{len(probs)} 项"] + [f"   - {c}: {msg}" for c, msg in probs]
    return "\n".join(lines)


def main(argv=None) -> int:
    ensure_utf8_stdio()
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    path = argv[0]
    if "--check" in argv:
        rec = json.loads(Path(path).read_text(encoding="utf-8"))
        man = json.loads(Path(argv[argv.index("--manifest") + 1]).read_text(encoding="utf-8"))
        cands = None
        if "--candidates" in argv:
            cands = json.loads(Path(argv[argv.index("--candidates") + 1]).read_text(encoding="utf-8"))
        print(g3_report(rec, man, cands, label=path))
        return 0 if not check_reconciled(rec, man, cands) else 1
    man = json.loads(Path(path).read_text(encoding="utf-8"))
    if PM.check_manifest(man):
        print("[G1 FAIL] manifest 过不了，拒绝在其上做语义合并")
        return 2
    ov = json.loads(Path(argv[argv.index("--overrides") + 1]).read_text(encoding="utf-8"))
    cands = None
    if "--candidates" in argv:
        cands = json.loads(Path(argv[argv.index("--candidates") + 1]).read_text(encoding="utf-8"))
    rec = reconcile(man, ov, cands)
    if "--out" in argv:
        out = argv[argv.index("--out") + 1]
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(json.dumps(rec, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(g3_report(rec, man, cands, label=path))
    return 0 if not check_reconciled(rec, man, cands) else 1


if __name__ == "__main__":
    raise SystemExit(main())
