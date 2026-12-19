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

判词（2026-12-19 锐评整改：所有 tier flags 都参与决策，不再只看 S0 + SHELL_MIXED）：
  `PRIORITY_BLOCKED`       S0 不过（IoU / 对称 / 身高比任一超阈）→ 后面件级判词作废
  `PRIORITY_FAIL`          件级硬违规（OWNER_OFF / R_OVER / SINGLE_BONE_BIG / DECO_ON_EXTREMITY）
  `PRIORITY_NEEDS_SPLIT`   SHELL_MIXED（同壳混装，权重修不好，先拆）
  `PRIORITY_UNTESTED`      没给 silhouette → S0 未测（不是 OK！）
  `PRIORITY_OK`            S0 有依据通过且零违规
退出码：0（OK）/ 1（FAIL、NEEDS_SPLIT）/ 2（BLOCKED、UNTESTED）。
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
try:
    import bpy
except ModuleNotFoundError:      # 纯逻辑可单测
    bpy = None
import numpy as np

from rigcheck_util import ensure_utf8_stdio, parse_kv_argv  # noqa: E402
import shotlib as S  # noqa: E402
from proc_io import write_json  # noqa: E402

REV = 2

SKIN = ("body", "head", "neck", "hand", "foot", "leg", "arm_skin")
INNER = ("cloth_top", "cloth_long", "cloth_in", "under")
OUTER = ("coat", "cloak", "sleeve", "skirt", "cape")
DECO = ("eye", "brow", "lash", "decal")

TIER_R = {"P0": 1.0, "P1": 2.0, "P2": 3.0, "P3": 2.0, "P4": 1.5}


def tier_of(name, n):
    """件名 → 层级。未命中任何词表的件落 P3（饰品默认档，仍按 R≤2.0 与挂点规则判）。"""
    low = name.lower()
    if any(k in low for k in DECO):
        return "P4"
    if any(k in low for k in OUTER):
        return "P2"
    if any(k in low for k in INNER):
        return "P1"
    if any(k in low for k in SKIN):
        return "P0"
    return "P3"


def border_mix(pts, axis, mid, eps=0.01):
    """跨中线比例（纯函数）：沿 axis 距 mid 超过 eps 的两侧顶点，少数侧占比。"""
    left = right = 0
    ax, ay, az = axis
    mx, my, mz = mid
    for p in pts:
        d = (float(p[0]) - mx) * ax + (float(p[1]) - my) * ay + (float(p[2]) - mz) * az
        if d > eps:
            left += 1
        elif d < -eps:
            right += 1
    return min(left, right) / max(1, len(pts))


def side_axis(arm):
    """左右分界方向 + 中点：两髋骨 head 连线（件朝向可能已转 90°，世界 X 不可靠）。
    缺骨架/缺骨 → 回退世界 X + 原点。"""
    if arm is not None:
        try:
            b = arm.data.bones
            l = arm.matrix_world @ b["DEF-thigh.L"].head_local
            r = arm.matrix_world @ b["DEF-thigh.R"].head_local
            vx, vy, vz = l.x - r.x, l.y - r.y, l.z - r.z
            n = (vx * vx + vy * vy + vz * vz) ** 0.5
            if n > 1e-6:
                return ((vx / n, vy / n, vz / n),
                        ((l.x + r.x) / 2.0, (l.y + r.y) / 2.0, (l.z + r.z) / 2.0))
        except Exception:
            pass
    return (1.0, 0.0, 0.0), (0.0, 0.0, 0.0)


