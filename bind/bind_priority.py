# -*- coding: utf-8 -*-
"""bind_priority.py — 绑定对象优先级：先决定"什么必须像、什么允许近似、什么必须不动"，再谈权重

    blender -b x.blend -P _rigcheck/bind_priority.py -- \
        [--response <response.json>] [--silhouette <silhouette.json>] [--out <dir>]

为什么需要它（12-07）：和服外套的袖子和前襟是同壳（`coat_01` n=4625、uv 岛=1），
无论怎么调权重，袖子一动前襟就跟着掀——这时继续讨论"袖子跟不跟臂"是**次序错了**。
优先级的第一个问题不是件，而是**骨架/比例对不对得上源**；第二个问题是**哪些件允许近似**。

层级（按"能不能不完美"排序，而不是按件名字母序）：

  S0 骨架     资产级：rest/T 剪影 vs 源 IoU、身高比 —— 不过则后面所有件级判词作废
  P0 皮肤     body/head/hand/foot/neck —— 必须跟，R≤1.0，不允许 owner_off
  P1 贴身内层 cloth_top*/cloth_long*/内衬 —— R≤2.0，允许带宽
  P2 外层大件 coat/cloak/sleeve/skirt —— 允许带宽更宽（R≤3.0），但**禁止单骨刚性**；
              若同一件横跨中线（袖子+前襟同壳）→ `SHELL_MIXED`，权重修不好，必须先拆
  P3 饰品/花  n<120 或 arm_*/花簇 —— 单骨刚性可接受，只要不飞（R≤2.0）且不独立漂
  P4 装饰     极小件/贴画 —— 允许静止，但必须挂在躯干链上（不能挂手指/脚尖）

判词：`PRIORITY_OK` / `PRIORITY_NEEDS_SPLIT`（有 SHELL_MIXED）/ `PRIORITY_BLOCKED`（S0 不过）。
退出码 0 / 1 / 2，含义与上面对应。
"""
from __future__ import annotations

import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402
from paths_hash import file_digest  # noqa: E402  文件摘要唯一实现

import json
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import numpy as np

from rigcheck_util import ensure_utf8_stdio, parse_kv_argv  # noqa: E402
import shotlib as S  # noqa: E402

ensure_utf8_stdio()
OPT = parse_kv_argv()
OUT = S.outdir(OPT.get("out", "/tmp/bind_priority"))
RESP = OPT.get("response", "")
SILH = OPT.get("silhouette", "")
REV = 1

SKIN = ("body", "head", "neck", "hand", "foot", "leg", "arm_skin")
INNER = ("cloth_top", "cloth_long", "cloth_in", "under")
OUTER = ("coat", "cloak", "sleeve", "skirt", "cape")
DECO = ("eye", "brow", "lash", "decal")

TIER_R = {"P0": 1.0, "P1": 2.0, "P2": 3.0, "P3": 2.0, "P4": 1.5}


def tier_of(name, n):
    low = name.lower()
    if any(k in low for k in DECO):
        return "P4"
    if any(k in low for k in OUTER):
        return "P2"
    if any(k in low for k in INNER):
        return "P1"
    if any(k in low for k in SKIN):
        return "P0"
    if n < 120:
        return "P3"
    return "P3"


def meshes():
    out = []
    for o in bpy.data.objects:
        if o.type != "MESH":
            continue
        if o.name.endswith("_src") or not o.name:
            continue
        out.append(o)
    return out


