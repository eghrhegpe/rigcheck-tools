"""P1a 同源先决 + P1b 双峰检测（纯分析，不开 blend，读 reports/bone_ledger.json）。

P1a: 组内 common_bones / max(ndeform) < 0.9 -> GROUP_MIXED_SOURCE，不判骨长偏离。
P1b: 单骨 max/min > 1.5 -> SPLIT（组内该骨存在两群），报告簇成员，不再用中位数判谁偏离。

理由：中位数在"两群对立"时落在两群之间，会把两侧都判红，等于用被测对象的平均值定义标准
（与 §二十.126 判死的循环同源）。先判可比性，再谈偏离。
"""
import rigcheck_util as _ru  # noqa: E402  （原子写：崩溃/断电不留半截 JSON）
import json, os, sys
import os as _os, sys as _sys  # noqa: E402
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from rigcheck_util import read_json  # noqa: E402


def main():
    HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    D = read_json(os.path.join(HERE, "reports", "bone_ledger.json"))
    TOL = D.get("tol", 0.05)
    SPLIT_RATIO = 1.5
    NAME_COVER = 0.90

    print("P1a role|n|ndeform_max|common|cover|verdict")
    groups = D["groups"]
    for role, g in sorted(groups.items()):
        members = g["members"]
        nd = max(D["meta"][p]["ndeform"] for p in members)
        cover = (g["common_bones"] / nd) if nd else 0.0
        if g.get("why"):
            verdict = "NO_JUDGE"
        elif cover < NAME_COVER:
            verdict = "GROUP_MIXED_SOURCE"
        else:
            verdict = "COMPARABLE"
        g["_cover"] = round(cover, 3)
        g["_verdict_p1a"] = verdict
        print("P1a %-26s %d %-4d %-4d %.2f %s" % (role[:26], len(members), nd, g["common_bones"], cover, verdict))

    print("\nP1b role|bone|min|max|ratio|clusterL|clusterR")
    for role, g in sorted(groups.items()):
        if g.get("_verdict_p1a") != "COMPARABLE":
            continue
        members = g["members"]
        bones = sorted(set.intersection(*[set(D["ledger"][p]) for p in members]))
        splits = []
        for b in bones:
            vals = sorted(((D["ledger"][p][b], os.path.basename(p)[:26]) for p in members))
            lo, hi = vals[0][0], vals[-1][0]
            if lo <= 1e-9:
                continue
            ratio = hi / lo
            if ratio > SPLIT_RATIO:
                splits.append(dict(bone=b, min=round(lo, 1), max=round(hi, 1), ratio=round(ratio, 2),
                                   members=[m for _, m in vals]))
                print("P1b %-22s %-18s %6.1f %6.1f %5.2fx %s" % (
                    role[:22], b.replace("DEF-", ""), lo, hi, ratio,
                    " <-> ".join("%s:%.0f" % (m, v) for v, m in vals)))
        g["_splits"] = splits
        for p in members:
            g.setdefault("_p1b_flag", {})[p] = any(os.path.basename(p)[:26] in s["members"] for s in splits)

    # 汇总：只对 COMPARABLE 组给偏离，SPLIT 骨从偏离中剔除
    print("\nP1f role|piece|split_bones|median_outliers(>5%)")
    for role, g in sorted(groups.items()):
        if g.get("_verdict_p1a") != "COMPARABLE":
            print("P1f %-26s %-34s -- %s" % (role[:26], "(整组不可比)", g["_verdict_p1a"]))
            continue
        split_bones = {s["bone"] for s in g.get("_splits", [])}
        for p in g["members"]:
            bad = {b: v for b, v in g["per_piece"].get(p, {}).items() if b not in split_bones}
            print("P1f %-26s %-34s %-4d %s" % (
                role[:26], os.path.basename(p)[:34], len(split_bones),
                " ".join("%s:%+.0f%%" % (b.replace("DEF-", ""), v[2] * 100) for b, v in
                         sorted(bad.items(), key=lambda kv: -abs(kv[1][2]))[:5]) or "-"))

    _ru.write_json(os.path.join(HERE, "reports", "bone_ledger.json"), D, indent=1)
    print("\nP1f WROTE reports/bone_ledger.json (with _verdict_p1a/_splits)")


if __name__ == "__main__":
    main()
