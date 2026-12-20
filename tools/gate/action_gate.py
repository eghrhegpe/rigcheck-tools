"""把蝶形清单里的「建议动作」过一遍拓扑安全守卫，输出「许可动作」。

    python3 _rigcheck/tools/gate/action_gate.py --plan bowtie_repair.json --tree . --json out.json
    python3 _rigcheck/tools/gate/action_gate.py some.obj          # 没有清单时：自己扫蝶形再判

分工（别混）：
    quadq.bowtie_items  → 「这个面是不是蝶形」（几何事实，98.9% 检出）
    core.actiongate     → 「这个面能不能删」（拓扑许可，与检出精度无关）
    本脚本              → 把两者接起来，逐条给出 permitted / final_action / reason

**不修改检测器，也不改写清单**：输出是清单的副本加三列。
"""
from __future__ import annotations
import os as _o, sys as _s
_ROOT = _o.path.dirname(_o.path.dirname(_o.path.dirname(_o.path.abspath(__file__))))
for _p in (_ROOT, _o.path.dirname(_o.path.abspath(__file__))):
    if _p not in _s.path:
        _s.path.insert(0, _p)
from proc_io import read_json  # noqa: E402

import argparse
import os
import sys

from core import actiongate as ag
from core import topo          # noqa: E402



def _obj_vertex_index(tok, n_verts):
    raw = int(tok.split("/")[0])
    if raw > 0:
        return raw - 1
    if raw < 0:                           # OBJ 负索引是相对当前已读顶点数的倒数
        return n_verts + raw
    raise ValueError("OBJ 面使用非法顶点索引 0")


def _read_obj(path):
    V, F, vt = [], [], []
    with open(path, encoding="utf-8", errors="ignore") as fh:
        lines = fh.read().splitlines()
    for line in lines:
        if line.startswith("v "):
            p = line.split()
            V.append((float(p[1]), float(p[2]), float(p[3])))
        elif line.startswith("vt "):
            vt.append(1)
        elif line.startswith("f "):
            F.append([_obj_vertex_index(t, len(V)) for t in line.split()[1:]])
    return V, F, bool(vt)


