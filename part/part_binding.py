# AI生成
"""part_binding.py — G4 硬门禁：绑定计划必须能反查到「已确认 region + 原始面」

    python3 _rigcheck/part/part_binding.py <plan.json> --reconciled r.json [--manifest m.json]

为什么（docs/909 §五）：
  G4 的输入不是 mesh，是**已确认的语义**。只要计划里有一条对不上 confirmed region、
  或面集与 region 不完全相等、或资产 sha 变了，绑定就会把权重挂到错误的面上，
  而这种错误在渲染里只表现为「某块衣服跟着错的骨头动」，极难反查。
  所以 G4 读计划之前先过这里：逐条反查 + 覆盖统计（不能只查「没有 unknown」）。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "part"))
import part_manifest as PM  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

ROLES = {"deform", "cloth_sim", "rigid_attach", "none"}


def _faces_of(item):
    """计划的 source_faces 允许两种写法：展开的 [0,1,2] 或 runs [[a,b],...]（同 reconciled）。"""
    fs = item.get("source_faces") or []
    if fs and isinstance(fs[0], (list, tuple)):
        return set(PM.decode_runs(fs))
    return set(fs)


def _status(r):
    rv = r.get("review") or {}
    if rv.get("status"):
        return rv["status"]
    return (r.get("evidence") or {}).get("review_status") or "draft"


def validate_binding_plan(plan, rec, man=None) -> list:
    """返回 [(code, msg)]，空表 = 可进 G4。"""
    probs = []
    regions = {r.get("region_id"): r for r in rec.get("regions", [])}
    asset_sha = rec.get("manifest_sha256")
    if man is not None and man.get("asset", {}).get("source_sha256") != asset_sha:
        probs.append(("PROVENANCE", "plan 用的 reconciled 不属于当前 manifest（sha 不同）"))
    items = plan.get("items") or []
    if not items:
        probs.append(("EMPTY_PLAN", "计划里没有任何绑定条目"))
    seen_faces = {}
    for it in items:
        rid = it.get("region_id")
        r = regions.get(rid)
        if r is None:
            probs.append(("UNKNOWN_REGION", f"{rid}: 不在 reconciled"))
            continue
        st = _status(r)
        if st != "confirmed":
            probs.append(("NOT_CONFIRMED", f"{rid}: 状态 {st}，只有 confirmed 可进 G4"))
        if it.get("source_sha256") != asset_sha:
            probs.append(("PROVENANCE", f"{rid}: item sha 与 reconciled 不符"))
        want = set(PM.decode_runs(r.get("source_faces") or []))
        got = _faces_of(it)
        if got != want:
            probs.append(("FACE_MISMATCH",
                          f"{rid}: item 面集与 region 不等（缺 {len(want - got)} / 多 {len(got - want)}）"))
        role = it.get("binding_role")
        if role not in ROLES:
            probs.append(("BINDING_ROLE", f"{rid}: binding_role={role} 不在 {sorted(ROLES)}"))
        if r.get("semantic") == "unknown":
            probs.append(("UNKNOWN_BOUND", f"{rid}: unknown 语义不得进入绑定计划"))
        for f in got:
            if f in seen_faces and seen_faces[f] != rid:
                probs.append(("DUPLICATE_FACE", f"面 {f} 同时出现在 {seen_faces[f]} 与 {rid}"))
            seen_faces[f] = rid
    return probs


def coverage(plan, rec) -> dict:
    """G4 要看清「整件衣服有多少面有了明确处理」，不是只看有没有 unknown。"""
    items = {i.get("region_id"): i for i in (plan.get("items") or [])}
    out = {"confirmed_bound": 0, "confirmed_none": 0, "unconfirmed": 0,
           "faces_confirmed_bound": 0, "faces_confirmed_none": 0, "faces_unconfirmed": 0}
    for r in rec.get("regions", []):
        rid = r.get("region_id")
        n = int(r.get("face_count") or 0)
        if _status(r) != "confirmed":
            out["unconfirmed"] += n if r.get("semantic") != "unknown" else 0
            out["faces_unconfirmed"] += n if r.get("semantic") != "unknown" else 0
            continue
        it = items.get(rid)
        role = (it or {}).get("binding_role")
        if role and role != "none":
            out["confirmed_bound"] += 1
            out["faces_confirmed_bound"] += n
        elif role == "none":
            out["confirmed_none"] += 1
            out["faces_confirmed_none"] += n
    total = sum(int(r.get("face_count") or 0) for r in rec.get("regions", []))
    out["faces_total"] = total
    out["treated_rate"] = round((out["faces_confirmed_bound"] + out["faces_confirmed_none"]) / total, 4) if total else 0.0
    out["unknown_faces"] = sum(int(r.get("face_count") or 0) for r in rec.get("regions", [])
                               if r.get("semantic") == "unknown")
    return out


def gate_text(plan, rec, man=None) -> str:
    probs = validate_binding_plan(plan, rec, man)
    cov = coverage(plan, rec)
    if probs:
        return "\n".join([f"[G4 BLOCKED] {len(probs)} 项"] + [f"   - {c}: {m}" for c, m in probs[:10]]
                         + [f"   coverage: {cov}"])
    return f"[G4 PASS] 条目 {len(plan.get('items') or [])} · coverage {cov}"


def main(argv=None) -> int:
    ensure_utf8_stdio()
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    plan = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    rec = json.loads(Path(argv[argv.index("--reconciled") + 1]).read_text(encoding="utf-8"))
    man = None
    if "--manifest" in argv:
        man = json.loads(Path(argv[argv.index("--manifest") + 1]).read_text(encoding="utf-8"))
    print(gate_text(plan, rec, man))
    return 0 if not validate_binding_plan(plan, rec, man) else 1


if __name__ == "__main__":
    raise SystemExit(main())