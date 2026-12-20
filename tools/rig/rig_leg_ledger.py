# -*- coding: utf-8 -*-
"""rig_leg_ledger.py — 网格腿长与骨骼腿长对账：髋关节到底有没有落在腿上。

**为什么有它**（2026-12-12 用户的原问题）：
「我们没有算过腿长、腿粗、腿根、多角色腿比例对比吗，担心你一直花时间在错误的
骨架上，没考虑到网格腿长与骨骼腿长打架的问题。」

这个问题以前问不出来，因为两条腿长从来没有被放在同一把尺子上：
  · 网格侧只知道**裆高**（`body_metrics.leg_columns`），不知道骨架在哪；
  · 骨骼侧只知道 `DEF-thigh.head_z`，不知道网格的裆在哪；
  · 于是「骨在腹腔里」和「腿本来就短」在读数上长得一模一样。

本工具把两者放进同一坐标系**直接相减**，判据只有一个数：

    hip_crotch = (DEF-thigh.L.head_z − 网格裆高) / H

这是**不依赖角色画风**的：不管腿多长多短、身高多少，髋关节都应该在裆线以上
一段固定比例处。人体测量把它钉在 0.06H 附近：

  · 股骨头中心（髋关节旋转中心）≈ 0.53 H
  · 会阴高 / 裆高 ≈ 0.44–0.47 H（中国标准 0.470；AIST 男 0.447 / 女 0.436）
  · 差值 ≈ 0.06 H，带 ±0.02 → 判据带 [0.04, 0.08] H

于是两种原先分不开的病，现在分开了：
  · `hip_crotch` 在带内，但 `leg_pct_H` 偏小 → **这个件本来就短腿**（Tripo 生成比例），
    骨架没错，改骨架只会把错位做出来；
  · `hip_crotch` 超上限 → **髋关节在腹腔里**（腿根没对准），这时腿再长也不对；
  · `hip_crotch` 低于下限 → **髋关节掉了**（骨腿比网格腿短），抬腿会带不动腿根。

用法：
    blender -b -P tools/rig/rig_leg_ledger.py -- <blend> [--json out.json] [--tol 0.02]
    blender -b -P tools/rig/rig_leg_ledger.py -- <src.obj> --ref [--json out.json]

    --ref  参考件模式：只吃**未绑定源网格**（用户口径：参考件不碰绑定），只出网格侧比例。

口径与已知边界：
  · 网格侧用**全件顶点**（含衣）量 z 范围——身高口径与 `body_metrics` 一致。
  · 裆高：逐 z 切片找「左右两簇 + 中间空隙」，空隙宽度必须落在 `--gap-mm`
    （默认 20–90mm，真人双腿间距带）。**这一条专门挡裙子**：裙摆左右两簇的
    空隙通常是 0.15H 以上，会被上限排除，于是「这条裙子没有腿」判成 NO_LEGS
    而不是量出一个假裆高。
  · 判据用 `hip_crotch`（纯髋−裆），不用脚底：脚趾穿地（`z_min < 0`）很常见，
    把脚底卷进来会让每个件都偏一点。
  · 左右腿取 L 侧报数，R 侧同时对账，`asym_mm` 给出左右差（骨链左右不对称是另一类病）。
"""
import bpy
import json
import math
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
_TOOL_ROOT = os.path.dirname(os.path.dirname(HERE))
for _p in (_TOOL_ROOT, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)
from paths_hash import REPO_ROOT, TOOL_REPO_ROOT  # noqa: E402  工具根/主仓根唯一来源
ROOT = str(TOOL_REPO_ROOT)
from proc_io import write_json  # noqa: E402
from core.cli import payload as _argv  # noqa: E402
from core.weight import group_name_map  # noqa: E402

