"""breadth_manifest/1 闭环检查（ADR §十八.5）：切换 klass_for 前必须全绿。

三条硬规则：
1) 每条 readings 里**所有已列候选**都有 p999/spike_rate/worst/rigid_share，
   缺任一 → 该条 breadth 只能是 pending（走角色表窄基底）；
2) suspect_rigid=True 的行 breadth 必须是 pending —— 刚性件不参与选档，
   也不许因为「目视确认是刚性件」就反填 narrow/broad；
3) breadth=legacy 的行必须带 legacy_source（旧件名表来源），否则跨资产复用
   会被误当「可泛化宽档」。
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from proc_io import read_json, write_json  # noqa: E402
import json
import sys
from pathlib import Path
from rigcheck_util import ensure_utf8_stdio

REQ = ("p999", "spike_rate", "worst", "rigid_share")
FOLLOW_RATIO_MAX = 0.60   # 与 breadth_ab 同值；分布见 ADR §十八.5.5
PENDING = "pending"


def check(payload, allow_pending=True):
    rows, bad = payload.get("rows", []), []
    for r in rows:
        name = r.get("part", "?")
        rd = r.get("readings") or {}
        listed = [k for k, v in rd.items() if v]
        miss = [k for k in listed for f in REQ if f not in (rd[k] or {})]
        if miss:
            bad.append((name, "missing_readings", sorted(set(miss))))
            r["breadth"] = PENDING
        if r.get("indifferent") and r.get("breadth") != PENDING:
            bad.append((name, "indifferent_has_breadth", r.get("breadth")))
            r["breadth"] = PENDING
        if r.get("suspect_rigid") and r.get("breadth") != PENDING:
            bad.append((name, "rigid_has_breadth", r.get("breadth")))
            r["breadth"] = PENDING
        # 4) 跟随误差：候选的 follow/diag > 0.6 → 该候选不能进选档；
        #    若赢家本身超限，breadth 退回 pending（「不撕但不动」不许当通过）
        pick = r.get("breadth")
        pv = (rd.get(pick) or {}) if pick in rd else {}
        fr = pv.get("follow_ratio")
        if fr is not None and fr > FOLLOW_RATIO_MAX:
            bad.append((name, "chosen_follow_over", fr))
            r["breadth"] = PENDING
        if r.get("breadth") == "legacy" and not r.get("legacy_source"):
            bad.append((name, "legacy_without_source", ""))
            r["breadth"] = PENDING
        # 规则 1 的补漏：有结论但该候选本身没有读数（单侧件常踩），一律 pending。
        b = r.get("breadth")
        if b in ("narrow", "broad", "legacy") and not (rd.get(b) or {}):
            bad.append((name, "breadth_without_reading", b))
            r["breadth"] = PENDING
        # broad/fail 可以在字段层面并存，但必须显式声明 abs_pass：
        # abs_pass=False 的件只能以 verdict=fail/relative_best_but_fail 存在
        bb = r.get("breadth")
        if bb in ("narrow", "broad", "legacy"):
            if "abs_pass" not in r:
                bad.append((name, "missing_abs_pass", bb))
            elif not r["abs_pass"] and not str(r.get("verdict") or "").startswith(
                    ("fail", "relative_best_but_fail")):
                bad.append((name, "abs_pass_false_without_verdict", bb))
        if r.get("breadth") in (None, "") and allow_pending:
            r["breadth"] = PENDING
    return rows, bad


def main(argv):
    files = [Path(p) for p in argv if p.endswith(".json")]
    total = {"rows": 0, PENDING: 0, "narrow": 0, "broad": 0, "legacy": 0, "suspect": 0}
    problems = []
    chosen_fail = []
    for f in files:
        payload = read_json(f)
        rows, bad = check(payload)
        write_json(f, payload, indent=1)
        total["rows"] += len(rows)
        total["suspect"] += sum(1 for r in rows if r.get("suspect_rigid"))
        for r in rows:
            total[r["breadth"]] = total.get(r["breadth"], 0) + 1
        problems += [(str(f.name),) + b for b in bad]
        chosen_fail += [(f.name, r["part"], r["breadth"], r.get("verdict"))
                        for r in rows if r.get("verdict") == "relative_best_but_fail"]
        print(f"CHECK {f.name} rows={len(rows)} pending={sum(1 for r in rows if r['breadth']==PENDING)} "
              f"suspect={sum(1 for r in rows if r.get('suspect_rigid'))}")
    for p in problems:
        print("  ✗", *p)
    for c in chosen_fail:
        print("  ! 相对最优但跨阈值:", *c)
    print(f"TOTAL rows={total['rows']} narrow={total['narrow']} broad={total['broad']} "
          f"legacy={total['legacy']} pending={total[PENDING]} suspect={total['suspect']} "
          f"problems={len(problems)}")
    return 0 if not problems else 1


if __name__ == "__main__":
    ensure_utf8_stdio()
    raise SystemExit(main(sys.argv[1:]))
