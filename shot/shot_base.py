# -*- coding: utf-8 -*-
"""shot_base.py — 截图基线：把一轮截图冻结成基线，下次出图对着它判「还是不是同一个东西」

    python3 _rigcheck/shot_base.py accept --shots reports/shots/<资产> --name <资产>
    python3 _rigcheck/shot_base.py check  --shots reports/shots/<资产> --name <资产> [--json]

为什么：`shot_track` 只回答「这次和上次差多少」，上次是谁、能不能信、谁批的，全靠人记。
没有基线，截图链永远是「截图日记」——每轮都跟昨天的自己比，`8dbfb5f` 之后再加多少读数都
不进闸门。本模块补的就是这一环：基线是一份**冻结副本 + 指纹**，check 时先验基线没被手改，
再走 `shot_track.compare_dirs`（判据唯一实现，不另造口径）。

与社区对照（docs/1103）：
- `pytest-regressions` 的 `*_expected.png` + `--force-regen` → 本仓的 `accept`（显式接受）；
- odiff 的「退出码表结论、不表好坏」→ check 的 0/1/2/4 分工。

退出码（check）：
  0 = 全部可比（含「无主体」这种两侧一致的退化帧？不：见下）
  1 = 有差异需要人看：疑漂 / INVALID_FRAME / 无主体 / 细缝候选 / 输入不可比 / 本次多了基线里没有的帧
  2 = 基线不可用：不存在，或基线副本被手改（指纹对不上）→ 先重新 accept
  4 = 一张都没配上（目录选错）
"""
from __future__ import annotations

import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402

import argparse
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import datetime as _dt
import hashlib
import json
import os
import shutil
import sys

import shot_track as T  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

DEFAULT_STORE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "reports", "shots_baseline")
RC_OK, RC_DIFF, RC_BAD_BASE, RC_NO_PAIRS = 0, 1, 2, 4


def _sha256(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(chunk), b""):
            h.update(b)
    return h.hexdigest()


def _pngs(dir_path):
    return sorted(f for f in os.listdir(dir_path)
                  if f.lower().endswith(".png") and "_grid" not in f and "_diff" not in f)


def baseline_dir(store, name):
    return os.path.join(store, name)


FRAME_GUARD_SKIP = ("detail", "close", "crop", "probe", "zoom")


def frame_health(path, margin_px=2, min_fill=0.02):
    """单帧健康检查：空图 / 裁边。读 PNG 走 PIL（系统 python 无 bpy），判据走 shotlib.framed。"""
    import numpy as np
    from PIL import Image
    from shotlib import framed
    a = np.asarray(Image.open(path).convert("RGB"), dtype=np.float32) / 255.0
    f = framed(a, margin_px=margin_px)
    if f["empty"] or f["fill"] < min_fill:
        return {"ok": False, "reason": "空图（前景 %.1f%%）" % (f["fill"] * 100), "detail": f}
    if f["touch"]:
        return {"ok": False, "reason": "裁边（触及 %s）" % "/".join(f["touch"]), "detail": f}
    return {"ok": True, "detail": f}


def guard_frames(shots, files, margin_px=2, min_fill=0.02, skip=FRAME_GUARD_SKIP):
    """逐帧体检；文件名含特写/诊断关键字的一律跳过（它们是故意裁边的）。"""
    bad = []
    for f in files:
        if any(k in f.lower() for k in skip):
            continue
        h = frame_health(os.path.join(shots, f), margin_px, min_fill)
        if not h["ok"]:
            bad.append({"file": f, "reason": h["reason"]})
    return bad