def main():
    resp = {}
    if RESP and os.path.exists(RESP):
        d = read_json(RESP)
        resp = {p["part"]: p for p in d.get("parts", [])}
    silh = {}
    if SILH and os.path.exists(SILH):
        silh = read_json(SILH)

    rows = []
    for o in meshes():
        n = len(o.data.vertices)
        pts = np.asarray(S.points_each([o]), dtype=float).reshape(-1, 3)
        xs, ys, zs = pts[:, 0].tolist(), pts[:, 1].tolist(), pts[:, 2].tolist()
        xs_min, xs_max = min(xs), max(xs)
        # 横跨中线：两侧都有 ≥15% 的顶点 ⇒ 同壳混装（袖子+前襟这类）
        left = sum(1 for x in xs if x < -0.01)
        right = sum(1 for x in xs if x > 0.01)
        mix = min(left, right) / max(1, n)
        r = resp.get(o.name, {})
        tier = tier_of(o.name, n)
        row = {
            "part": o.name, "n": n, "tier": tier,
            "bbox": {"x": [round(xs_min, 4), round(xs_max, 4)],
                     "y": [round(min(ys), 4), round(max(ys), 4)],
                     "z": [round(min(zs), 4), round(max(zs), 4)]},
            "midline_mix": round(mix, 3),
            "dominant": r.get("dominant"), "dominant_share": r.get("dominant_share"),
            "r": r.get("r"), "p95_mm": r.get("p95_mm"), "owner_off": r.get("owner_off"),
            "flags": [],
        }
        if tier == "P2" and mix >= 0.15:
            row["flags"].append("SHELL_MIXED")
        if tier == "P0" and r.get("owner_off"):
            row["flags"].append("OWNER_OFF")
        if r.get("r") is not None and r["r"] > TIER_R[tier]:
            row["flags"].append("R_OVER(%.2f>%.2f)" % (r["r"], TIER_R[tier]))
        if tier == "P2" and (r.get("dominant_share") or 0) >= 0.90 and n >= 500:
            row["flags"].append("SINGLE_BONE_BIG")
        if tier == "P4" and (r.get("dominant") or "") and (
                "pinky" in r["dominant"] or "toe" in r["dominant"]):
            row["flags"].append("DECO_ON_EXTREMITY")
        rows.append(row)

    order = {"P0": 0, "P1": 1, "P2": 2, "P3": 3, "P4": 4}
    rows.sort(key=lambda x: (order[x["tier"]], -x["n"]))

    s0 = {}
    if silh:
        rest = silh.get("rest_iou")
        tpose = silh.get("t_iou")
        th = silh.get("threshold", 0.95)
        s0 = {"rest_iou": rest, "t_iou": tpose, "threshold": th,
              "ok": bool(rest is not None and tpose is not None and min(rest, tpose) >= th)}
    mixed = [x["part"] for x in rows if "SHELL_MIXED" in x["flags"]]
    if s0 and not s0["ok"]:
        verdict = "PRIORITY_BLOCKED"
    elif mixed:
        verdict = "PRIORITY_NEEDS_SPLIT"
    else:
        verdict = "PRIORITY_OK"

    doc = {"schema_rev": REV, "tool_rev": REV, "blend": os.path.abspath(bpy.data.filepath or ""),
           "blend_sha": file_digest(bpy.data.filepath, "sha256", short=12) if bpy.data.filepath else None,
           "skeleton_s0": s0, "verdict": verdict, "parts": rows}
    with open(os.path.join(OUT, "priority.json"), "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)

    print("PRIORITY s0=%s verdict=%s parts=%d" % (
        "OK" if s0.get("ok") else ("BLOCKED" if s0 else "NO_SILH"), verdict, len(rows)))
    for x in rows:
        if not x["flags"]:
            continue
        print("  %-3s %-16s n=%5d %-28s %s" % (
            x["tier"], x["part"], x["n"],
            (x["dominant"] or "-") + ("/%.2f" % x["dominant_share"] if x["dominant_share"] else ""),
            " ".join(x["flags"])))
    print("PRIORITY_OUT %s" % os.path.join(OUT, "priority.json"))
    return {"PRIORITY_OK": 0, "PRIORITY_NEEDS_SPLIT": 1, "PRIORITY_BLOCKED": 2}[verdict]


if __name__ == "__main__":
    raise SystemExit(main())
