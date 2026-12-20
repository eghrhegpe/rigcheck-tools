# -*- coding: utf-8 -*-
"""hand_accept.py — 手部验收一条命令（指数量 / 蹼比 / 跨链串 / 指骨覆盖 / 动作档）

    blender -b x.blend -P _rigcheck/hand_accept.py -- [--side both|L|R] [--curl 20,20,20] \
        [--merge 0.018] [--region-mm 35] [--web-max 0.85] [--p95-max 1.30] [--json r.json]

五条判据各自已有独立工具（finger_count / weight_cross / hand_pose），这里只做「一条命令收
齐 + 一张表 + 一个总判」。为什么要有它：单跑任何一条都会漏——只数指头看不出串权重，只量
覆盖看不出弯起来会不会挤，只有合跑才知道这份资产能不能摆动作。

读数口径（逐条都踩过坑，见 ADR §二十.65/86–95）：
- 指数量必须按 `--merge` 去重后的**候选凸起个数**读，count_side 内部已按资产尺度定突出度阈值。
- 覆盖只算指区（`--region-mm 35`）：不加半径上限会把掌面/袖面家族权重 <0.2 的点算进去。
- 动作档只有存在 .01/.02/.03 指骨时才判；否则 SKIP（不是 FAIL）。
"""
import os
import sys
import tempfile

import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from core import limits as LIM
from proc_io import write_json  # noqa: E402

try:
    import bpy                                    # noqa: F401
except ModuleNotFoundError:                        # pragma: no cover
    bpy = None

HERE = os.path.dirname(os.path.abspath(__file__))

ROWS = ["finger_count", "web", "cross", "coverage", "pose"]


def overall(rows):
    """任一 FAIL → FAIL；只有 WARN/SKIP → PASS（WARN 记在表里，不阻断）。"""
    if any(r.get("state") == "FAIL" for r in rows):
        return "FAIL"
    if any(r.get("state") == "WARN" for r in rows):
        return "PASS-WARN"
    return "PASS"


def min_cover(coverage, min_region=20, judge_segs=(".02", ".03")):
    """覆盖判红只看中/远节（.02/.03）且 ≥min_region 顶点的骨。

    两处口径都在这里收口：
    - 指根（`.01`）本来就该由掌骨主导，把它算进覆盖会稳定误红（v3 L 实测 f1.01 0.379）；
    - 小样本区（4–11 点）分母太小，单独判红没有意义。
    """
    def _ok(name):
        seg = "." + name.split(".")[1] if len(name.split(".")) > 1 else ""
        return seg in judge_segs
    vals = [v["cover"] for k, v in (coverage or {}).items()
            if _ok(k) and int(v.get("region", 0)) >= min_region]
    return (min(vals) if vals else 0.0, float(len(vals)))


def has_finger_bones(arm, side):
    return any(".01." + side in b.name for b in arm.data.bones)


def _parse_options(o):
    sides = [str(o.get("side", "both"))]
    if sides[0] == "both":
        sides = ["L", "R"]
    return {
        "sides": sides,
        "merge": float(o.get("merge", 0.018)),
        "merge_mode": str(o.get("merge-mode", "dist")),
        "region_mm": float(o.get("region-mm", 35.0)),
        "web_max": float(o.get("web-max", 0.85)),
        "p95_max": float(o.get("p95-max", 1.30)),
        "curl": str(o.get("curl", "20,20,20")),
        "expect": int(o.get("expect", 5)),
        "min_region": int(o.get("min-region", 20)),
        "judge_segs": tuple(x.strip() for x in str(o.get("judge-segs", ".02,.03")).split(",") if x.strip()),
        "part": str(o.get("part", "")),
    }


def _is_whole_body(part_arg, picked):
    return not str(part_arg).startswith("arm_") and not str(picked).startswith("arm_")


def _finger_rows(c, expect, merge, web_max):
    bad_count = c["digits"] != expect
    w = c["web"]
    return [
        {"row": "finger_count", "state": "FAIL" if bad_count else "PASS",
         "val": c["digits"], "expect": expect,
         "cand": c["tip_candidates"],
         "why": "候选凸起 %d / 去重后 %d 指（merge %.1fmm）" % (
             c["tip_candidates"], c["digits"], merge * 1000)},
        {"row": "web", "state": "FAIL" if w["max_ratio"] > web_max else "PASS",
         "val": w["max_ratio"], "max": web_max,
         "why": "最大蹼比（指尖间距/对侧弦长）"},
    ]


