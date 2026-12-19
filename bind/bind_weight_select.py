# -*- coding: utf-8 -*-
"""bind_weight_select.py — 消费真实 clip_suite 结果，对 W0–W4 权重候选做多姿态非回归选择。

    python3 bind/bind_weight_select.py --baseline /tmp/clip_W0.json \
        --clips W1=/tmp/clip_W1.json W2=/tmp/clip_W2.json ... \
        --reports W1=/tmp/lena_W1.json ... --mesh cloth_skirt_material \
        --target-clip walk --out /tmp/weight_decision.json

不重算几何：纯逻辑在 bind_weight_repair.select_weight_candidate_real（已有单测）。
没有合格候选时 preserve_original=true，正式交付保留原始资产。
"""
import argparse
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
from proc_io import read_json, write_json  # noqa: E402
from bind.bind_weight_repair import select_weight_candidate_real  # noqa: E402


def _kv(items):
    out = {}
    for it in items or ():
        if "=" not in it:
            raise SystemExit("expected NAME=PATH, got %r" % it)
        k, v = it.split("=", 1)
        out[k] = v
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--clips", nargs="+", required=True)
    ap.add_argument("--reports", nargs="+", required=True)
    ap.add_argument("--mesh", default="cloth_skirt_material")
    ap.add_argument("--target-clip", default="walk")
    ap.add_argument("--tol", type=float, default=0.02)
    ap.add_argument("--min-improve", type=float, default=0.02)
    ap.add_argument("--out", default="")
    a = ap.parse_args(argv)
    base = read_json(a.baseline)
    clip_paths = _kv(a.clips)
    rep_paths = _kv(a.reports)
    clips = {k: read_json(v) for k, v in clip_paths.items()}
    reports = []
    for k, p in rep_paths.items():
        r = read_json(p)
        r["candidate"] = k
        reports.append(r)
    decision = select_weight_candidate_real(base, clips, reports, target_clip=a.target_clip,
                                            mesh=a.mesh, tol=a.tol, min_improve_frac=a.min_improve)
    if a.out:
        write_json(a.out, decision, indent=2, allow_nan=True)
    print("WEIGHT_SELECT selected=%s preserve_original=%s" % (
        decision["selected"], decision["preserve_original"]))
    for r in decision["candidates"]:
        print("  %-3s accepted=%-5s %s" % (r["name"], r["accepted"],
                                           "; ".join(r["reasons"])[:180]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
