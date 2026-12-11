#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""deform_ledger.py — 把 probe_deform 的 JSON 读数按「骨族」分桶后写进 asset.json。

为什么要有分桶：v21 首次形变读数是 `FAIL 61/660`，但其中 57 条全落在裙骨
（SKIRT-ROOT/0-x/…，松开裙摆的骨，±45° 甩 70~85mm 是设计意图），躯干/四肢只剩 4 条。
一个 gate（身高×0.9% = 9mm）同时判「裙摆甩动」和「腰部扭转」时，前者会把后者彻底淹掉——
读的人只看到 61 个红，不知道该去修哪儿。分桶**只改读数的呈现，不改判据**：
每个桶仍用同一个 gate，`verdict` 仍是探针原判，桶里只是把同族姿态归到一起。

判据要不要按族分开（裙骨放宽 / 单独 gate）是**待拍板项**，本脚本不做。

用法：
    python3 deform_ledger.py --probe r.json --asset asset.json [--dry-run] [--clips clips.json]
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import manifest  # noqa: E402  （checks 提取口径唯一实现：_checks_from_probe）
from core.verdict import emit  # noqa: E402

# 分桶规则：骨名前缀/正则 → 桶名。顺序 = 匹配优先级。
# 这是**读数分组**，不是判据；新骨架出现没覆盖的前缀时归「其他」，脚本会把它列表打出来。
BUCKETS = (
    ("裙骨", ("SKIRT", "skirt", "裙")),
    ("发骨", ("HAIR", "hair", "Hair")),
)


def bucket_of(bone: str) -> str:
    for name, prefixes in BUCKETS:
        if any(bone.startswith(p) for p in prefixes):
            return name
    # 本件发骨用 h<组>_<序> 无名式（h1_1/h3_1/h8_1），没有 hair 字样
    if len(bone) > 1 and bone[0] == "h" and bone[1].isdigit() and "_" in bone:
        return "发骨"
    return "躯干/四肢"


def bucket_stats(probe):
    """→ {桶: {poses,fail,spike,p99,over_total,peak_mm,peak_at,bones}}，只报事实。"""
    gate = probe.get("gate_mm")
    agg = collections.defaultdict(lambda: {
        "poses": 0, "fail": 0, "spike": 0, "p99": 0, "over_total": 0,
        "peak_mm": 0.0, "peak_at": None, "_bones": collections.Counter()})
    for r in probe.get("all_poses") or []:
        b = bucket_of(r.get("bone") or "")
        a = agg[b]
        a["poses"] += 1
        why = r.get("verdict_reason") or ""
        if r.get("verdict") == "FAIL":
            a["fail"] += 1
        if "spike" in why:
            a["spike"] += 1
        if "p99" in why:
            a["p99"] += 1
        a["over_total"] += r.get("gt_edge") or 0
        m = r.get("max_mm") or 0.0
        if m > a["peak_mm"]:
            a["peak_mm"] = round(m, 2)
            a["peak_at"] = f"{r.get('bone')} {r.get('axis')}{float(r.get('deg', 0)):+.0f}°"
        if r.get("gt_edge"):
            a["_bones"][r.get("bone")] += 1
    out = {}
    for k, a in sorted(agg.items(), key=lambda kv: -kv[1]["fail"]):
        a["bones"] = [{"bone": b, "over_poses": n} for b, n in a.pop("_bones").most_common(6)]
        out[k] = a
    return {"gate_mm": gate, "buckets": out}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", required=True)
    ap.add_argument("--asset", required=True)
    ap.add_argument("--clips", default="", help="可选：anim_clip_suite 的 JSON，一并写 checks.clips_<ver>")
    ap.add_argument("--clips-key", default="clips_v21")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    probe = json.load(open(a.probe, encoding="utf-8"))
    asset = json.load(open(a.asset, encoding="utf-8"))
    checks = asset.setdefault("checks", {})

    derived = manifest._checks_from_probe(probe, a.probe)   # 口径唯一实现，不重写
    bk = bucket_stats(probe)

    print(f"ASSET {asset.get('asset')}  gate={bk['gate_mm']}mm  poses={probe.get('poses_run')}")
    for k, v in bk["buckets"].items():
        print(f"  {k:<8} poses={v['poses']:>4} FAIL={v['fail']:>3} (spike {v['spike']} / p99 {v['p99']})"
              f"  over_total={v['over_total']:>5}  peak={v['peak_mm']:>6}mm {v['peak_at']}")

    if not a.dry_run:
        checks["deform_probe"] = derived["deform_probe"]
        if derived.get("deform_pose"):
            checks["deform_pose"] = derived["deform_pose"]
        checks["deform_bucket"] = bk
        if a.clips:
            cl = json.load(open(a.clips, encoding="utf-8"))
            checks[a.clips_key] = cl
        tmp = f"{a.asset}.tmp.{os.getpid()}"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(asset, f, ensure_ascii=False, indent=1)
            f.write("\n")
        os.replace(tmp, a.asset)
        print(f"wrote {a.asset}")

    dp = derived["deform_probe"]
    return emit("pass", asset_verdict="FAIL" if dp.get("verdict_failed_poses") else "PASS",
                verdict_failed_poses=dp.get("verdict_failed_poses"),
                poses_run=dp.get("poses_run"),
                buckets={k: v["fail"] for k, v in bk["buckets"].items()},
                dry_run=bool(a.dry_run))


if __name__ == "__main__":
    raise SystemExit(main())