def s0_of(silh):
    """S0 骨架/比例（纯函数）：IoU + 对称性 + 身高比，复用 shotlib.regress_fails 唯一判据。
    没给 silhouette → {}；给了但没有任何 IoU 键 → ok=False + untested=True。"""
    if not silh:
        return {}
    clean = {k: v for k, v in silh.items() if v is not None}
    th = float(clean.get("threshold", 0.95))
    has_iou = ("rest_iou" in clean) or ("t_iou" in clean)
    fails = S.regress_fails(clean, th, 1.05) if has_iou else []
    return {"rest_iou": clean.get("rest_iou"), "t_iou": clean.get("t_iou"),
            "rest_scale": clean.get("rest_scale"), "t_scale": clean.get("t_scale"),
            "threshold": th, "fails": fails,
            "ok": bool(has_iou and not fails), "untested": not has_iou}


_TIER_HARD = ("OWNER_OFF", "R_OVER", "SINGLE_BONE_BIG", "DECO_ON_EXTREMITY")


def verdict_of(rows, s0):
    """最终判词（纯函数）：S0 不过 > 件级硬违规 > SHELL_MIXED > S0 未测 > OK。"""
    if s0 and not s0.get("ok"):
        return "PRIORITY_BLOCKED"
    flags = [f for x in rows for f in (x.get("flags") or [])]
    if any(str(f).startswith(_TIER_HARD) for f in flags):
        return "PRIORITY_FAIL"
    if any(f == "SHELL_MIXED" for f in flags):
        return "PRIORITY_NEEDS_SPLIT"
    if not s0:
        return "PRIORITY_UNTESTED"
    return "PRIORITY_OK"


VERDICT_RC = {"PRIORITY_OK": 0, "PRIORITY_FAIL": 1, "PRIORITY_NEEDS_SPLIT": 1,
              "PRIORITY_BLOCKED": 2, "PRIORITY_UNTESTED": 2}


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
    ensure_utf8_stdio()
    opt = parse_kv_argv()
    out_dir = S.outdir(opt.get("out", "/tmp/bind_priority"))
    resp_path = opt.get("response", "")
    silh_path = opt.get("silhouette", "")
    resp = {}
    if resp_path and os.path.exists(resp_path):
        d = read_json(resp_path)
        resp = {p["part"]: p for p in d.get("parts", [])}
    silh = {}
    if silh_path and os.path.exists(silh_path):
        silh = read_json(silh_path)
    arm = next((x for x in bpy.data.objects if x.type == "ARMATURE"), None)
    axis, mid = side_axis(arm)

    rows = []
    for o in meshes():
        n = len(o.data.vertices)
        pts = np.asarray(S.points_each([o]), dtype=float).reshape(-1, 3)
        xs, ys, zs = pts[:, 0].tolist(), pts[:, 1].tolist(), pts[:, 2].tolist()
        xs_min, xs_max = min(xs), max(xs)
        # 横跨中线：两侧都有 ≥15% 的顶点 ⇒ 同壳混装（袖子+前襟这类）
        mix = border_mix(pts, axis, mid)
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

    s0 = s0_of(silh)
    verdict = verdict_of(rows, s0)
    s0_label = ("UNTESTED" if s0.get("untested") else
                ("OK" if s0.get("ok") else ("BLOCKED" if s0 else "NO_SILH")))

    doc = {"schema_rev": REV, "tool_rev": REV, "blend": os.path.abspath(bpy.data.filepath or ""),
           "blend_sha": file_digest(bpy.data.filepath, "sha256", short=12) if bpy.data.filepath else None,
           "skeleton_s0": s0, "verdict": verdict, "parts": rows}
    write_json(os.path.join(out_dir, "priority.json"), doc, indent=1)

    print("PRIORITY s0=%s verdict=%s parts=%d" % (s0_label, verdict, len(rows)))
    for x in rows:
        if not x["flags"]:
            continue
        print("  %-3s %-16s n=%5d %-28s %s" % (
            x["tier"], x["part"], x["n"],
            (x["dominant"] or "-") + ("/%.2f" % x["dominant_share"] if x["dominant_share"] else ""),
            " ".join(x["flags"])))
    print("PRIORITY_OUT %s" % os.path.join(out_dir, "priority.json"))
    return VERDICT_RC[verdict]


if __name__ == "__main__":
    raise SystemExit(main())