BAND = (0.04, 0.08)          # hip_crotch / H 的生理带（股骨头 0.53H − 裆 0.47H ≈ 0.06H）
GAP_MM = (20.0, 90.0)        # 双腿间距带；超出上限的一律当「不是腿」（裙子/裙摆）
LEG_TOKENS = ("thigh", "shin", "foot", "toe", "足", "ひざ")   # 后半段是 MMD/PMX 标准骨名
LEG_SKIP = ("ik", "dummy", "shadow", "捩", "twist", "mmd_")   # IK/影子骨，以及 mmd_tools 的
#   mmd_edge_scale（权重恒为 1.0）——它当「最大权重组」时会把每个顶点都吃走，
#   于是 PMX 的腿组读出 0 个顶点（2026-12-12 实测 14590/14590 顶点全被它抢走）
SPILL_BAND = (0.0, 0.03)     # 腿骨权重上界 − 髋关节，允许 0–3%H 的过渡带
PHYS_HIP = 0.53              # 股骨头中心 / 身高（人体测量经典值；会阴高 0.44–0.47 之上约 0.06）
ANKLE_BAND = (0.015, 0.080)  # 踝高/H 的**实测**带：MMD 成品 7 个模型落在 0.016–0.078。
                             # 真人内踝 0.039/外踝 0.050 不能直接套 ACG 件——初音 0.063、
                             # 芭芭拉 0.046、丛雨(月鸢) 0.044 都超真人上限，说明 ACG 踝骨
                             # 普遍比真人高。旧带 [0.025,0.055] 会把正常件判 TOO_HIGH。
MMD_ROOT = os.path.join(str(REPO_ROOT), "upstream", "blender_mmd_tools")
# 7 个 MMD 成品实测（2026-12-12，PMX 标准骨 足/ひざ/足首）：
#   hip/H   0.5001–0.5415  中位 0.5305
#   knee/H  0.2841–0.3156  中位 0.3000
#   thigh/H 0.1986–0.2542  中位 0.2340
#   shin/H  0.2231–0.2677  中位 0.2373
#   ankle/H 0.0164–0.0784  中位 0.0626（极散，所以踝只能宽判）
GIRTH_N_MAX = 250          # 单腿单截面顶点数上限；超了说明裙/衣混进腿组（初音 46、
#   芭芭拉偶像裙 180、koharu 大腿中段 137 但膝 193 已近上限）
MMD_HIP_MEDIAN = 0.5305
MMD_THIGH_MEDIAN = 0.2340


def _meshes():
    return [o for o in bpy.data.objects if o.type == "MESH" and o.data.vertices]


def _world_z(o, v):
    return (o.matrix_world @ v.co).z


def _world_y(o, v):
    return (o.matrix_world @ v.co).y


def _z_range(objs):
    zs = [_world_z(o, v) for o in objs for v in o.data.vertices]
    return min(zs), max(zs)


def crotch_scan(objs, z0, z1, step=0.004, gap_mm=GAP_MM, band=(0.28, 0.56)):
    """逐 z 切片找双腿分叉：两簇之间要有空隙，且空隙宽度落在 gap_mm 里。

    返回 (crotch_z, gap_mm, slices)；找不到给 (None, None, slices)。
    空隙判据要**按 y 排序后找最大间隔**，不能按聚类——裙摆是一整圈，
    聚类会把它切成若干等分，恰好也能凑出「间距」。
    """
    lo = z0 + band[0] * (z1 - z0)
    hi = z0 + band[1] * (z1 - z0)
    z = lo
    hits = []
    n = 0
    while z <= hi:
        ys = []
        for o in objs:
            mw = o.matrix_world
            for v in o.data.vertices:
                c = mw @ v.co
                if abs(c.z - z) <= step:
                    ys.append(c.y)
        n += 1
        if len(ys) >= 8:
            ys.sort()
            best, at = 0.0, None
            for i in range(len(ys) - 1):
                g = ys[i + 1] - ys[i]
                if g > best:
                    best, at = g, 0.5 * (ys[i] + ys[i + 1])
            gw = best * 1000.0
            # 空隙两侧都要有实体（落在 y 中段才算「腿间」，贴边的是外轮廓）
            if at is not None and gap_mm[0] <= gw <= gap_mm[1]:
                span = ys[-1] - ys[0]
                mid = (ys[-1] + ys[0]) * 0.5
                if span > 1e-6 and abs(at - mid) < 0.25 * span:
                    hits.append((z, gw))
        z += 0.005
    if not hits:
        return None, None, n
    zc, gw = max(hits, key=lambda t: t[0])
    return zc, gw, n


