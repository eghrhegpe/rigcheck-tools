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
- 热图默认落 `<new>/diff/`，文件名不变；`INVALID_FRAME` 不画（位移会被误读成形变）。
- 两目录都有 `manifest.json` 时再比**输入血缘**：blend sha / 机位 / 姿势任一不同 → `输入不可比:BLEND|CAM|POSE`，
  数值照报但标注不可比（`shot_turnaround` 现在会写清单，`shot_audit` 也读同一份）。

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


def load_entries(dir_path):
    """读 manifest.json → {file: entry}；没有清单返回 {}（此时不比血缘，只比像素）。"""
    p = os.path.join(dir_path, "manifest.json")
    if not os.path.isfile(p):
        return {}
    try:
        with open(p, encoding="utf-8") as f:
            doc = json.load(f)
        return {e.get("file"): e for e in doc.get("entries", []) if e.get("file")}
    except (OSError, ValueError):
        return {}


def _cam_key(entry):
    cam = entry.get("cam") or {}
    def r(x, n=4):
        try:
            return round(float(x), n)
        except (TypeError, ValueError):
            return x
    return (r(cam.get("ortho_scale")), tuple(r(v, 3) for v in cam.get("loc") or []),
            tuple(r(v, 3) for v in cam.get("rot") or []))


def input_mismatch(old, new):
    """两轮同一张图的「输入」是否可比：blend 血缘 / 机位 / 姿势。没清单的项不猜。"""
    why = []
    ob, nb = old.get("blend") or {}, new.get("blend") or {}
    if ob and nb:
        if ob.get("sha") and nb.get("sha"):
            if ob["sha"] != nb["sha"]:
                why.append("BLEND")
        elif ob.get("path") != nb.get("path"):
            why.append("BLEND")
    if old.get("cam") and new.get("cam") and _cam_key(old) != _cam_key(new):
        why.append("CAM")
    if old.get("pose") is not None and new.get("pose") is not None \
            and old.get("pose") != new.get("pose"):
        why.append("POSE")
    return why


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
    e_old, e_new = load_entries(prev_dir), load_entries(new_dir)
    rows, counts = [], {"ok": 0, "invalid": 0, "degenerate": 0, "invalid_input": 0}
    for name, a, b in pairs:
        rep = D.report(a, b, same_frame_px, over)
        v = rep.get("verdict")
        if v == "INVALID_FRAME":
            counts["invalid"] += 1
        elif v == "REPORT_NO_FRAME_CHECK":
            counts["degenerate"] += 1
        else:
            counts["ok"] += 1
        if hdir and v != "INVALID_FRAME":     # 不同帧的红图会把位移画成"形变"，不生成
            os.makedirs(hdir, exist_ok=True)
            hp = os.path.join(hdir, name)
            try:
                D.heatmap(a, b, hp, over)
                rep["heatmap"] = hp
            except Exception as e:            # 尺寸不符等：热图跳过，数值照报
                rep["heatmap_error"] = str(e)
        why = input_mismatch(e_old.get(name, {}), e_new.get(name, {}))
        if why:
            counts["invalid_input"] += 1
        rows.append({"name": name, "report": rep, "input_mismatch": why})
    return {"schema": "shotdiff_dir/1", "new": new_dir, "prev": prev_dir,
            "pairs": rows, "missing": missing,
            "counts": dict(counts, pairs=len(pairs), missing=len(missing))}


def text(res):
    c = res["counts"]
    lines = ["SHOTDIFF %d 对（ok=%d invalid=%d degenerate=%d missing=%d 输入不可比=%d）" % (
        c["pairs"], c["ok"], c["invalid"], c["degenerate"], c["missing"],
        c.get("invalid_input", 0))]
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
        why = row.get("input_mismatch") or []
        lines.append("  DIFF %-28s mean=%.3f over32=%.2f%% max=%.0f iou=%.4f [%s%s]" % (
            name, m.get("global_mean_abs_diff", 0), m.get("over_ratio", 0) * 100.0,
            m.get("max_abs_diff", 0), m.get("silhouette_iou", 0), tag,
            (" 输入不可比:" + "/".join(why)) if why else ""))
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