def _cross_coverage_rows(wj, min_region, judge_segs, region_mm):
    if not wj:
        return [{"row": "cross", "state": "SKIP", "why": "没有指骨权重"},
                {"row": "coverage", "state": "SKIP", "why": "没有指骨权重"}]
    nc = int(wj.get("n_cross", 0))
    cmin, nreg = min_cover(wj.get("coverage", {}), min_region, judge_segs)
    return [
        {"row": "cross", "state": "FAIL" if nc else "PASS",
         "val": nc, "pairs": wj.get("pairs", []),
         "why": "测地最近骨≠主导骨且差 >3mm 的顶点数"},
        {"row": "coverage", "state": "FAIL" if LIM.over("hand_accept", "coverage_min", cmin) else "PASS",
         "val": round(cmin, 3), "n_regions": int(nreg), "min": 0.75,
         "why": "指区(≤%.0fmm)内主导骨归本链的比例（只算 %s 且 ≥%d 点）" % (
             region_mm, "/".join(judge_segs), min_region)},
    ]


def _pose_rows(pj, p95_max, curl):
    if not pj:
        return [{"row": "pose", "state": "SKIP", "why": "动作试跑没出读数"}]
    p_ok = pj.get("p95", 99) <= p95_max
    si = int(pj.get("self_int", 0))
    return [{"row": "pose",
             "state": "PASS" if (p_ok and si == 0) else ("WARN" if p_ok else "FAIL"),
             "val": pj.get("p95"), "max": pj.get("max"),
             "self_int": pj.get("self_int"), "limit": p95_max,
             "leak_mm": pj.get("out_tube_mm"),
             "why": "curl %s 逐边比值 p95 / 自交（1.30 判尺）" % curl}]


def _skip_side_block():
    return {"rows": [{"row": r, "state": "SKIP", "why": "无手骨"} for r in ROWS],
            "verdict": "SKIP"}


def _run_side(side, opts):
    from core import hand_finger_count as fc
    from core import weight_cross as wc
    import hand_pose as hp

    arm = next((x for x in bpy.data.objects if x.type == "ARMATURE"
                and ("DEF-hand." + side) in x.data.bones), None)
    if arm is None:
        return _skip_side_block()
    block = {"rows": []}

    # 整身件（上游未拆臂的 _mesh）按侧过滤手骨组，否则两只手会被合成一只来数
    picked = fc.pick_part("DEF-hand." + side, "arm_" + side)
    whole_body = _is_whole_body(opts["part"], picked)
    c = fc.count_side(side, merge=opts["merge"], strict_side=whole_body,
                      merge_mode=opts["merge_mode"])
    block["part"] = c["part"]
    block["rows"].extend(_finger_rows(c, opts["expect"], opts["merge"], opts["web_max"]))

    tmpdir = tempfile.gettempdir()
    jp = os.path.join(tmpdir, "hacc_wc_%s.json" % side)
    if whole_body:                     # 整身件未拆臂：串指/覆盖口径不成立，别白跑 Dijkstra
        block["rows"].append({"row": "cross", "state": "SKIP", "why": "整身件未拆臂，串指口径不适用"})
        block["rows"].append({"row": "coverage", "state": "SKIP", "why": "整身件未拆臂，覆盖口径不适用"})
    rc = 2 if whole_body else wc.main(["--", "--side", side, "--region-mm", str(opts["region_mm"]), "--json", jp])
    wj = {}
    if rc in (0, 1) and os.path.exists(jp):
        wj = read_json(jp)
    if not whole_body:
        block["rows"].extend(_cross_coverage_rows(wj, opts["min_region"], opts["judge_segs"],
                                                  opts["region_mm"]))

    if not has_finger_bones(arm, side):
        block["rows"].append({"row": "pose", "state": "SKIP", "why": "无 .01/.02/.03 指骨，测不了动作"})
    else:
        jp = os.path.join(tmpdir, "hacc_hp_%s.json" % side)
        hp.main(["--", "--side", side, "--curl", opts["curl"], "--json", jp])
        pj = {}
        if os.path.exists(jp):
            pj = read_json(jp)
        block["rows"].extend(_pose_rows(pj, opts["p95_max"], opts["curl"]))
    block["verdict"] = overall(block["rows"])
    return block


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio, parse_kv_argv
    ensure_utf8_stdio()
    o = parse_kv_argv(argv)
    opts = _parse_options(o)
    res = {"sides": {}, "merge": opts["merge"], "region_mm": opts["region_mm"], "curl": opts["curl"]}

    for side in opts["sides"]:
        res["sides"][side] = _run_side(side, opts)

    res["verdict"] = overall([r for b in res["sides"].values() for r in b.get("rows", [])])
    for side, b in res["sides"].items():
        cells = ["%s=%s" % (r["row"], r["state"]) for r in b["rows"]]
        print("HAND_ACCEPT %s %s｜%s" % (side, b.get("part", "-"), " ".join(cells)))
    print("HAND_ACCEPT 总判 %s" % res["verdict"])
    jp2 = o.get("json")
    if jp2:
        write_json(jp2, res, indent=1)
        print("HAND_ACCEPT json -> " + jp2)
    return 0 if res["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main() or 0)