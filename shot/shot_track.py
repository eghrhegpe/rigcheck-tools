# -*- coding: utf-8 -*-
"""shot_track.py — 把「这次截图」与「上次截图」整目录对起来（改前=上次，改后=本次）

    python3 _rigcheck/shot_track.py --new reports/shots_v2 --prev reports/shots_v1 \
        [--heatmap-dir <目录>] [--json out.json]
    run.py shots --blend x.blend --outdir reports/shots_v2 --diff-prev reports/shots_v1

为什么：`shots`（shot_turnaround）出图、`shot_diff` 只吃一对 PNG，
中间「哪张对哪张、拼图要不要比、缺图怎么办」全靠人；一版图 4 张、两版就是 4 次手敲。
本模块只做目录配对与汇总，判据仍走 `shot_diff.report`（唯一实现），不另造口径。

配对规则：
- 先按文件名配对（`<stem>_front/back/side.png` 同源同 tag 才同名）；
- 文件名没配上、且两目录都有 `manifest.json` 时，再按清单 `(view, pose, 机位)` 兜底
  （键在两侧都唯一才配，改导出名 `v3_fix.glb` 不再整批归零）；
- 跳过 `*_grid.png`（拼图）与 `*_facing.json` 之类非 PNG；
- 只有本次有、上次没有的图记进 `missing`，不硬凑；
- 热图默认落 `<new>/diff/`，文件名不变；`INVALID_FRAME` 与 `NO_SUBJECT` 不画
  （位移会被误读成形变；两侧都没前景时红图整幅空）。
- 两目录都有 `manifest.json` 时再比**输入血缘**：blend sha / 机位 / 姿势任一不同 → `输入不可比:BLEND|CAM|POSE`，
  数值照报但标注不可比（`shot_turnaround` 现在会写清单，`shot_audit` 也读同一份）。

汇总：`ok / invalid / degenerate / no_subject / missing` 计数；每个 INVALID 只提示「换帧了」，
退出码 0（报告项，不拦截图流程）；没配上任何一对退 4，提醒先确认目录。
"""
from __future__ import annotations

import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402

import argparse
import json
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import shot_diff as D  # noqa: E402


def load_entries(dir_path):
    """读 manifest.json → {file: entry}；没有清单返回 {}（此时不比血缘，只比像素）。"""
    p = os.path.join(dir_path, "manifest.json")
    if not os.path.isfile(p):
        return {}
    try:
        doc = read_json(p)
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


def _shot_key(entry):
    """配对键：`(view, pose, 机位)`。缺 view 或机位（拼图/派生图）返回 None，不参与按参数配对。"""
    if not entry:
        return None
    if not entry.get("view") or not (entry.get("cam") or {}).get("ortho_scale"):
        return None
    return (entry.get("view"), entry.get("pose"), _cam_key(entry))


def match(new_dir, prev_dir, exclude=("_grid",), entries_old=None, entries_new=None):
    """两目录配对：先按文件名（快路径、语义最直白），再用清单 `(view, pose, 机位)` 兜底。

    为什么不是只按文件名（2026-12-07）：二次导出改了 glb 名（`v3.glb` → `v3_fix.glb`），
    `shot_turnaround` 的图为 `<stem>_front.png`，整批配对当场归零、退 4——可两版拍的是
    同一机位同一姿势，清单里写得清清楚楚。配对键应当来自拍摄参数，文件名只是 fallback。

    保守规则：清单键只在**两侧都唯一**时才配上（同 view/pose/机位出现两张图就不猜），
    且只给「文件名没配上」的图找对象——绝不让参数配对覆盖文件名配对的既有结论。
    """
    pairs, missing = [], []
    nd = sorted(f for f in os.listdir(new_dir) if f.lower().endswith(".png"))
    used_prev = set()
    unmatched_new = []
    for name in nd:
        if any(x in name for x in exclude):
            continue
        a = os.path.join(prev_dir, name)      # 改前
        b = os.path.join(new_dir, name)       # 改后
        if os.path.isfile(a):
            pairs.append((name, a, b))
            used_prev.add(name)
        else:
            unmatched_new.append(name)

    e_old = entries_old or {}
    e_new = entries_new or {}
    if e_old and e_new and unmatched_new:
        def keymap(entries, names):
            km = {}
            for n in names:
                k = _shot_key(entries.get(n))
                if k is not None:
                    km.setdefault(k, []).append(n)
            return km

        prev_names = [f for f in sorted(os.listdir(prev_dir))
                      if f.lower().endswith(".png") and f not in used_prev
                      and not any(x in f for x in exclude)]
        k_prev = keymap(e_old, prev_names)
        k_new = keymap(e_new, unmatched_new)
        for k, ns in k_new.items():
            if k not in k_prev:
                continue
            if len(ns) != 1 or len(k_prev[k]) != 1:   # 键不唯一 → 不猜
                continue
            n_new, n_old = ns[0], k_prev[k][0]
            if n_old in used_prev:
                continue
            pairs.append((n_new, os.path.join(prev_dir, n_old), os.path.join(new_dir, n_new)))
            used_prev.add(n_old)
            unmatched_new.remove(n_new)

    missing.extend(sorted(unmatched_new))
    return pairs, missing


