"""裙骨级联撕裂诊断器：读探针读数 → 判定 failure_class → 给推荐路线与禁走路线。

用途：把 ADR 里的实验记录变成「读一眼读数就知道下一步」的机器可读分支。
不跑 Blender，纯读 JSON。

用法：
  python3 skirt_route.py <cascade.json> [LEAVES=3] [JSON_OUT=/tmp/route.json]

输入是 shirt_cascade_probe.py 的输出（含 CASE 各用例与 RESULT）。
输出 ROUTE 行 + 可选 JSON，退出码：0=有 PASS 路线，2=必须升级（放弃改权重）。
"""

import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402
import json
import os
import sys
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引

HERE = os.path.dirname(os.path.abspath(__file__))


def load_routes():
    with open(os.path.join(HERE, "skirt_routes.json"), encoding="utf-8") as f:
        return json.load(f)


def _cases(doc):
    for k in ("cases", "CASE", "results", "poses"):
        v = doc.get(k)
        if isinstance(v, dict):
            got = {kk: vv for kk, vv in v.items() if isinstance(vv, dict)}
            if got:
                return got
    return {k: v for k, v in doc.items() if isinstance(v, dict) and "edge_max_mm" in v}


def _mm(cases, name):
    return float((cases.get(name) or {}).get("edge_max_mm", 0.0) or 0.0)


def diagnose(doc, leaves=3):
    table = load_routes()
    meta = table["_meta"]
    gate = float((doc.get("RESULT") or {}).get("gate_mm") or doc.get("gate_mm") or meta["gate_mm"])
    res = doc.get("RESULT", {})
    max_inf = res.get("max_influences")
    cases = _cases(doc)
    wf, wb, wa, r6 = (_mm(cases, k) for k in ("wave_fwd", "wave_back", "wave_alt", "root60"))
    if max_inf is None:
        max_inf = doc.get("max_influences")

    hits = []
    # 1) 预算矛盾：4 影响内两向同时超 gate 且基本对称
    if max_inf is not None and max_inf <= 4 and wf > gate and wb > gate:
        sym = abs(wf - wb) / max(wf, wb, 1e-9) < 0.25
        if sym:
            hits.append(("influence_budget", f"max_inf={max_inf}, wave {wf:.2f}/{wb:.2f} 对称超 gate {gate}"))
    # 2) 裙腰硬断：wave 正常但 root60 绝对超标（>20mm），且是 wave 的 3 倍以上。
    #    绝对阈值不可省：v23 基线 root60=11.43（单骨 60° 本身就会超）也是 3×wave_fwd，
    #    只用相对倍数会把正常基线误判成接缝断裂——这正是负控用例 green 要守的。
    if r6 > 20.0 and wf > 0 and r6 > 3.0 * wf:
        hits.append(("waist_seam", f"root60 {r6:.2f} > 20mm 且 > 3×wave_fwd {wf:.2f}"))
    # 3) 层间距：层数少 且 wave 上升
    if leaves < 3 and wf > gate:
        hits.append(("layer_spacing", f"层数 {leaves} < 3，wave_fwd {wf:.2f} 超 gate"))
    # 4) 列边界：alt 远大于 fwd
    if wf > 0 and wa > 2.5 * wf:
        hits.append(("column_break", f"wave_alt {wa:.2f} > 2.5×wave_fwd {wf:.2f}"))

    classes = {c["class"]: c for c in table["failure_classes"]}
    order = ["column_break", "waist_seam", "layer_spacing", "influence_budget"]
    hits.sort(key=lambda h: order.index(h[0]) if h[0] in order else 99)

    out = {
        "gate_mm": gate,
        "max_influences": max_inf,
        "readings": {"wave_fwd": wf, "wave_back": wb, "wave_alt": wa, "root60": r6},
        "verdict": res.get("verdict") or ("PASS" if max(wf, wb) <= gate else "FAIL"),
        "failure_classes": [{"class": c, "why": w, **{k: classes[c].get(k) for k in ("means", "route", "avoid", "escalate")}}
                            for c, w in hits] or [],
        "recommended": None,
        "forbidden": [],
        "escalate": False,
    }
    if not hits:
        out["recommended"] = "保持当前路线（无已知 failure_class 命中）"
    else:
        primary = hits[0][0]
        out["recommended"] = classes[primary]["route"]
        forbidden = []
        for c, _ in hits:
            forbidden += classes[c].get("avoid", [])
        out["forbidden"] = sorted(set(forbidden))
        out["escalate"] = bool(classes[primary].get("escalate")) and primary == "influence_budget"
    return out


def main():
    args = [a for a in sys.argv[1:]]
    if not args:
        print("SKIRT_ROUTE 需要 cascade.json 路径", file=sys.stderr)
        raise SystemExit(2)
    src = args[0]
    opts = dict(a.split("=", 1) for a in args[1:] if "=" in a)
    leaves = int(opts.get("LEAVES", "3"))
    doc = read_json(src)
    out = diagnose(doc, leaves=leaves)
    print("ROUTE " + json.dumps(out, ensure_ascii=False))
    if opts.get("JSON_OUT"):
        with open(opts["JSON_OUT"], "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
    raise SystemExit(2 if out["escalate"] else 0)


if __name__ == "__main__":
    main()