def leg_cover(objs, z0, z1, lo=(0.27, 0.36), base=(0.15, 0.25)):
    """腿部区间有没有被衣件包住。

    判据：`lo` 段的围长中位数 / `base` 段的中位数。裙摆是**整圈**布料，
    腿只有两条柱，围长会差 3 倍以上。

    为什么必须先判这个：裙摆包住腿以后，任何按「切片找双腿分叉」的裆高检测
    都会把**裙摆下缘**当成裆线（实测 koharu_dessert：0.28–0.56H 带了 14 个切片
    全满足「中间有 20–90mm 空隙」——它量到的是前后裙片之间的缝，不是两腿之间）。
    这种读数看起来精确到 0.1mm，其实是无意义数字，比不出数更坏。
    """
    from tools.body import body_metrics as BM

    def perim(band):
        vals = []
        for i in range(11):
            z = z0 + (band[0] + (band[1] - band[0]) * i / 10.0) * (z1 - z0)
            pts = []
            for o in objs:
                mw = o.matrix_world
                for v in o.data.vertices:
                    c = mw @ v.co
                    if abs(c.z - z) <= 0.006:
                        pts.append((c.x, c.y))
            if len(pts) >= 6:
                vals.append(BM.hull_perim(pts) * 1000)
        vals.sort()
        return vals[len(vals) // 2] if vals else 0.0

    a, b = perim(base), perim(lo)
    return (b / a if a else 0.0), a, b


def leg_vertex_cloud(objs, min_w=0.5):
    """腿组顶点的世界坐标。归属规则与 `weight_leg_group` 完全一致，只是保留每个点。"""
    pts = []
    for o in objs:
        vg = group_name_map(o)
        if not vg:
            continue
        mw = o.matrix_world
        for v in o.data.vertices:
            if not v.groups:
                continue
            cand = [g for g in v.groups
                    if not any(x in vg.get(g.group, "").lower() for x in LEG_SKIP)]
            if not cand:
                continue
            b = max(cand, key=lambda g: g.weight)
            if b.weight < min_w:
                continue
            nm = vg.get(b.group, "")
            if not any(t in nm.lower() for t in LEG_TOKENS):
                continue
            c = mw @ v.co
            pts.append((c.x, c.y, c.z, nm))
    return pts


def girth_at(pts, z, band, side=None):
    """某高度上单腿截面周长。side 为空时两侧都试，取点数多的那侧。

    **周长算法走 core.proportions.section_girth，不在这里自己写**：那份实现按 5°
    角分箱取最大半径，再对轮廓点求凸包周长；少于 60% 的分箱有样本时直接返回空。
    （2026-12-12 摸排发现：18 个脚本各自实现过围长，而 core 里早有这版且更稳——
    单薄切片缺角时，角度排序会把相邻点连成一根很长的弦，读数在 390..515 之间跳。）

    **判读数可信不看周长本身，看点数**：裙子/长衣一旦有顶点落进腿组，
    截面就会从腿变成「腿+裙」的大环（koharu 踝上 734 点 → 2545mm）。
    """
    from core import proportions as P
    best = (None, 0, side)
    for s in ((side,) if side in (1, -1) else (1, -1)):
        sub = [p for p in pts if abs(p[2] - z) <= band and p[0] * s > 0]
        if len(sub) < 8 or len(sub) <= (best[1] or 0):
            continue
        cx = sum(p[0] for p in sub) / len(sub)
        cy = sum(p[1] for p in sub) / len(sub)
        per = P.leg_section_girth(sub, z, center=(cx, cy), half=band)
        if per > 0:
            best = (per, len(sub), s)
    return best


def girth_verdict(n, pct=None, limit=GIRTH_N_MAX, cap=0.45):
    """两条都要过：顶点数不超上限，且围长不超过 0.45H。

    只看点数会漏（koharu 大腿中段只有 137 点，但 137 个点散在一个大环上，
    量出 789mm=0.66H）。只看围长会误杀（芭芭拉大腿根 0.346H 是粗腿不是脏数据）。
    """
    if not n:
        return "NO_DATA"
    if n > limit:
        return "CONTAMINATED"
    if pct is not None and pct > cap:
        return "CONTAMINATED"
    return "OK"


def weight_leg_group(objs, min_w=0.5):
    """按「每顶点最大权重骨」分组，返回腿组。

    这是**绕过裙子**的唯一干净办法：裙子顶点归 skirt/hips，腿顶点归 thigh/shin/foot，
    两者在权重空间里本来就不挨着。几何切片做不到这件事——它只看得见表面。

    收 `best.weight >= min_w` 的顶点（擦边顶点归属不稳，不收）。

    **它测的不是物理真值，是「绑定自己认为腿到哪」**：权重画错的地方，这里跟着错。
    但那正是要检验的东西——腿骨权重爬到髋关节以上，就说明腿根没对准，
    不需要知道网格真腿根在哪。
    """
    from collections import defaultdict
    grp = defaultdict(lambda: {"z": [], "n": 0})
    tot = 0
    for o in objs:
        vg = group_name_map(o)
        if not vg:
            continue
        mw = o.matrix_world
        for v in o.data.vertices:
            if not v.groups:
                continue
            tot += 1
            # **先剔再取最大**：mmd_tools 给每个顶点塞了 mmd_edge_scale（权重恒 1.0）
            # 和 mmd_vertex_order，先取 max 会永远选中它们，腿组读出 0 个顶点。
            cand = [g for g in v.groups
                    if not any(x in vg.get(g.group, "").lower() for x in LEG_SKIP)]
            if not cand:
                continue
            best = max(cand, key=lambda g: g.weight)
            if best.weight < min_w:
                continue
            key = vg.get(best.group, "").split(".")[0]
            if any(t in key.lower() for t in LEG_TOKENS):
                d = grp[key]
                d["z"].append((mw @ v.co).z)
                d["n"] += 1
    out = {}
    for k, d in grp.items():
        if d["z"]:
            out[k] = {"n": d["n"], "z_min": min(d["z"]), "z_max": max(d["z"])}
    return out, tot


def spill_verdict(pct, mm=0.0, band=SPILL_BAND):
    """腿骨权重上界 − 髋关节，单位 H。0–3% 是正常过渡带（LBS 混合），超出即错位。

    **归因方向**（2026-12-12 实测修正）：超上限时不一定是「权重画高了」。
    koharu 五版一致地给出 +7.5%H，而权重上界 646.3mm = 0.544H 恰好贴着生理髋 0.53H——
    所以那里的权重是对的，**是骨架的髋关节放低了 72mm（0.469H vs 0.53H）**。
    判词必须指出是骨架低，不能反过来说权重脏，否则修的地方会反。
    """
    if pct > band[1]:
        return "HIP_BONE_LOW", ("骨架髋关节比腿骨权重上界低 %.1f%%H（%.0fmm）——"
                                "网格与权重认的腿根在骨髋之上，抬腿带不动腿根" % (pct * 100, mm))
    if pct < band[0] - 0.02:
        return "WEIGHT_SHORT", ("腿骨权重上界低于髋关节 %.1f%%H——腿根下方有骨头管不到的空带"
                                % (-pct * 100))
    return "WEIGHT_OK", "腿骨权重上界与髋关节对齐"


def cover_verdict(ratio, limit=2.5):
    """裙摆覆盖判定（纯函数，可单测）。返回 (是否被覆盖, 说明)。"""
    if ratio >= limit:
        return True, ("腿部区间围长是基线段 %.1f 倍（裙摆整圈包住腿），裆高与膝高都不可测。"
                      "要量腿长请用未穿裙的素体源网格（--ref）。" % ratio)
    return False, ""


def ankle_verdict(pct, band=ANKLE_BAND):
    """踝骨高 / H。带用 **MMD 成品实测**（0.016–0.078，中位 0.063），不用真人内踝 0.039。
    真人值只能当参考：ACG 件的踝骨普遍比真人高，套真人带会把正常件判死。"""
    lo, hi = band[0] * 100, band[1] * 100
    if pct < band[0]:
        return "ANKLE_TOO_LOW", "踝骨低于 %.1f%%H（脚踝陷进脚里）" % lo
    if pct > band[1]:
        return "ANKLE_TOO_HIGH", "踝骨高于 %.1f%%H（脚踝浮起、脚掌被拉长）" % hi
    return "ANKLE_OK", "踝骨高度落在 MMD 成品实测带内（%.1f–%.1f%%H）" % (lo, hi)


def _bone_map(arms):
    out = {}
    for a in arms:
        for b in a.data.bones:
            h = a.matrix_world @ b.head_local
            t = a.matrix_world @ b.tail_local
            out[b.name] = (h.z, t.z)
    return out


def _pick(bm, names):
    for nm in names:
        if nm in bm:
            return nm, bm[nm]
    return None, None


def measure_blend(path, tol=0.02):
    objs = _meshes()
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    z0, z1 = _z_range(objs)
    H = z1 - z0
    r = {"kind": "blend", "path": path, "H_mm": round(H * 1000, 1),
         "z_min_mm": round(z0 * 1000, 1), "z_max_mm": round(z1 * 1000, 1),
         "n_mesh": len(objs), "n_arm": len(arms), "band": list(BAND), "tol": tol}
    ratio, pa, pb = leg_cover(objs, z0, z1)
    r["cover_ratio"] = round(ratio, 2)
    r["cover_perim_mm"] = [round(pa, 1), round(pb, 1)]
    covered, why = cover_verdict(ratio)
    if covered:
        # 腿部被衣件包住：几何裆/膝不可测。但**权重分组不受影响**——裙子顶点归 skirt/hips，
        # 腿顶点归 thigh/shin/foot，两者在权重空间里本来就不挨着。所以覆盖时改出权重读数。
        bm = _bone_map(arms)
        r["geometry_verdict"] = "LEG_COVERED"
        r["geometry_why"] = why
        wg, tot = weight_leg_group(objs)
        nh, hv = _pick(bm, ["DEF-thigh.L", "ORG-thigh.L", "thigh.L", "足.L"])
        if wg and hv:
            top = max(d["z_max"] for d in wg.values())
            hip = hv[0]
            spill = top - hip
            wv, wwhy = spill_verdict(spill / H, spill * 1000)
            r["weight"] = {
                "groups": {k: {"n": d["n"], "z_min_mm": round(d["z_min"] * 1000, 1),
                               "z_max_mm": round(d["z_max"] * 1000, 1)}
                           for k, d in sorted(wg.items())},
                "weighted_verts": tot,
                "leg_top_z_mm": round(top * 1000, 1),
                "hip_z_mm": round(hip * 1000, 1),
                "spill_mm": round(spill * 1000, 1),
                "spill_pct_H": round(spill / H, 4),
                "hip_pct_H": round((hip - z0) / H, 4),
                "hip_vs_phys_mm": round((hip - (z0 + PHYS_HIP * H)) * 1000, 1),
                "verdict": wv, "why": wwhy}
            r["verdict"] = wv
            r["why"] = wwhy
        else:
            r["verdict"] = "LEG_COVERED"
            r["why"] = why
        na2, avv = _pick(bm, ["DEF-foot.L", "ORG-foot.L", "foot.L", "足首.L"])
        if avv:
            av = avv[0]
            r["ankle"] = {"z_mm": round(av * 1000, 1),
                          "pct_H": round((av - z0) / H, 4),
                          "floor_gap_mm": round((av - z0) * 1000, 1)}
            v, why = ankle_verdict((av - z0) / H)
            r["ankle"]["verdict"] = v
            r["ankle"]["why"] = why
        return r

    zc, gw, n = crotch_scan(objs, z0, z1)
    if zc is None:
        r["verdict"] = "NO_LEGS"
        r["why"] = "找不到双腿分叉（空隙不在 20–90mm 带内）——多半是裙/裤件或单品"
        r["slices"] = n
        return r
    r["slices"] = n
    r["mesh"] = {"crotch_z_mm": round(zc * 1000, 1),
                 "crotch_pct_H": round((zc - z0) / H, 4),
                 "gap_mm": round(gw, 1),
                 "ankle_z_mm": round(z0 * 1000, 1),
                 "leg_mm": round((zc - z0) * 1000, 1),
                 "leg_pct_H": round((zc - z0) / H, 4)}

    bm = _bone_map(arms)
    sides = {}
    for s in ("L", "R"):
        nh, hv = _pick(bm, ["DEF-thigh.%s" % s, "ORG-thigh.%s" % s, "thigh.%s" % s])
        nk, kv = _pick(bm, ["DEF-shin.%s" % s, "ORG-shin.%s" % s, "shin.%s" % s])
        na, av = _pick(bm, ["DEF-foot.%s" % s, "ORG-foot.%s" % s, "foot.%s" % s])
        if not (hv and kv and av):
            continue
        sides[s] = {"hip_bone": nh, "hip_z": hv[0], "knee_z": kv[0], "ankle_z": av[0]}
    if not sides:
        r["verdict"] = "NO_BONE"
        r["why"] = "没有 DEF-thigh/shin/foot（未绑定件请用 --ref）"
        return r

    for s, d in sides.items():
        d["upper_leg_mm"] = round((d["hip_z"] - d["knee_z"]) * 1000, 1)
        d["lower_leg_mm"] = round((d["knee_z"] - d["ankle_z"]) * 1000, 1)
        d["leg_mm"] = round((d["hip_z"] - d["ankle_z"]) * 1000, 1)
        d["leg_pct_H"] = round((d["hip_z"] - d["ankle_z"]) / H, 4)
        d["hip_crotch_mm"] = round((d["hip_z"] - zc) * 1000, 1)
        d["hip_crotch_pct_H"] = round((d["hip_z"] - zc) / H, 4)
        d["ankle_vs_floor_mm"] = round((d["ankle_z"] - z0) * 1000, 1)
        d.pop("hip_bone")
    r["bone"] = {s: {k: v for k, v in d.items() if not k.endswith("_z")}
                 for s, d in sides.items()}

    L, R = sides.get("L"), sides.get("R")
    ref = L or R
    hc = ref["hip_crotch_pct_H"]
    lo, hi = BAND[0] - tol, BAND[1] + tol
    if hc > hi:
        v, why = "HIP_TOO_HIGH", "髋关节在裆线以上太多——腿根没对准，骨在腹腔里"
    elif hc < lo:
        v, why = "HIP_TOO_LOW", "髋关节低于裆线该在的位置——骨腿比网格腿短，抬腿带不动腿根"
    else:
        v, why = "IN_BAND", "髋关节与裆线的相对位置正常"
    r["verdict"] = v
    r["why"] = why
    r["hip_crotch_pct_H"] = hc
    r["hip_crotch_mm"] = ref["hip_crotch_mm"]
    if L and R:
        r["asym_mm"] = round(abs(L["hip_z"] - R["hip_z"]) * 1000, 1)
    return r


_MMD_READY = [False]


def _ensure_mmd():
    """启用仓库自带的 mmd_tools（bpyenv 无 pip，opencc 用桩顶掉——不转繁简正是我们要的）。"""
    if _MMD_READY[0]:
        return  # register 只能调一次，第二次会 ValueError: already registered
    if "opencc" not in sys.modules:
        m = types.ModuleType("opencc")

        class _OC(object):
            def __init__(self, *a, **k):
                pass

            def convert(self, s):
                return s

        m.OpenCC = _OC
        sys.modules["opencc"] = m
    if MMD_ROOT not in sys.path:
        sys.path.insert(0, MMD_ROOT)
    import mmd_tools
    mmd_tools.register()
    _MMD_READY[0] = True


def _load_ref(path):
    """把参考件真正读进场景。**旧版没有这一步**：measure_ref 直接读当前场景，
    于是量到的是 Blender 启动时的默认立方体（H=2000mm），读数全是假的。"""
    ext = os.path.splitext(path)[1].lower()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if ext == ".obj":
        bpy.ops.wm.obj_import(filepath=path)
    elif ext in (".pmx", ".pmd"):
        _ensure_mmd()
        bpy.ops.mmd_tools.import_model(filepath=path, scale=0.08,
                                       types={"MESH", "ARMATURE"}, clean_model=True)
    elif ext == ".blend":
        bpy.ops.wm.open_mainfile(filepath=path)
    else:
        raise SystemExit("LEG --ref 只认 .obj/.pmx/.blend，拿到 %r" % ext)


def measure_ref(path, tol=0.02):
    """参考件：未绑定源网格，只出网格侧比例（用户口径：参考件不碰绑定）。"""
    objs = _meshes()
    z0, z1 = _z_range(objs)
    H = z1 - z0
    r = {"kind": os.path.splitext(path)[1].lstrip(".").lower(), "path": path,
         "H_mm": round(H * 1000, 1), "ref": True}
    # 骨侧比例先出：MMD 成品（PMX）带标准骨 足/ひざ/足首，未绑定 blend 也可能带骨架。
    # 覆盖判定只挡「网格裆高」，挡不住骨侧——这正是能跨模型对比的原因。
    bm = _bone_map([o for o in bpy.data.objects if o.type == "ARMATURE"])
    _, hv = _pick(bm, ["DEF-thigh.L", "ORG-thigh.L", "thigh.L", "足.L"])
    _, kv = _pick(bm, ["DEF-shin.L", "ORG-shin.L", "shin.L", "ひざ.L"])
    _, av = _pick(bm, ["DEF-foot.L", "ORG-foot.L", "foot.L", "足首.L"])
    if hv:
        b = {"hip_pct_H": round((hv[0] - z0) / H, 4)}
        if kv:
            b["knee_pct_H"] = round((kv[0] - z0) / H, 4)
            b["thigh_pct_H"] = round((hv[0] - kv[0]) / H, 4)
        if av:
            b["ankle_pct_H"] = round((av[0] - z0) / H, 4)
            if kv:
                b["shin_pct_H"] = round((kv[0] - av[0]) / H, 4)
        r["bones"] = b
    cloud = leg_vertex_cloud(objs)
    if cloud and hv and kv and av:
        gh = {}
        sites = (("thigh_root", hv[0] - 0.06 * H), ("thigh_mid", (hv[0] + kv[0]) / 2),
                 ("knee", kv[0]), ("calf", kv[0] - 0.33 * (kv[0] - av[0])),
                 ("ankle_up", av[0] + 0.05 * H))
        for key, z in sites:
            per, n, s = girth_at(cloud, z, 0.025 * H)
            gh[key] = ({"pct_H": round(per / H, 4), "mm": round(per * 1000, 1),
                        "n": n, "verdict": girth_verdict(n, per / H)} if per else
                       {"n": n, "verdict": girth_verdict(n)})
        r["girth"] = gh
    ratio, pa, pb = leg_cover(objs, z0, z1)
    r["cover_ratio"] = round(ratio, 2)
    r["cover_perim_mm"] = [round(pa, 1), round(pb, 1)]
    covered, why = cover_verdict(ratio)
    if covered:
        # 腿部被衣件包住：几何裆/膝不可测。但**权重分组不受影响**——裙子顶点归 skirt/hips，
        # 腿顶点归 thigh/shin/foot，两者在权重空间里本来就不挨着。所以覆盖时改出权重读数。
        r["geometry_verdict"] = "LEG_COVERED"
        r["geometry_why"] = why
        wg, tot = weight_leg_group(objs)
        nh, hv = _pick(bm, ["DEF-thigh.L", "ORG-thigh.L", "thigh.L", "足.L"])
        if wg and hv:
            top = max(d["z_max"] for d in wg.values())
            hip = hv[0]
            spill = top - hip
            wv, wwhy = spill_verdict(spill / H, spill * 1000)
            r["weight"] = {
                "groups": {k: {"n": d["n"], "z_min_mm": round(d["z_min"] * 1000, 1),
                               "z_max_mm": round(d["z_max"] * 1000, 1)}
                           for k, d in sorted(wg.items())},
                "weighted_verts": tot,
                "leg_top_z_mm": round(top * 1000, 1),
                "hip_z_mm": round(hip * 1000, 1),
                "spill_mm": round(spill * 1000, 1),
                "spill_pct_H": round(spill / H, 4),
                "hip_pct_H": round((hip - z0) / H, 4),
                "hip_vs_phys_mm": round((hip - (z0 + PHYS_HIP * H)) * 1000, 1),
                "verdict": wv, "why": wwhy}
            r["verdict"] = wv
            r["why"] = wwhy
        else:
            r["verdict"] = "LEG_COVERED"
            r["why"] = why
        na2, avv = _pick(bm, ["DEF-foot.L", "ORG-foot.L", "foot.L", "足首.L"])
        if avv:
            av = avv[0]
            r["ankle"] = {"z_mm": round(av * 1000, 1),
                          "pct_H": round((av - z0) / H, 4),
                          "floor_gap_mm": round((av - z0) * 1000, 1)}
            v, why = ankle_verdict((av - z0) / H)
            r["ankle"]["verdict"] = v
            r["ankle"]["why"] = why
        return r

    zc, gw, n = crotch_scan(objs, z0, z1)
    if zc is None:
        r["verdict"] = "NO_LEGS"
        r["why"] = "找不到双腿分叉——裙子/单品不能当全身参考"
        return r
    r["mesh"] = {"crotch_z_mm": round(zc * 1000, 1),
                 "crotch_pct_H": round((zc - z0) / H, 4),
                 "gap_mm": round(gw, 1),
                 "leg_pct_H": round((zc - z0) / H, 4)}
    r["verdict"] = "REF_OK"
    return r


def main():
    argv = _argv()
    if not argv:
        print("LEG usage: blender -b -P leg_ledger.py -- <blend|obj> [--ref] [--json out] [--tol 0.02]")
        return
    src = argv[0]
    g = lambda k, d=None: (argv[argv.index("--" + k) + 1] if "--" + k in argv else d)
    tol = float(g("tol", 0.02))
    if "--ref" in argv:
        _load_ref(src)
        r = measure_ref(src, tol)
    else:
        bpy.ops.wm.open_mainfile(filepath=src)
        r = measure_blend(src, tol)
    print("LEG " + json.dumps(r, ensure_ascii=False))
    if g("json"):
        write_json(g("json"), r, indent=1)
    print("判词 %s —— %s" % (r.get("verdict"), r.get("why", "")))
    if r.get("geometry_verdict"):
        print("几何：%s（%s）" % (r["geometry_verdict"], r.get("geometry_why", "")))
    if "weight" in r:
        w = r["weight"]
        print("权重：腿骨上界 %.1fmm − 髋 %.1fmm = %+.1fmm（%+.1f%%H）；收了 %d 个加权顶点"
              % (w["leg_top_z_mm"], w["hip_z_mm"], w["spill_mm"], w["spill_pct_H"] * 100,
                 w["weighted_verts"]))
        print("      髋 %.3fH vs 生理 %.2fH：%+.1fmm"
              % (w["hip_pct_H"], PHYS_HIP, w["hip_vs_phys_mm"]))
        for k, d in w["groups"].items():
            print("   %-16s n=%5d z=[%.0f, %.0f]" % (k, d["n"], d["z_min_mm"], d["z_max_mm"]))
    if "hip_crotch_pct_H" in r:
        _bl = (r.get("bone") or {}).get("L") or {}
        print("髋−裆 = %.1fmm（%.1f%%H）；网格腿长 %.1fmm（%.1f%%H）；骨腿长 %.1fmm（%.1f%%H）"
              % (r["hip_crotch_mm"], r["hip_crotch_pct_H"] * 100,
                 r["mesh"]["leg_mm"], r["mesh"]["leg_pct_H"] * 100,
                 _bl.get("leg_mm", 0), _bl.get("leg_pct_H", 0) * 100))


if __name__ == "__main__":
    main()