def compare_dirs(new_dir, prev_dir, heatmap_dir=None, same_frame_px=1, over=32):
    e_old, e_new = load_entries(prev_dir), load_entries(new_dir)
    pairs, missing = match(new_dir, prev_dir, entries_old=e_old, entries_new=e_new)
    hdir = heatmap_dir or os.path.join(new_dir, "diff")
    rows, counts = [], {"ok": 0, "invalid": 0, "degenerate": 0, "no_subject": 0,
                        "drift": 0, "invalid_input": 0}
    for name, a, b in pairs:
        rep = D.report(a, b, same_frame_px, over)
        v = rep.get("verdict")
        if v == "INVALID_FRAME":
            counts["invalid"] += 1
        elif v == "REPORT_NO_FRAME_CHECK":
            counts["degenerate"] += 1
        elif v == "NO_SUBJECT":
            counts["no_subject"] += 1
        else:
            counts["ok"] += 1
            if rep.get("frame_drift_suspect"):
                counts["drift"] += 1
        if hdir and v not in ("INVALID_FRAME", "NO_SUBJECT"):
            # 不同帧的红图会把位移画成"形变"、无主体的红图是整幅空 → 都不生成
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
    lines = ["SHOTDIFF %d 对（ok=%d invalid=%d degenerate=%d 无主体=%d 疑漂=%d missing=%d 输入不可比=%d）" % (
        c["pairs"], c["ok"], c["invalid"], c["degenerate"], c.get("no_subject", 0),
        c.get("drift", 0), c["missing"], c.get("invalid_input", 0))]
    for row in res["pairs"]:
        rep = row["report"]
        m = rep.get("metrics") or {}
        name = row["name"]
        tag = "可比"
        if rep.get("verdict") == "INVALID_FRAME":
            lines.append("  DIFF %-28s INVALID_FRAME（换帧/换尺寸，数值不采信）" % name)
            continue
        if rep.get("verdict") == "REPORT_NO_FRAME_CHECK":
            tag = "未测帧"
        elif rep.get("verdict") == "NO_SUBJECT":
            tag = "无主体"
        elif rep.get("frame_drift_suspect"):
            tag = "疑漂"
        why = row.get("input_mismatch") or []
        iou_txt = "未测" if m.get("silhouette_iou") is None else "%.4f" % m["silhouette_iou"]
        # 2026-12-07：`REPORT` 的标签从 "OK" 改成 "可比"——报告项没有判定，
        # 终端里打 OK 等于把「测了」读成「过了」，与 docs/1007 §5.4 的纪律冲突。
        lines.append("  DIFF %-28s mean=%.3f over32=%.2f%% max=%.0f iou=%s [%s%s]" % (
            name, m.get("global_mean_abs_diff", 0), m.get("over_ratio", 0) * 100.0,
            m.get("max_abs_diff", 0), iou_txt, tag,
            (" 输入不可比:" + "/".join(why)) if why else ""))
        seams = m.get("seam_candidates") or []
        if seams:
            lines.append("       SEAM %d 处：%s" % (len(seams), "; ".join(
                "%s %dx%d @%s" % (s["axis"], s["len_px"], s["width_px"], s["bbox"]) for s in seams[:3])))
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