def accept(shots, name, store=DEFAULT_STORE, force=False, note="", guard=True):
    """冻结：PNG + manifest.json 抄进基线目录，写 baseline.json（逐帧 sha256 + blend 血缘）。"""
    src = baseline_dir(store, name)
    if os.path.isdir(src) and not force:
        return {"error": "baseline_exists", "path": src}
    entries = T.load_entries(shots)
    files = _pngs(shots)
    if not files:
        return {"error": "no_png", "path": shots}
    if guard:
        # 空图/裁边图绝不能进基线：否则基线本身被污染，后续 check 永远在比「空的漂移」（docs/1165 §5）
        bad = guard_frames(shots, files)
        if bad:
            return {"error": "frame_unhealthy", "path": shots, "bad": bad}
    if os.path.isdir(src):
        shutil.rmtree(src)
    os.makedirs(src)
    frames = []
    for f in files:
        p = os.path.join(shots, f)
        shutil.copy2(p, os.path.join(src, f))
        frames.append({"file": f, "sha256": _sha256(p), "bytes": os.path.getsize(p)})
    mf = os.path.join(shots, "manifest.json")
    if os.path.isfile(mf):
        shutil.copy2(mf, os.path.join(src, "manifest.json"))
    blend = {}
    for e in entries.values():
        b = e.get("blend") or {}
        if b.get("sha"):
            blend = {"sha": b["sha"], "path": b.get("path")}
            break
    meta = {"schema": "shot_baseline/1", "name": name,
            "created": _dt.datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
            "source_dir": os.path.abspath(shots), "blend": blend, "note": note or "",
            "frames": frames}
    with open(os.path.join(src, "baseline.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=1)
    return {"ok": True, "path": src, "frames": len(frames)}


def load_meta(store, name):
    p = os.path.join(baseline_dir(store, name), "baseline.json")
    if not os.path.isfile(p):
        return None, "基线不存在：%s（先跑 accept）" % os.path.dirname(p)
    try:
        return read_json(p), ""
    except (OSError, ValueError) as e:
        return None, "基线不可读：%s" % e


def baseline_stale(store, name, meta):
    """基线副本被手改/丢帧 → 这份基线不能再当判据（同 shot_audit 的 stale 纪律）。"""
    d = baseline_dir(store, name)
    bad = []
    for fr in meta.get("frames") or []:
        p = os.path.join(d, fr.get("file") or "")
        if not os.path.isfile(p):
            bad.append("%s 丢了" % fr.get("file"))
        elif _sha256(p) != fr.get("sha256"):
            bad.append("%s 被改" % fr.get("file"))
    return bad


def check(shots, name, store=DEFAULT_STORE, same_frame_px=1, over=32):
    meta, err = load_meta(store, name)
    if not meta:
        return {"error": "no_baseline", "message": err}
    bad = baseline_stale(store, name, meta)
    if bad:
        return {"error": "baseline_tampered", "message": "基线副本与指纹不符：" + "；".join(bad[:4])}
    res = T.compare_dirs(shots, baseline_dir(store, name),
                         same_frame_px=same_frame_px, over=over)
    c = res["counts"]
    why = []
    if c.get("drift"):
        why.append("疑漂 %d 帧" % c["drift"])
    if c.get("invalid"):
        why.append("换帧/换尺寸 %d 帧" % c["invalid"])
    if c.get("no_subject"):
        why.append("无主体 %d 帧" % c["no_subject"])
    if c.get("degenerate"):
        why.append("退化帧 %d 帧" % c["degenerate"])
    if c.get("invalid_input"):
        why.append("输入血缘变了 %d 帧（blend/机位/姿势）" % c["invalid_input"])
    seams = sum(len([sd for sd in (row["report"].get("metrics") or {}).get("seam_candidates") or []
                     if not sd.get("drift_like")])
                for row in res["pairs"])
    if seams:
        why.append("细缝候选 %d 处（SEAM，裂缝/拔丝一类局部断线）" % seams)
    if res["missing"]:
        why.append("基线里没有 %d 张（新增帧未 accept）" % len(res["missing"]))
    res["baseline"] = {"name": name, "created": meta.get("created"),
                       "blend_sha": (meta.get("blend") or {}).get("sha")}
    res["gate"] = {"verdict": "PASS" if not why else "DIFF", "why": why}
    return res


def text(res):
    if not res.get("pairs"):
        return "BASELINE %s：%s" % (res.get("error") or "无配对", res.get("message") or "")
    g = res["gate"]
    b = res["baseline"]
    head = "BASELINE %s（冻结 %s，blend %s）→ %s" % (
        b["name"], b.get("created"), (b.get("blend_sha") or "无")[:12], g["verdict"])
    body = T.text({k: res[k] for k in ("counts", "pairs", "missing")})
    tail = ("  判据：" + "；".join(g["why"])) if g["why"] else ""
    return head + "\n" + body + tail


def cross_view(shots: str):
    """N 视图自洽（由 view_selfcheck 判；与「同帧比对」互补：它管跨视角、不管时间轴）。"""
    import numpy as np
    from pathlib import Path
    from PIL import Image
    import view_selfcheck as V
    paths, amb, notes = V.resolve_views(Path(shots))
    if not paths:
        extra = "；视图歧义：" + "，".join(f"{k}←{v}" for k, v in amb.items()) if amb else ""
        return 2, "SELFCHECK INPUT_ERROR：目录里没有认得出的视角 PNG" + extra + "（用 --map 点名）"
    masks = {k: V.load_mask(v) for k, v in paths.items()}
    rgbs = {k: np.asarray(Image.open(v).convert("RGB")) for k, v in paths.items()}
    rep = V.apply_ambiguity(V.check(masks, rgbs), amb, notes)
    rc = 1 if rep["n_fail"] else (2 if rep["n_untested"] else 0)
    return rc, V.text(rep)


def main(argv=None) -> int:
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="截图基线：accept 冻结 / check 判定")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("accept", help="把本轮截图冻结为基线")
    a.add_argument("--shots", required=True)
    a.add_argument("--name", default=None)
    a.add_argument("--store", default=DEFAULT_STORE)
    a.add_argument("--force", action="store_true", help="覆盖已有基线（默认拒绝）")
    a.add_argument("--note", default="", help="签字备注：谁、为什么接受这份基线")
    a.add_argument("--no-guard", dest="guard", action="store_false", default=True,
                   help="跳过帧健康检查（空图/裁边可进基线；只在已知要冻结诊断图时用）")
    sg = a.add_mutually_exclusive_group()
    sg.add_argument("--selfcheck", dest="selfcheck", action="store_true", default=True,
                    help="冻结前先过 N 视图自洽（默认开；不过就拒绝冻结）")
    sg.add_argument("--no-selfcheck", dest="selfcheck", action="store_false",
                    help="显式跳过 N 视图自洽（只比同帧，确认视图不齐时自担风险）")
    c = sub.add_parser("check", help="本轮截图 vs 基线")
    c.add_argument("--shots", required=True)
    c.add_argument("--name", default=None)
    c.add_argument("--store", default=DEFAULT_STORE)
    c.add_argument("--json", default=None)
    c.add_argument("--same-frame-px", type=int, default=1)
    c.add_argument("--over", type=int, default=32)
    cg = c.add_mutually_exclusive_group()
    cg.add_argument("--selfcheck", dest="selfcheck", action="store_true", default=True,
                    help="同帧判定之外默认再跑 N 视图自洽（跨视角不一致也判红）")
    cg.add_argument("--no-selfcheck", dest="selfcheck", action="store_false",
                    help="显式跳过 N 视图自洽（只比同帧）")
    ns = ap.parse_args(argv)
    name = ns.name or os.path.basename(os.path.abspath(ns.shots))
    if not os.path.isdir(ns.shots):
        print("INPUT_ERROR 不是目录 %s" % ns.shots)
        return RC_BAD_BASE

    if ns.cmd == "accept":
        if getattr(ns, "selfcheck", False):
            sc, sc_text = cross_view(ns.shots)
            print(sc_text)
            if sc:
                print("BASELINE 拒绝冻结：N 视图自洽不过（先修视图，再冻结基线）")
                return RC_BAD_BASE
        r = accept(ns.shots, name, ns.store, ns.force, ns.note, guard=ns.guard)
        if r.get("error") == "frame_unhealthy":
            bad = r["bad"][:6]
            print("BASELINE 拒绝冻结：%d 帧未过体检" % len(r["bad"]))
            for b in bad:
                print("  × %s：%s" % (b["file"], b["reason"]))
            print("  （确认是故意裁边的诊断图就加 --no-guard，或在文件名里带 detail/close/crop/probe/zoom）")
            return RC_BAD_BASE
        if r.get("error") == "baseline_exists":
            print("BASELINE %s 已存在（%s）；确认要覆盖就加 --force" % (name, r["path"]))
            return RC_BAD_BASE
        if r.get("error"):
            print("BASELINE %s 冻结失败：%s" % (name, r["error"]))
            return RC_BAD_BASE
        print("BASELINE %s 冻结 %d 帧 → %s%s" % (name, r["frames"], r["path"],
                                                ("（签字：" + ns.note + "）") if ns.note else ""))
        return RC_OK

    res = check(ns.shots, name, ns.store, ns.same_frame_px, ns.over)
    if res.get("error"):
        print("BASELINE %s：%s" % (name, res.get("message")))
        if ns.json:
            with open(ns.json, "w", encoding="utf-8") as fh:
                json.dump(res, fh, ensure_ascii=False, indent=1)
        return RC_BAD_BASE if res["error"] in ("no_baseline", "baseline_tampered") else RC_NO_PAIRS
    print(text(res))
    if ns.json:
        with open(ns.json, "w", encoding="utf-8") as fh:
            json.dump(res, fh, ensure_ascii=False, indent=1)
        print("JSON", ns.json)
    if getattr(ns, "selfcheck", False):
        sc, sc_text = cross_view(ns.shots)
        print(sc_text)
        if sc:
            return RC_DIFF if sc == 1 else RC_BAD_BASE
    if not res["counts"]["pairs"]:
        return RC_NO_PAIRS
    return RC_OK if res["gate"]["verdict"] == "PASS" else RC_DIFF


if __name__ == "__main__":
    raise SystemExit(main())
