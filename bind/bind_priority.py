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
import tempfile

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
from core import shotlib as S  # noqa: E402
from bind import bind_scope as bs  # noqa: E402  骨架/网格/辅助件作用域唯一实现
from proc_io import write_json  # noqa: E402

REV = 2

SKIN = ("body", "head", "neck", "hand", "foot", "leg", "arm_skin")
INNER = ("cloth_top", "cloth_long", "cloth_in", "under")
OUTER = ("coat", "cloak", "sleeve", "skirt", "cape")
DECO = ("eye", "brow", "lash", "decal")
ACCESSORY = ("arm_", "flower", "floral", "accessor", "ornament", "ribbon", "bow", "pin", "花", "饰")
TINY_VERTS = 20

TIER_R = {"P0": 1.0, "P1": 2.0, "P2": 3.0, "P3": 2.0, "P4": 1.5}


def tier_of(name, n):
    """件名/顶点数 → 层级：P4 贴画或极小件(<20v)；已知大件按词表；其余饰品/花簇落 P3。"""
    low = str(name).lower()
    if any(k in low for k in DECO) or int(n) < TINY_VERTS:
        return "P4"
    if any(k in low for k in OUTER):
        return "P2"
    if any(k in low for k in INNER):
        return "P1"
    if any(k in low for k in SKIN):
        return "P0"
    # P3 饰品/花簇（arm_*/flower 等）与未命中词表的件同档：刚性可接受，仍受 R≤2.0 约束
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
    """最终判词（纯函数）：S0 不过 > 件级硬违规 > SHELL_MIXED > S0 未测 > OK。

    s0 带 untested=True（给了 silhouette 但没有 IoU 键）时没有可判事实，不许当成
    BLOCKED；件级硬违规仍优先于 UNTESTED，保证真实缺陷不被「未测」掩盖。
    """
    if s0 and not s0.get("ok") and not s0.get("untested"):
        return "PRIORITY_BLOCKED"
    flags = [f for x in rows for f in (x.get("flags") or [])]
    if any(str(f).startswith(_TIER_HARD) for f in flags):
        return "PRIORITY_FAIL"
    if any(f == "SHELL_MIXED" for f in flags):
        return "PRIORITY_NEEDS_SPLIT"
    if not s0 or s0.get("untested"):
        return "PRIORITY_UNTESTED"
    return "PRIORITY_OK"


def s0_label_of(s0):
    """CLI 展示用 S0 标签：与 verdict_of 同一口径（untested 优先于 blocked）。"""
    if not s0:
        return "NO_SILH"
    if s0.get("untested"):
        return "UNTESTED"
    return "OK" if s0.get("ok") else "BLOCKED"


def load_optional_input(path, reader):
    """可选 JSON 输入：没给路径 → {}；给了但文件不存在 → 明确 FileNotFoundError，
    拼错路径不再静默当「没给 silhouette」误导成 UNTESTED。"""
    if not path:
        return {}
    if not os.path.isfile(path):
        raise FileNotFoundError("输入文件不存在：%s" % path)
    d = reader(path)
    if not isinstance(d, dict):
        raise ValueError("输入文件顶层不是对象：%s" % path)
    return d


def input_record(path):
    """输入文件来源记录（完整 64 位 sha256）；未给路径返回 None。"""
    if not path:
        return None
    return {"path": os.path.abspath(path), "sha256": file_digest(path, "sha256")}


VERDICT_RC = {"PRIORITY_OK": 0, "PRIORITY_FAIL": 1, "PRIORITY_NEEDS_SPLIT": 1,
              "PRIORITY_BLOCKED": 2, "PRIORITY_UNTESTED": 2}


def meshes():
    out = []
    for o in bpy.data.objects:
        if o.type != "MESH":
            continue
        if o.name.endswith("_src") or not o.name or bs.is_helper_mesh(o):
            continue
        out.append(o)
    return out


def main():
    ensure_utf8_stdio()
    opt = parse_kv_argv()
    out_dir = S.outdir(opt.get("out", os.path.join(tempfile.gettempdir(), "bind_priority")))
    resp_path = opt.get("response", "")
    silh_path = opt.get("silhouette", "")
    try:
        resp_raw = load_optional_input(resp_path, read_json)
        silh = load_optional_input(silh_path, read_json)
    except (OSError, ValueError) as e:
        print("PRIORITY 输入读取失败：%s" % e, file=sys.stderr)
        return 2
    resp = {p["part"]: p for p in resp_raw.get("parts", [])}
    arm = (bs.pick_primary_armature(bpy.data.objects)
           or next((x for x in bpy.data.objects if x.type == "ARMATURE"), None))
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
    s0_label = s0_label_of(s0)

    doc = {"schema_rev": REV, "tool_rev": REV, "blend": os.path.abspath(bpy.data.filepath or ""),
           "blend_sha": file_digest(bpy.data.filepath, "sha256", short=12) if bpy.data.filepath else None,
           "blend_sha256": file_digest(bpy.data.filepath, "sha256") if bpy.data.filepath else None,
           "inputs": {"response": input_record(resp_path), "silhouette": input_record(silh_path)},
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
