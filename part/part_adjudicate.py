# AI生成
"""part_adjudicate.py — G3.1 人工语义裁决：状态机 + 版本化落地（绝不覆盖历史）

    # 看某套资产还有什么待判
    python3 _rigcheck/part/part_adjudicate.py <reconciled.json> --queue
    # 把一次人工裁决应用到 reconciled，产出下一版（旧版进 history，旧文件不动）
    python3 _rigcheck/part/part_adjudicate.py <reconciled.json> --decision d.json \
        --manifest m.json --out r_v2.json --history-dir <dir>

为什么要单独一层（docs/909）：
  905 的 G3 只认 `draft / confirmed / rejected` 三态，表达力不够——审核者发现一条 region 错了，
  常见动作是「直接把它改成另一个语义」，于是原来的判断被覆盖，事后没人能证明「曾经标过什么」。
  这里把两件事分开：
    * 状态机负责「这条 region 现在算什么」（draft/in_review/confirmed/rejected/needs_split/needs_merge/superseded）；
    * 版本化负责「它曾经算什么」（旧 region 连同旧面集整条进 history，新语义只能拿新 id）。
  铁律：confirmed 必须留审核人/时间/资产 sha/视图证据；rejected 必须留原因；superseded 必须指向接替者；
        任何写入都产出新文件，已存在的 reconciled 只读。
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "part"))
import part_classify as PC  # noqa: E402
import part_manifest as PM  # noqa: E402
import part_region as PR  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

#: 允许的状态迁移。起点 → 可去往。
TRANSITIONS = {
    "draft": {"in_review", "confirmed", "rejected", "needs_split", "needs_merge"},   # 允许人工直接确认/直接判拆，但证据一条不能少
    "in_review": {"confirmed", "rejected", "needs_split", "needs_merge"},
    "needs_split": {"draft"},
    "needs_merge": {"draft"},
    "rejected": set(),          # 只能靠新 region 重开，旧 id 不得复活
    "confirmed": {"superseded"},
    "superseded": set(),
}

#: rejected 必须给原因，且原因要在这张封闭表里（避免「原因：其它」变成免检通道）
REJECT_REASONS = {
    "INVALID_GEOMETRIC_SPLIT",   # 分区依据是人为几何面（如 z=0 对切），不是语义
    "MISLABELED_SEMANTIC",       # 名字与覆盖物不符（如把头发+裙摆叫 body_ring）
    "WRONG_SHELL_SCOPE",         # 壳范围取错（漏壳/多壳）
    "STALE_PROVENANCE",          # 绑定的是一个已失效的旧版本
    "OTHER",                     # 必须配 note 写清
}

#: needs_split / needs_merge 也必须给原因码（docs/912：跨层不是「拆一下」而是对象层判错）
SPLIT_REASONS = {
    "CROSS_LAYER_REGION",   # 一条 region 同时盖住 body 与 garment（或 hair/footwear）
    "MIXED_STRUCTURE",      # 结构上不连续、被强行聚成一块
    "SIZE_TOO_LARGE",       # 粒度太粗，无法支撑单向绑定
    "OTHER",
}

#: 进 G4 也读不到的角色（confirmed 且 none 才是「明确不绑」）
ROLES = {"deform", "cloth_sim", "rigid_attach", "none", "unknown"}


def status_of(region) -> str:
    """状态只认 review.status；旧文件用 evidence.review_status，读时兼容、写时统一。"""
    rv = region.get("review") or {}
    if rv.get("status"):
        return rv["status"]
    return (region.get("evidence") or {}).get("review_status") or "draft"


def review_problems(region, asset_sha) -> list:
    """单项 region 的审核证据是否够格（不看迁移合法性，迁移由 apply 判）。"""
    rid = region.get("region_id")
    st = status_of(region)
    rv = region.get("review") or {}
    probs = []
    if st not in PR.REVIEW_STATUS:
        return [(rid, "REVIEW_STATE", f"{rid}: 状态 {st} 不在 {sorted(PR.REVIEW_STATUS)}")]
    if st == "confirmed":
        for f in ("reviewer", "at", "source_sha256"):
            if not rv.get(f):
                probs.append((rid, "REVIEW_EVIDENCE", f"{rid}: confirmed 缺 review.{f}"))
        if rv.get("source_sha256") and rv["source_sha256"] != asset_sha:
            probs.append((rid, "REVIEW_EVIDENCE", f"{rid}: confirmed 绑的 sha 与当前资产不符"))
        if not rv.get("views"):
            probs.append((rid, "REVIEW_EVIDENCE", f"{rid}: confirmed 缺视图证据（review.views 空）"))
    if st == "rejected":
        if rv.get("reason") not in REJECT_REASONS:
            probs.append((rid, "REJECTED_REASON", f"{rid}: rejected 原因 {rv.get('reason')} 不在封闭表"))
        if rv.get("reason") == "OTHER" and not rv.get("note"):
            probs.append((rid, "REJECTED_REASON", f"{rid}: reason=OTHER 必须写 note"))
        for f in ("reviewer", "at"):
            if not rv.get(f):
                probs.append((rid, "REVIEW_EVIDENCE", f"{rid}: rejected 缺 review.{f}"))
    if st == "superseded" and not rv.get("superseded_by"):
        probs.append((rid, "SUPERSEDED_LINK", f"{rid}: superseded 未指向接替者"))
    if st in ("needs_split", "needs_merge"):
        if not rv.get("note"):
            probs.append((rid, "REVIEW_EVIDENCE", f"{rid}: {st} 必须写 note 说明要拆/并什么"))
        if rv.get("reason") not in SPLIT_REASONS:
            probs.append((rid, "SPLIT_REASON", f"{rid}: {st} 原因 {rv.get('reason')} 不在封闭表"))

    # LAYER_SEMANTIC_COMPATIBILITY（docs/912）：层是对象层，部件是部件，两者必须同类
    onto = PC.load_ontology()
    layers = set(onto.get("layers") or ["unknown"])
    lay = region.get("layer")
    if isinstance(lay, (list, tuple, set)):
        probs.append((rid, "LAYER_SEMANTIC_COMPATIBILITY", f"{rid}: layer 必须是单值"))
    elif lay is None:
        probs.append((rid, "LAYER_SEMANTIC_COMPATIBILITY", f"{rid}: 缺 layer（未迁移）"))
    elif lay not in layers:
        probs.append((rid, "LAYER_SEMANTIC_COMPATIBILITY", f"{rid}: layer={lay} 不在 {sorted(layers)}"))
    elif st == "confirmed":
        allowed = set((onto.get("layer_semantics") or {}).get(lay) or []) | {"unknown"}
        sem = region.get("semantic")
        if sem not in allowed:
            probs.append((rid, "LAYER_SEMANTIC_COMPATIBILITY",
                          f"{rid}: layer={lay} 不允许语义 {sem}"))
        if lay == "unknown":
            probs.append((rid, "LAYER_SEMANTIC_COMPATIBILITY", f"{rid}: layer=unknown 不得 confirmed"))
    if st != "confirmed" and region.get("binding_role") not in (None, "unknown"):
        probs.append((rid, "PREMATURE_BINDING", f"{rid}: 未 confirmed 却已给 binding_role={region.get('binding_role')}"))
    return probs


def _sha_of_text(t: str) -> str:
    return hashlib.sha256(t.encode("utf-8")).hexdigest()


def _unknown_region(faces, f2s):
    shells = sorted({f2s[f] for f in faces if f in f2s})
    return {
        "region_id": "region_unknown", "source_faces": PM.encode_runs(faces),
        "face_count": len(faces), "semantic": "unknown", "layer": "unknown",
        "parent": None, "confidence": 0.0,
        "binding_role": "unknown", "shells": shells, "shell_count": len(shells),
        "review": {"status": "draft", "note": "未被任何 region 认领的面（自动兜底）"},
        "evidence": {"method": "auto", "review_status": "draft",
                     "reviewer_note": "未被任何 region 认领的面（自动兜底）"},
        "geometry_candidates": [],
    }


def apply_decision(rec, man, decision, history=None) -> tuple:
    """把一条裁决应用到内存里的 rec（就地改），返回 (rec, problems)。

    `rec` 必须是**副本**：调用方负责不碰原文件。
    """
    probs = []
    asset_sha = man["asset"]["source_sha256"]
    total = man["asset"]["source_face_count"] or 0
    f2s = PR.face_to_shell(man)
    rid_map = {r.get("region_id"): r for r in rec.get("regions", [])}
    history = history if history is not None else (rec.setdefault("history", []))

    action = decision.get("action")
    if action == "migrate_schema":
        _, migrated = PR.migrate_layers(rec)
        rec["metrics"] = _metrics(rec.get("regions", []), total, man)
        rec.setdefault("decisions", []).append(dict(decision, migrated=migrated))
        return rec, probs
    if action == "add_region":
        # 从无到有地切出语义区域（蕾娜 v2 全 unknown，重划走这条路）：
        # 只允许从某条既有 region 里「借」面，借不到就是 DECISION 错，绝不凭空造面。
        return _apply_add_region(rec, man, decision, f2s, total, probs)
    ids = decision.get("region_ids") or []
    rv = {k: v for k, v in decision.items()
          if k in ("reviewer", "at", "views", "note", "reason", "superseded_by", "source_sha256")}
    rv.setdefault("source_sha256", asset_sha)
    if not ids and action != "migrate_schema":
        probs.append(("DECISION", f"{action}: region_ids 为空"))
    if decision.get("source_sha256") and decision["source_sha256"] != asset_sha:
        probs.append(("DECISION", f"{action}: 裁决绑的 sha 与当前资产不符（旧裁决不得复用）"))

    for rid in ids:
        r = rid_map.get(rid)
        if r is None:
            probs.append(("DECISION", f"{action}: {rid} 不在本版 reconciled"))
            continue
        cur = status_of(r)
        want = {"confirm_region": "confirmed", "reject_region": "rejected",
                "needs_split": "needs_split", "needs_merge": "needs_merge",
                "supersede": "superseded"}.get(action)
        if want is None:
            probs.append(("DECISION", f"未知 action={action}"))
            continue
        if action == "confirm_region" and "confirmed" not in TRANSITIONS.get(cur, set()):
            probs.append(("TRANSITION", f"{rid}: {cur} → confirmed 不合法"))
            continue
        if action == "reject_region" and "rejected" not in TRANSITIONS.get(cur, set()):
            probs.append(("TRANSITION", f"{rid}: {cur} → rejected 不合法"))
            continue
        if action == "supersede" and "superseded" not in TRANSITIONS.get(cur, set()):
            probs.append(("TRANSITION", f"{rid}: {cur} → superseded 不合法"))
            continue
        if action in ("needs_split", "needs_merge") and want not in TRANSITIONS.get(cur, set()):
            probs.append(("TRANSITION", f"{rid}: {cur} → {want} 不合法"))
            continue

        r["review"] = dict(rv, status=want)
        r.setdefault("evidence", {})["review_status"] = want

        if action == "reject_region":
            # 整条进 history：面集与当时的证据一并留档，之后它的面回到 unknown
            hist = dict(r)
            hist["review"] = dict(rv, status="rejected")
            hist["history_reason"] = "rejected in v%s" % (rec.get("version") or 1)
            history.append(hist)
            rec["regions"] = [x for x in rec["regions"] if x.get("region_id") != rid]
            rid_map.pop(rid, None)
        if action == "supersede":
            rep = decision.get("replacement") or {}
            if not rep.get("semantic") or not rep.get("source_faces"):
                probs.append(("DECISION", f"{rid}: supersede 必须给 replacement(semantic+source_faces)"))
                continue
            new_id = rep.get("region_id") or f"{rid}_v{(rec.get('version') or 1) + 1}"
            nf = PM.decode_runs(rep["source_faces"])
            shells = sorted({f2s[f] for f in nf if f in f2s})
            rec["regions"].append({
                "region_id": new_id, "source_faces": rep["source_faces"], "face_count": len(nf),
                "semantic": rep["semantic"], "parent": rep.get("parent"),
                "confidence": rep.get("confidence"), "binding_role": rep.get("binding_role", "unknown"),
                "shells": shells, "shell_count": len(shells),
                "review": {"status": "draft", "note": f"接替 {rid}（v{rec.get('version')}）"},
                "evidence": {"method": rep.get("method", "manual"), "review_status": "draft"},
                "geometry_candidates": [],
            })
            r["review"]["superseded_by"] = new_id
            hist = dict(r)
            history.append(hist)
            rec["regions"] = [x for x in rec["regions"] if x.get("region_id") != rid]

    # 面集重算：任何被判走的面回到 unknown（兜底桶自身不算「已认领」，否则余面被它自己吃掉）
    rec["regions"] = [x for x in rec["regions"] if x.get("region_id") != "region_unknown"]
    claimed = {}
    for r in rec["regions"]:
        for f in PM.decode_runs(r.get("source_faces") or []):
            claimed[f] = r["region_id"]
    rest = [f for f in range(total) if f not in claimed]
    if rest:                      # 全覆盖时不硬留一个 0 面兜底桶
        rec["regions"].append(_unknown_region(rest, f2s))
    rec["metrics"] = _metrics(rec["regions"], total, man)
    rec["shell_region_map"] = PR._shell_region_map(rec["regions"])
    rec.setdefault("decisions", []).append(dict(decision))
    return rec, probs


def _faces_of_spec(spec):
    """region 面集允许 runs（[[a,b],…]）或展开（[0,1,2]）两种写法。"""
    fs = spec.get("source_faces") or []
    if fs and isinstance(fs[0], (list, tuple)):
        return list(PM.decode_runs(fs))
    return list(fs)


def _apply_add_region(rec, man, decision, f2s, total, probs):
    """add_region：人工从既有 region 里切出新语义区域。

    规则（每条都对应一种会被渲染掩盖的错）：
      · 新 id 不能与现存 region 冲突——重划蕾娜必须用回 region_0001/0002 这类干净 id；
      · 面只能从 from_region（默认 region_unknown）借，借到别人的面一律 DECISION；
      · 语义不得是 unknown（那样等于把兜底桶换个名字）；
      · 想直接 confirmed 就必须带齐 reviewer/at/views/sha，缺一条不加。
    """
    asset_sha = man["asset"]["source_sha256"]
    regions = rec.setdefault("regions", [])
    rid_map = {r.get("region_id"): r for r in regions}
    specs = decision.get("regions") or []
    if not specs:
        probs.append(("DECISION", "add_region: regions 为空"))
        return rec, probs
    added = 0
    for i, spec in enumerate(specs, 1):
        label = spec.get("region_id") or f"#{i}"
        rid = spec.get("region_id")
        if not rid:
            probs.append(("DECISION", f"add_region {label}: 必须给 region_id（新身份要可读）"))
            continue
        if rid in rid_map:
            probs.append(("DECISION", f"add_region {rid}: id 已存在，重划要用新身份"))
            continue
        sem = spec.get("semantic")
        if not sem or sem == "unknown":
            probs.append(("DECISION", f"add_region {rid}: semantic 不得为空或 unknown"))
            continue
        if sem not in PC.load_ontology()["parts"]:
            probs.append(("DECISION", f"add_region {rid}: semantic={sem} 不在词典"))
            continue
        faces = _faces_of_spec(spec)
        if not faces:
            probs.append(("DECISION", f"add_region {rid}: source_faces 为空"))
            continue
        bad = [f for f in faces if f < 0 or f >= total]
        if bad:
            probs.append(("DECISION", f"add_region {rid}: {len(bad)} 个面号越界（0..{total - 1}）"))
            continue
        from_rid = spec.get("from_region") or "region_unknown"
        src = rid_map.get(from_rid)
        if src is None:
            probs.append(("DECISION", f"add_region {rid}: from_region={from_rid} 不存在"))
            continue
        src_faces = set(PM.decode_runs(src.get("source_faces") or []))
        stolen = [f for f in faces if f not in src_faces]
        if stolen:
            probs.append(("DECISION", f"add_region {rid}: {len(stolen)} 个面不属于 {from_rid}"))
            continue
        shells = sorted({f2s[f] for f in faces if f in f2s})
        lay = spec.get("layer") or "unknown"
        onto = PC.load_ontology()
        if lay not in set(onto.get("layers") or ["unknown"]):
            probs.append(("DECISION", f"add_region {rid}: layer={lay} 不在层词表"))
            continue
        allowed = set((onto.get("layer_semantics") or {}).get(lay) or []) | {"unknown"}
        if sem not in allowed:
            probs.append(("DECISION", f"add_region {rid}: layer={lay} 不允许语义 {sem}"))
            continue
        new = {
            "region_id": rid, "source_faces": PM.encode_runs(sorted(faces)),
            "face_count": len(faces), "semantic": sem, "layer": lay,
            "parent": spec.get("parent"), "confidence": spec.get("confidence"),
            "binding_role": spec.get("binding_role", "unknown"),
            "shells": shells, "shell_count": len(shells),
            "review": {"status": "draft", "note": spec.get("note") or "人工新切"},
            "evidence": {"method": spec.get("method", "manual"), "review_status": "draft"},
            "geometry_candidates": [],
        }
        if spec.get("confirm"):
            new["review"] = {"status": "confirmed", "reviewer": decision.get("reviewer"),
                             "at": decision.get("at"), "source_sha256": asset_sha,
                             "views": decision.get("views") or [], "note": spec.get("note")}
            new["evidence"]["review_status"] = "confirmed"
            rp = review_problems(new, asset_sha)
            if rp:
                probs.extend([(c, m) for _rid, c, m in rp])   # 统一成 apply 的 (code,msg) 两元组
                continue
        # 从来源区域扣掉这些面（来源自己空了就整体消失，不留 0 面壳）
        remain = sorted(src_faces - set(faces))
        if remain:
            src["source_faces"] = PM.encode_runs(remain)
            src["face_count"] = len(remain)
            sh = sorted({f2s[f] for f in remain if f in f2s})
            src["shells"], src["shell_count"] = sh, len(sh)
        else:
            regions.remove(src)
            rid_map.pop(from_rid, None)
        regions.append(new)
        rid_map[rid] = new
        added += 1
    if added:
        regions[:] = [x for x in regions if x.get("region_id") != "region_unknown"]
        claimed = {f: r["region_id"] for r in regions for f in PM.decode_runs(r.get("source_faces") or [])}
        rest = [f for f in range(total) if f not in claimed]
        if rest:
            regions.append(_unknown_region(rest, f2s))
        rec["metrics"] = _metrics(regions, total, man)
        rec["shell_region_map"] = PR._shell_region_map(regions)
        rec.setdefault("decisions", []).append(dict(decision))
    return rec, probs


def _metrics(regions, total, man):
    known = [r for r in regions if r.get("semantic") != "unknown"]
    unknown_faces = sum(r["face_count"] for r in regions if r.get("semantic") == "unknown")
    return {
        "face_coverage": round(sum(r["face_count"] for r in regions) / total, 4) if total else 0.0,
        "unknown_rate": round(unknown_faces / total, 4) if total else 0.0,
        "conflict_rate": 0.0,
        "shells_total": len(man["components"]),
        "regions_total": len(regions),
        "regions_confirmed": len([r for r in known if status_of(r) == "confirmed"]),
        # draft 口径 = 一切尚未确认的 region（含 region_unknown），否则「1 个 unknown 却 draft 0」会误导
        "regions_draft": len([r for r in regions if status_of(r) != "confirmed"]),
        "regions_unknown": len([r for r in regions if r.get("semantic") == "unknown"]),
        "regions_in_review": len([r for r in regions if status_of(r) == "in_review"]),
        "semantic_precision": None,
        "note": "semantic_precision 只对人工确认的金标子集计算；未知率高不等于差，错标比 unknown 更糟",
    }


def queue_rows(rec) -> list:
    rows = []
    for r in rec.get("regions", []):
        st = status_of(r)
        if st == "confirmed":
            nxt = "已确认 → 可进 G4"
        elif st == "rejected":
            nxt = "已否决 → 需新 region"
        elif st in ("needs_split", "needs_merge"):
            nxt = "待拆" if st == "needs_split" else "待并"
        elif r.get("semantic") == "unknown":
            nxt = "认领或保持 unknown"
        else:
            nxt = "送审（in_review）"
        rows.append((r.get("region_id"), r.get("semantic"), r.get("face_count"), st,
                     len(r.get("shells") or []), nxt))
    return rows


def queue_text(rec, label="") -> str:
    rows = queue_rows(rec)
    w = [max(len(str(x[i])) for x in rows + [("region_id", "semantic", "face", "status", "shells", "next")])
         for i in range(6)]
    head = ("%s  %s  %s  %s  %s  %s" % tuple(
        s.ljust(w[i]) for i, s in enumerate(("region_id", "semantic", "face", "status", "shells", "next"))))
    lines = [f"[G3.1 队列] {label}", head]
    for r in rows:
        lines.append("  ".join(str(r[i]).ljust(w[i]) for i in range(6)))
    return "\n".join(lines)


def main(argv=None) -> int:
    ensure_utf8_stdio()
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    src = Path(argv[0])
    rec = json.loads(src.read_text(encoding="utf-8"))
    if "--queue" in argv:
        print(queue_text(rec, label=str(src)))
        bad = [p for r in rec.get("regions", []) for p in review_problems(r, rec.get("manifest_sha256"))]
        for rid, code, msg in bad:
            print(f"   - {code}: {msg}")
        return 0 if not bad else 1

    dry = "--dry-run" in argv
    need = [f for f in ("--decision", "--manifest") if f not in argv]
    if not dry:
        need += [f for f in ("--out", "--history-dir") if f not in argv]
    if need:
        print("缺少参数：" + " ".join(need))
        return 2
    dec_path = Path(argv[argv.index("--decision") + 1])
    man = json.loads(Path(argv[argv.index("--manifest") + 1]).read_text(encoding="utf-8"))
    out = Path(argv[argv.index("--out") + 1]) if "--out" in argv else None
    hist_dir = Path(argv[argv.index("--history-dir") + 1]) if "--history-dir" in argv else None
    if out is not None and out.exists():
        print(f"[G3.1 拒绝] {out} 已存在：裁决只能新增版本，不得覆盖")
        return 3

    decision = json.loads(dec_path.read_text(encoding="utf-8"))
    new = json.loads(json.dumps(rec))          # 深拷贝，原文件一个字节都不动
    ver = int(rec.get("version") or 1)
    new["version"] = ver + 1
    new["supersedes"] = {"version": ver, "file": src.name,
                         "sha256": _sha_of_text(src.read_text(encoding="utf-8"))}
    history = new.get("history") or []
    new["history"] = history
    new, probs = apply_decision(new, man, decision, history)
    probs += [(r.get("region_id"), c, m) for r in new.get("regions", [])
              for (_, c, m) in review_problems(r, man["asset"]["source_sha256"])]
    probs += [(h.get("region_id"), c, m) for h in new.get("history", [])
              for (_, c, m) in review_problems(h, man["asset"]["source_sha256"])]
    probs += PR.check_reconciled(new, man)
    if probs:
        print(f"[G3.1 FAIL] {len(probs)} 项")
        for p in probs[:12]:
            rid, c, m = p if len(p) == 3 else (None, p[0], p[1])
            print(f"   - {c}: {m}")
        return 1

    if dry:
        print(f"[G3.1 DRY-RUN OK] v{ver} → v{ver + 1} · {decision.get('action')} · "
              f"region {len(new.get('regions', []))}（未知率 {new['metrics'].get('unknown_rate')}）· 未写盘")
        for r in new.get("regions", []):
            print(f"   {r['region_id']:14s} {r['semantic']:12s} {r['face_count']:6d} 面  {status_of(r)}")
        return 0

    hist_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, hist_dir / f"{src.stem}_v{ver}{src.suffix}")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(new, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"[G3.1 PASS] v{ver} → v{ver + 1} · {decision.get('action')} "
          f"{decision.get('region_ids')} · 旧版留档 {hist_dir.name}/{src.stem}_v{ver}{src.suffix}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())