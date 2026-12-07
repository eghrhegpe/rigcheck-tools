# -*- coding: utf-8 -*-
"""shot_track.py — 把「这次截图」与「上次截图」整目录对起来（改前=上次，改后=本次）

    python3 _rigcheck/shot_track.py --new reports/shots_v2 --prev reports/shots_v1 \
        [--heatmap-dir <目录>] [--json out.json]
    run.py shots --blend x.blend --outdir reports/shots_v2 --diff-prev reports/shots_v1

为什么：`shots`（shot_turnaround）出图、`shot_diff` 只吃一对 PNG，
中间「哪张对哪张、拼图要不要比、缺图怎么办」全靠人；一版图 4 张、两版就是 4 次手敲。
本模块只做目录配对与汇总，判据仍走 `shot_diff.report`（唯一实现），不另造口径。

配对规则：
- 按文件名配对（`<stem>_front/back/side.png` 同源同 tag 才同名）；
- 跳过 `*_grid.png`（拼图）与 `*_facing.json` 之类非 PNG；
- 只有本次有、上次没有的图记进 `missing`，不硬凑；
- 热图默认落 `<new>/diff/`，文件名不变。

汇总：`ok / invalid / degenerate / missing` 计数；每个 INVALID 只提示「换帧了」，
退出码 0（报告项，不拦截图流程）；没配上任何一对退 4，提醒先确认目录。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shot_diff as D  # noqa: E402


def match(new_dir, prev_dir, exclude=("_grid",)):
    pairs, missing = [], []
    nd = sorted(f for f in os.listdir(new_dir) if f.lower().endswith(".png"))
    for name in nd:
        if any(x in name for x in exclude):
            continue
        a = os.path.join(prev_dir, name)      # 改前
        b = os.path.join(new_dir, name)       # 改后
        if os.path.isfile(a):
            pairs.append((name, a, b))
        else:
            missing.append(name)
    return pairs, missing


def compare_dirs(new_dir, prev_dir, heatmap_dir=None, same_frame_px=1, over=32):
    pairs, missing = match(new_dir, prev_dir)
    hdir = heatmap_dir or os.path.join(new_dir, "diff")
    rows, counts = [], {"ok": 0, "invalid": 0, "degenerate": 0}
    for name, a, b in pairs:
        rep = D.report(a, b, same_frame_px, over)
        v = rep.get("verdict")
        if v == "INVALID_FRAME":
            counts["invalid"] += 1
        elif v == "REPORT_NO_FRAME_CHECK":
            counts["degenerate"] += 1
        else:
            counts["ok"] += 1
        if hdir:
            os.makedirs(hdir, exist_ok=True)
            hp = os.path.join(hdir, name)
            try:
                D.heatmap(a, b, hp, over)
                rep["heatmap"] = hp
            except Exception as e:            # 尺寸不符等：热图跳过，数值照报
                rep["heatmap_error"] = str(e)
        rows.append({"name": name, "report": rep})
    return {"schema": "shotdiff_dir/1", "new": new_dir, "prev": prev_dir,
            "pairs": rows, "missing": missing,
            "counts": dict(counts, pairs=len(pairs), missing=len(missing))}


def text(res):
    c = res["counts"]
    lines = ["SHOTDIFF %d 对（ok=%d invalid=%d degenerate=%d missing=%d）" % (
        c["pairs"], c["ok"], c["invalid"], c["degenerate"], c["missing"])]
    for row in res["pairs"]:
        rep = row["report"]
        m = rep.get("metrics") or {}
        name = row["name"]
        if rep.get("verdict") == "INVALID_FRAME":
            lines.append("  DIFF %-28s INVALID_FRAME（换帧/换尺寸，数值不采信）" % name)
            continue
        if rep.get("verdict") == "REPORT_NO_FRAME_CHECK":
            tag = "未测帧"
        else:
            tag = "OK"
        lines.append("  DIFF %-28s mean=%.3f over32=%.2f%% max=%.0f iou=%.4f [%s]" % (
            name, m.get("global_mean_abs_diff", 0), m.get("over_ratio", 0) * 100.0,
            m.get("max_abs_diff", 0), m.get("silhouette_iou", 0), tag))
    for f in res["missing"]:
        lines.append("  MISSING %s（上次没有，未对比）" % f)
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="两目录截图逐张对比（只报不判）")
    ap.add_argument("--new", required=True, help="本次截图目录")
    ap.add_argument("--prev", required=True, help="上次截图目录（改前）")
    ap.add_argument("--heatmap-dir", default=None, help="差异红图目录（默认 <new>/diff）")
    ap.add_argument("--json", default=None, help="汇总 JSON 落盘")
    ap.add_argument("--same-frame-px", type=int, default=1)
    ap.add_argument("--over", type=int, default=32)
    a = ap.parse_args(argv)
    for p in (a.new, a.prev):
        if not os.path.isdir(p):
            print("INPUT_ERROR 不是目录 %s" % p)
            return 2
    res = compare_dirs(a.new, a.prev, a.heatmap_dir, a.same_frame_px, a.over)
    print(text(res))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
        print("JSON", a.json)
    return 0 if res["counts"]["pairs"] else 4


if __name__ == "__main__":
    raise SystemExit(main())
