"""把蝶形清单里的「建议动作」过一遍拓扑安全守卫，输出「许可动作」。

    python3 _rigcheck/action_gate.py --plan bowtie_repair.json --tree . --json out.json
    python3 _rigcheck/action_gate.py some.obj          # 没有清单时：自己扫蝶形再判

分工（别混）：
    quadq.bowtie_items  → 「这个面是不是蝶形」（几何事实，98.9% 检出）
    core.actiongate     → 「这个面能不能删」（拓扑许可，与检出精度无关）
    本脚本              → 把两者接起来，逐条给出 permitted / final_action / reason

**不修改检测器，也不改写清单**：输出是清单的副本加三列。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from core import actiongate as ag          # noqa: E402



def _read_obj(path):
    V, F, vt = [], [], []
    for line in open(path, encoding="utf-8", errors="ignore"):
        if line.startswith("v "):
            p = line.split()
            V.append((float(p[1]), float(p[2]), float(p[3])))
        elif line.startswith("vt "):
            vt.append(1)
        elif line.startswith("f "):
            F.append([int(t.split("/")[0]) - 1 for t in line.split()[1:]])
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
        items = []
        cache = {}
        for it in v["items"]:
            act = it["action"]
            key = act
            if key not in cache:
                cache[key] = ag.resolve_action(snap, act)
            ok, final, why = cache[key]
            items.append({**it, "permitted": ok, "final_action": final, "gate_reason": why})
        # 事务级：一次删全部候选，壳不增、非法边不增才提交
        tx = ag.safe_delete(len(V), F, drops) if drops else (False, "无候选面", None)
        out[name] = {"file": v["file"], "snapshot": snap, "items": items,
                     "transaction": {"ok": tx[0], "reason": tx[1]}}
        if verbose:
            n_ok = sum(1 for i in items if i["permitted"])
            print(f"{name.split('/')[-1][:34]:34s} 面{len(items):4d} "
                  f"许可{n_ok:4d} 事务{'提交' if tx[0] else '拒绝'}  {tx[1][:40]}")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--plan", default=None, help="bowtie_repair.json 形态的清单")
    ap.add_argument("--tree", default=".", help="资产根（清单里的相对路径按它解析）")
    ap.add_argument("--json", dest="json_out", default=None)
    ap.add_argument("meshes", nargs="*", help="没有清单时直接给 .obj")
    a = ap.parse_args(argv)

    if a.plan:
        plan = json.load(open(a.plan, encoding="utf-8"))
        res = gate_plan(plan, a.tree)
        n_items = sum(len(v.get("items", [])) for v in res.values())
        n_ok = sum(1 for v in res.values() for i in v.get("items", []) if i["permitted"])
        n_tx = sum(1 for v in res.values() if v.get("transaction", {}).get("ok"))
        print(f"\n候选面 {n_items}，许可 {n_ok}（{100*n_ok/max(n_items,1):.1f}%）；"
              f"事务提交 {n_tx}/{len(res)} 件")
    else:
        res = {}
        for m in a.meshes:
            V, F, _ = _read_obj(m)
            snap = ag.snapshot(len(V), F)
            res[m] = {"snapshot": snap}
            print(f"{m}  水密={snap['watertight']} 非法边={snap['nonmanifold']} "
                  f"边界={snap['boundary']} 壳={snap['components']}")
        print("（只给拓扑快照；候选面清单请用 --plan，或用 `run.py topofl` 先出蝶形清单）")

    if a.json_out:
        json.dump(res, open(a.json_out, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
        print("写到", a.json_out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