def gate_plan(plan, root, verbose=True):
    """→ {件: {"items": [...加许可列...], "snapshot": {...}}}"""
    out = {}
    for name, v in plan.items():
        src = os.path.join(root, v["file"])
        if not os.path.exists(src):
            out[name] = {"error": "源件不在盘", "file": v["file"]}
            continue
        V, F, _ = _read_obj(src)
        drops = [it["face"] for it in v["items"] if 0 <= it["face"] < len(F)]
        focus = {x for d in drops for x in F[d]} if drops else None
        snap = ag.snapshot(len(V), F, focus_verts=focus)
        # 件级一次判：水密件整件不得自动删（删哪一面都开洞，这条必须件级）
        base = ag.snapshot(len(V), F)
        # 面级只看「自己身上有没有非法边」——一次边计数就够，不用逐面 snapshot
        E, C = topo.face_edge_counts(F)
        bad = {tuple(sorted((int(a), int(b)))) for a, b, c in zip(E[:, 0], E[:, 1], C) if c >= 3}
        items = []
        for it in v["items"]:
            act = it["action"]
            if act != "删面重建":
                ok, final, why = ag.resolve_action(base, act)
            elif base["watertight"]:
                ok, final, why = False, ag.DOWNGRADE, "原网格水密，删面必然开洞"
            else:
                fi = it["face"]
                if not (0 <= fi < len(F)):
                    ok, final, why = False, "保留待人工（面号越界）", f"面号 {fi} 越界（faces={len(F)}）"
                else:
                    f = F[fi]
                    own = sum(1 for i in range(len(f))
                              if tuple(sorted((int(f[i]), int(f[(i + 1) % len(f)])))) in bad)
                    ok = own == 0
                    final = act if ok else "翻回/重建（自身挂非法边，交二分逐个验证）"
                    why = "非水密、自身无非法边" if ok else f"面自身挂 {own} 条非法边"
            items.append({**it, "permitted": ok, "final_action": final, "gate_reason": why})

        # 逐面许可清单：不在「整批一刀」上收口，用二分把能删的挑出来
        allowed = [i["face"] for i in items if i["permitted"] and i["action"] == "删面重建"]
        dp = ag.plan_deletes(len(V), F, allowed) if allowed else {
            "accepted": [], "rejected": [], "unresolved": [],
            "invalid_ids": [], "duplicate_ids": 0, "batches": 0}
        # 逐面二分才是最终许可：把已被拒/未验证的面回写到 items，避免
        # 「permitted=True/final_action=删面重建」与 deletion_plan 自相矛盾。
        acc = set(dp["accepted"])
        rej = {r["face"]: r["reason"] for r in dp["rejected"]}
        unres = set(dp["unresolved"])
        for it in items:
            if it["action"] != "删面重建" or not it["permitted"]:
                continue
            fi = it["face"]
            if fi in rej:
                it["permitted"] = False
                it["final_action"] = ag.DOWNGRADE
                it["gate_reason"] = "逐面二分拒绝：%s" % rej[fi]
            elif fi in unres:
                it["permitted"] = False
                it["final_action"] = ag.UNKNOWN_ACTION_FALLBACK
                it["gate_reason"] = "逐面二分预算耗尽，尚未验证，不得当成可删"
            elif fi in acc:
                it["gate_reason"] = (it.get("gate_reason") or "") + "；逐面二分通过"
            else:
                # 理论上 plan_deletes 三态覆盖全部 allowed；留一道兜底，绝不默认放行
                it["permitted"] = False
                it["final_action"] = ag.UNKNOWN_ACTION_FALLBACK
                it["gate_reason"] = "deletion_plan 未覆盖该面，保守拒绝"
        out[name] = {"file": v["file"], "snapshot": snap, "items": items,
                     "deletion_plan": dp,
                     "summary": {
                         "candidates": len(items),
                         "permitted": sum(1 for i in items if i["permitted"]),
                         "deletion_candidates": len(allowed),
                         "accepted": len(dp["accepted"]),
                         "rejected": len(dp["rejected"]),
                         "unresolved": len(dp["unresolved"]),
                     }}
        if verbose:
            sm = out[name]["summary"]
            print(f"{name.split('/')[-1][:34]:34s} 候{sm['candidates']:4d} "
                  f"可删{sm['accepted']:4d} 拒{sm['rejected']:3d} "
                  f"未验{sm['unresolved']:3d}")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--plan", default=None, help="bowtie_repair.json 形态的清单")
    ap.add_argument("--tree", default=".", help="资产根（清单里的相对路径按它解析）")
    ap.add_argument("--json", dest="json_out", default=None)
    ap.add_argument("meshes", nargs="*", help="没有清单时直接给 .obj")
    a = ap.parse_args(argv)

    from core.cli import require_input_file
    if a.plan:
        if not require_input_file(a.plan, "清单"):
            return 2
        plan = read_json(a.plan)
        res = gate_plan(plan, a.tree)
        sm = [v.get("summary") for v in res.values() if v.get("summary")]
        tc = sum(x["candidates"] for x in sm)
        tp = sum(x["deletion_candidates"] for x in sm)
        ta = sum(x["accepted"] for x in sm)
        tr = sum(x["rejected"] for x in sm)
        tu = sum(x["unresolved"] for x in sm)
        print(f"\n全库蝶形 {tc}（其中建议删除且过件级守卫 {tp}）")
        print(f"  逐面二分：可删 {ta}，拒 {tr}，未验证 {tu}"
              f"（覆盖 {ta+tr+tu}/{tp}）")
    else:
        res = {}
        for m in a.meshes:
            if not require_input_file(m, "输入 OBJ"):
                return 2
            V, F, _ = _read_obj(m)
            snap = ag.snapshot(len(V), F)
            res[m] = {"snapshot": snap}
            print(f"{m}  水密={snap['watertight']} 非法边={snap['nonmanifold']} "
                  f"边界={snap['boundary']} 壳={snap['components']}")
        print("（只给拓扑快照；候选面清单请用 --plan，或用 `run.py topofl` 先出蝶形清单）")

    if a.json_out:
        import rigcheck_util as ru
        ru.write_json(a.json_out, res)
        print("写到", a.json_out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
