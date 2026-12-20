"""bind_probe_deform.py — 绑定形变探针（P0，需 Blender 无头运行）

    blender -b "asset.blend" --python bind/bind_probe_deform.py -- --out report.json [--quick] [--deg 45]

做三件不依赖具体骨架约定的事：
  1) 逐骨 × 逐轴单转扫描：每根形变骨绕本地 X/Y/Z 各转一次，量「边长绝对增量(mm)」。
     主指标用毫米而不是拉伸比 —— 短边会把比值放大几十倍（独角兽报告已实测过这个坑）。
  2) 骨轴偏心：沿每根骨轴取样，量到网格表面的距离、以及有多少个取样点落在体外。
  3) roll 翻转：相邻骨 z 轴夹角 >150° 记为可疑（纯 LBS 无影响，加 IK/corrective 前必须归一）。

判据：gate 线 = max(绝对毫米, 身高 × 0.9%)。只报事实，不自动改权重。
"""
from __future__ import annotations

import argparse
import fnmatch
import os
import json
import math
import sys
from dataclasses import dataclass
from datetime import datetime

import bpy
import numpy as np
from mathutils import Euler, Vector

# 原来这里多剥了一层目录，插进来的是仓库根而不是 _rigcheck，只有 cwd 恰好对时
# 才能 import riglib（glb_probe 从别处调用时直接 ModuleNotFoundError）。
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import write_json  # noqa: E402
from core.weight import group_name_map  # noqa: E402
from core.eval import eval_mesh_world_array  # noqa: E402
from riglib import clear_pose, edge_lengths, mesh_children, neutralize_double_deform, sample_world  # noqa: E402  （mesh_children 曾四处逐字重复，收敛 riglib）
from rigcheck_util import (argv_after_ddash, deform_verdict, gate_mm as _gate_mm,  # noqa: E402  （R9-F6：闸门口径唯一实现）
                        STRAIN_FLOOR_MM, repo_rel, sha256_of, strain_stats, weighted_quantile)
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

CORE = ("upperarm", "forearm", "hand", "thigh", "shin", "foot", "toe",
        "spine", "chest", "neck", "head", "hips")

# 判据版本（R39-F1 / docs/738 方案 A）：改本文件的姿态扫描逻辑、采样角度或判词 ⇒ bump。
# 形态同 glb_uv_peek.REV：语义日期串。冻结副本的键 = asset.json 的 checks.deform_probe.tool_rev。
PROBE_DEFORM_REV = "2026-12-11a"   # a = 扭骨(twist)只摆轴向 Y，不再摆 X/Z

# 命名复合姿态（P2，对接 cxp-character-forge 的绑定验收口径）。
# forge 要求验收抬臂/屈肘/握拳/抬腿/屈膝/扭腰/转头/步行这些**多骨同时动**的复合姿态，
# 而单骨单轴扫描覆盖不到。每个姿态给一组**骨名关键词**：所有匹配的形变骨（含左右成对）
# 同时绕同一轴摆，模拟"动作把这一串骨一起拉走"。
# 不预设"哪根骨绕哪个轴是抬臂"——各骨架 rest/roll 不同，改用"对 X/Y/Z 各扫一遍"，
# 让数据说话（哪个轴拉爆），符合本探针"只报事实、不假设轴向"的哲学。
# 对称同摆（左右同向）比真实交替动作更保守，更容易暴露问题，符合解读注意 #3。
NAMED_POSES = {
    "arm_raise":  ["upper_arm", "upperarm"],  # 抬臂（Rigify=upper_arm，Mixamo=upperarm）
    "elbow_bend": ["forearm", "lowerarm"],    # 屈肘（VRM/Unity=LowerArm）
    "fist":       ["hand"],                   # 握拳（hand.L/R，手指子骨若存在一并握）
    "leg_raise":  ["thigh", "upperleg"],      # 抬腿（VRM/Unity=UpperLeg）
    "knee_bend":  ["shin", "calf", "lowerleg"],  # 屈膝（Tripo=Calf，VRM/Unity=LowerLeg）
    "torso_twist": ["spine", "chest"],        # 扭腰
    "head_turn":  ["neck", "head"],           # 转头/低头
    "walk":       ["upper_arm", "upperarm", "thigh", "upperleg"],  # 步行（摆臂+抬腿一起）
}

# MMD 骨名走精确匹配：这几个名字短到没法做子串（"足"会吃到 足首/足IK，"腕"会吃到 腕捩），
# 用关键词表只会误伤。2026-11-27 实测：MMD 模型在旧口径下 8 个复合姿态全匹配不到，
# 各跑 6 次空姿态报「0/48 通过」——假通过比失败更难发现。
MMD_POSES = {
    "arm_raise":   ("腕", "左腕", "右腕"),
    "elbow_bend":  ("ひじ", "左ひじ", "右ひじ", "肘", "左肘", "右肘"),
    "fist":        ("手首", "左手首", "右手首"),
    "leg_raise":   ("足", "左足", "右足"),
    "knee_bend":   ("ひざ", "左ひざ", "右ひざ", "膝", "左膝", "右膝"),
    "torso_twist": ("上半身", "上半身2", "腰"),
    "head_turn":   ("首", "頭"),
    "walk":        ("腕", "左腕", "右腕", "足", "左足", "右足"),
}


# Auto-Rig Pro 的语义骨（3.78.32 实测命名）。注意两点：
#   1. 它真正的形变骨是 twist/stretch 辅助骨，arm.l/thigh.l 这些驱动骨 use_deform=False；
#   2. "arm" 是 "forearm" 的子串，关键词匹配会串味，所以走精确名。
ARP_POSES = {
    "arm_raise":   ("arm.l", "arm.r"),
    "elbow_bend":  ("forearm.l", "forearm.r"),
    "fist":        ("hand.l", "hand.r"),
    "leg_raise":   ("thigh.l", "thigh.r"),
    "knee_bend":   ("leg.l", "leg.r"),
    "torso_twist": ("spine_01.x", "spine_02.x"),
    "head_turn":   ("neck.x", "head.x"),
    "walk":        ("arm.l", "arm.r", "thigh.l", "thigh.r"),
}


def get_deform_bones(arm):
    return [b for b in arm.data.bones if b.use_deform]


def pose_moved(arm, rest_mats, names, eps=1e-5):
    """施加旋转后这些骨的世界矩阵真的变了吗？

    Rigify / 任何「控制骨 → DEF 骨」结构的骨架，DEF 骨上带 COPY_TRANSFORMS，
    往 pose_bone.rotation_euler 里写值会被约束当场覆盖：骨不动、网格不动、
    读数恒等于 rest。这种「摆不动」跟「摆动了但没超线」在报告里长得一样，
    会伪装成通过——和 MMD 骨名匹配不上那次的假通过同一类。
    """
    moved = []
    for n in names:
        pb = arm.pose.bones.get(n)
        if pb is None or n not in rest_mats:
            continue
        if np.abs(np.array(pb.matrix) - rest_mats[n]).max() > eps:
            moved.append(n)
    return moved


def pose_proxy(arm, name, limit=8):
    """DEF 骨被约束接住时，沿 COPY_TRANSFORMS / COPY_ROTATION 上溯到第一根能自由摆的骨。

    为什么要：Rigify 类骨架的 DEF-* 带 COPY_TRANSFORMS（源是 tweak 骨），直接写
    rotation_euler 会被约束当场覆盖，pose_moved 判假、姿态被记成 blocked——存量账里
    438 个姿态，今日复跑只剩 84，差的 354 个全是这类"摆不动"。

    为什么不直接静音约束：DEF 骨多半还有 STRETCH_TO 与父级层级，静音后子骨不跟随，
    等于人为撕开一条缝。摆驱动骨才能让整条链跟手。
    返回 (可摆骨名, 驱动链)；找不到返回 (None, 链)。
    """
    cur = name
    chain = [name]
    seen = {name}
    for _ in range(limit):
        pb = arm.pose.bones.get(cur)
        if pb is None:
            return None, chain
        live = [c for c in pb.constraints if not c.mute and c.influence > 0.5]
        if not live:
            return cur, chain
        # 优先整矩阵/旋转的拷贝；只有 位置/缩放 拷贝时（Rigify 手指 MCH 骨）也认，
        # 因为那条链的旋转靠父子层级传，摆它的来源骨同样能带动整根手指。
        drv = [c for c in live
               if c.type in ("COPY_TRANSFORMS", "COPY_ROTATION", "COPY_LOCATION")
               and getattr(c, "target", None) is arm and getattr(c, "subtarget", "")]
        drv.sort(key=lambda c: 0 if c.type != "COPY_LOCATION" else 1)
        if drv:
            nxt = drv[0].subtarget
            if nxt in seen:
                return None, chain
            seen.add(nxt)
            chain.append(nxt)
            cur = nxt
            continue
        # 只剩 STRETCH_TO / COPY_SCALE 这类「不改朝向」的约束（Rigify 手指第二三节）：
        # 这三节的旋转是靠父级层级传下来的，往上找第一根自由的骨。
        up = pb.parent
        for _k in range(4):
            if up is None:
                return None, chain
            chain.append(up.name)
            if not [c for c in up.constraints if not c.mute and c.influence > 0.5]:
                return up.name, chain
            up = up.parent
        return None, chain
    return None, chain


def match_pose_bones(arm, keywords):
    """返回 (匹配的形变骨名列表, 未匹配的关键词)。
    关键词做子串匹配（不区分大小写），命中即收集所有对应形变骨。"""
    deform = [b.name for b in get_deform_bones(arm)]
    hit, miss = [], []
    for kw in keywords:
        matched = [n for n in deform if kw.lower() in n.lower()]
        if matched:
            hit.extend(matched)
        else:
            miss.append(kw)
    return sorted(set(hit)), miss


def match_exact_bones(arm, names, deform_only=True):
    """MMD 短骨名的精确匹配（含 Blender 的 .001 后缀），与子串匹配互补。

    deform_only=False 时从全部骨里找：ARP 的 arm.l / thigh.l 是驱动骨（非 deform），
    但摆它才等于「抬上臂」，摆它的 twist 辅助骨不是。
    """
    pool = [b.name for b in (get_deform_bones(arm) if deform_only else arm.data.bones)]
    want = {n.lower() for n in names}
    out = set()
    for n in pool:
        if n.lower() in want:
            out.add(n)
        # 只有名字带 .L/.R 或 xxx.001 这种后缀时才回退到去后缀比较，避免 "arm.l" 误配
        elif n.lower().rsplit(".", 1)[0] in want:
            out.add(n)
    return sorted(out)


LONG_EDGE_MM = 20.0


def area_edge_weights(meshes, dg):
    """每条边代表的表面面积（两端顶点各得相邻面面积的 1/3，边取两端均值）。

    为什么需要：按边计数时碎拓扑（蕾丝/发丝/裙边）天然边多，p99 被它们主导；
    按面积加权后 p99 才是"多大比例的表面被拉过头"。
    """
    out = {}
    for ob in meshes:
        oe = ob.evaluated_get(dg)
        me = oe.to_mesh()
        try:
            n = len(me.vertices)
            if not n or not len(me.edges):
                continue
            co = eval_mesh_world_array(me, oe.matrix_world)
            acc = np.zeros(n)
            for p in me.polygons:
                vi = list(p.vertices)
                if len(vi) < 3:
                    continue
                p0 = co[vi[0]]
                a = 0.0
                for k in range(1, len(vi) - 1):
                    a += float(np.linalg.norm(np.cross(co[vi[k]] - p0, co[vi[k + 1]] - p0))) * 0.5
                share = a / len(vi)
                for x in vi:
                    acc[x] += share
            ne = np.empty(len(me.edges) * 2, dtype=np.int64)
            me.edges.foreach_get("vertices", ne)
            e = ne.reshape(-1, 2)
            out[ob.name] = (acc[e[:, 0]] + acc[e[:, 1]]) * 0.5
        finally:
            oe.to_mesh_clear()
    return out


def measure_pose(meshes, dg, rest, rest_len, gate_mm, edge_w=None):
    """量当前姿态相对 rest 的边长增量。返回 dict(max_mm/p99_mm/gt_edge/gt_2x/max_strain/p99_strain
    + verdict/verdict_reason + 超线边归因)。

    单骨扫描和复合姿态扫描共用，保证口径一致。

    2026-12-06 加应变两列（只增不改判词）：毫米口径随网格密度漂，同一套理想权重
    40mm 边长"超线"30mm、5mm 边长只动 4.7mm；应变在均匀缩放下不变（理想权重实测
    0.76~0.93），是判权重质量的干净量。毫米继续管"可见缝隙"，两者分工。

    同日判词换成 p99>gate 或 max>2×gate（见 rigcheck_util.deform_verdict）。同时把超线边
    按「静止边长」分长短、按网格对象归因：芳乃 spine 45° 实测 508 条全在裙摆，静止边长
    中位数 39mm（全身 4.8mm）——长边被拉 23% 就过 9mm 门，那是布料拓扑，不是蒙皮撕裂。
    """
    posed = sample_world(meshes, dg)
    max_mm = 0.0
    gt = 0
    gt2 = 0
    p99 = 0.0
    p99_w = 0.0
    max_strain = 0.0
    p99_strain = 0.0
    p99_strain_w = 0.0
    over_by_obj = {}
    over_long = 0
    over_short = 0
    over_rest = []
    all_d, all_st, all_w = [], [], []
    for name, (w, ev) in posed.items():
        if ev.shape != rest[name][1].shape:
            continue
        L = edge_lengths(w, ev)
        d = np.abs(L - rest_len[name]) * 1000.0
        if d.size:
            max_mm = max(max_mm, float(d.max()))
            all_d.append(d)
            all_st.append(d / np.maximum(rest_len[name] * 1000.0, STRAIN_FLOOR_MM))
            all_w.append(edge_w[name] if (edge_w and name in edge_w and len(edge_w[name]) == d.size)
                         else np.ones(d.size))
            over = d > gate_mm
            n_over = int(over.sum())
            gt += n_over
            gt2 += int((d > gate_mm * 2).sum())
            if n_over:
                over_by_obj[name] = n_over
                rmm = rest_len[name] * 1000.0
                over_long += int((over & (rmm >= LONG_EDGE_MM)).sum())
                over_short += int((over & (rmm < LONG_EDGE_MM)).sum())
                over_rest.append(rmm[over])

    # p99 必须全局池化：按 mesh 各自取分位再取 max 会随「拆不拆件」漂——
    # 同一姿态拆成 4 个对象后，裙摆单独成一个 mesh，它的 p99 直接顶掉全身的 0.44。
    # 池化后 p99 与分件粒度无关，原始件与拆分件读数逐毫一致。
    if all_d:
        D = np.concatenate(all_d)
        ST = np.concatenate(all_st)
        W = np.concatenate(all_w)
        p99 = float(np.quantile(D, 0.99))
        p99_w = weighted_quantile(D, W, 0.99)
        p99_strain = float(np.quantile(ST, 0.99))
        p99_strain_w = weighted_quantile(ST, W, 0.99)
        max_strain = float(ST.max())

    verdict, why = deform_verdict(max_mm, p99, gate_mm)
    verdict_w, why_w = deform_verdict(max_mm, p99_w, gate_mm) if p99_w else (verdict, why)
    return {
        "max_mm": round(max_mm, 2), "p99_mm": round(p99, 2),
        "gt_edge": gt, "gt_2x": gt2,
        "max_strain": round(max_strain, 3), "p99_strain": round(p99_strain, 3),
        "p99_mm_w": round(p99_w, 2), "p99_strain_w": round(p99_strain_w, 3),
        "verdict_w": verdict_w, "verdict_reason_w": why_w,
        "verdict": verdict, "verdict_reason": why,
        "over_by_obj": over_by_obj, "over_long": over_long, "over_short": over_short,
        "over_rest_median_mm": (round(float(np.median(np.concatenate(over_rest))), 1)
                                if over_rest else 0.0),
    }


def rest_bbox(worlds):
    lo = np.array([1e9, 1e9, 1e9])
    hi = np.array([-1e9, -1e9, -1e9])
    for ob, (w, _e) in worlds.items():
        lo = np.minimum(lo, w.min(axis=0))
        hi = np.maximum(hi, w.max(axis=0))
    return lo, hi


def obj_info(meshes, lo, hi):
    """件名 → 语义线索（顶点数 / 质心高度 %H / 权重最高的两根骨）。

    `over_by_obj` 只给 `tripo_part_4: 3681`——这个名字对人没有意义，等于把「哪儿坏了」
    又退回给肉眼。带上高度和主导骨，「part_4 在 55%H、主导 Waist」就能对应到裙摆。
    """
    H = float(hi[2] - lo[2]) or 1.0
    out = {}
    for ob in meshes:
        try:
            vs = ob.data.vertices
            n = len(vs)
            if not n or not getattr(ob, "vertex_groups", None):
                continue
            M = ob.matrix_world
            gname = group_name_map(ob)
            wsum, zsum = {}, 0.0
            for v in vs:
                zsum += (M @ v.co).z
                for ge in v.groups:
                    nm = gname.get(ge.group)
                    if nm:
                        wsum[nm] = wsum.get(nm, 0.0) + ge.weight
            dom = [k for k, _ in sorted(wsum.items(), key=lambda kv: -kv[1])[:2]]
            out[ob.name] = {"verts": n,
                            "z_pct": round((zsum / n - lo[2]) / H * 100.0, 1),
                            "dom": dom}
        except Exception as e:      # noqa: BLE001  单件算不出来要报：否则 out 里少一件，读数看起来更好
            print("[probe_deform] 跳过 %s：%s: %s" % (ob.name, type(e).__name__, e), file=sys.stderr)
            continue
    return out


def bone_axis_report(arm, meshes):
    """沿骨轴取样 → 到表面距离 / 是否落在体外"""
    out = []
    # 静息快照只取一次：depsgraph / evaluated 对象 / 逆矩阵原先藏在「骨 × 5 采样点 × 网格」三层循环里
    # 反复求，同一个静息姿态被重建了 5×N×M 次（本函数不改姿态，快照恒等）。
    dg = bpy.context.evaluated_depsgraph_get()
    snap = [(ob.evaluated_get(dg), ob.matrix_world, ob.matrix_world.inverted()) for ob in meshes]
    for b in get_deform_bones(arm):
        head = arm.matrix_world @ b.head_local
        tail = arm.matrix_world @ b.tail_local
        stations = []
        for t in (0.15, 0.35, 0.5, 0.65, 0.85):
            p = head.lerp(tail, t)
            best = None
            for eo, mw, mwi in snap:
                p_local = mwi @ p
                ok, loc, nor, _idx = eo.closest_point_on_mesh(p_local)
                if not ok:
                    continue
                dist = (p - (mw @ loc)).length
                if best is None or dist < best[0]:
                    outside = (p_local - loc).dot(nor) > 0
                    best = (dist, outside)
            if best:
                stations.append(best)
        if not stations:
            continue
        out.append({
            "bone": b.name,
            "mean_dist_mm": round(1000 * sum(s[0] for s in stations) / len(stations), 2),
            "max_dist_mm": round(1000 * max(s[0] for s in stations), 2),
            "outside": sum(1 for s in stations if s[1]),
            "stations": len(stations),
        })
    return out


def roll_report(arm):
    flags = []
    for b in get_deform_bones(arm):
        if not b.parent:
            continue
        try:
            ang = math.degrees(b.z_axis.angle(b.parent.z_axis))
        except ValueError:
            continue
        if ang > 150:
            flags.append({"bone": b.name, "parent": b.parent.name, "z_angle_deg": round(ang, 1)})
    return flags


@dataclass
class ProbeSetup:
    """一次探针运行的显式上下文（报告与扫描共用，避免隐式 locals 依赖）。"""
    arm: object
    meshes: list
    args: object
    bones: list
    height: float
    gate_mm: float
    lo: object
    hi: object
    double_fixed: list
    non_export: list


@dataclass
class ProbeScanResult:
    results: list
    blocked: list
    pose_results: list
    named_blocked: int


def parse_probe_deform_args(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--deg", type=float, default=45.0)
    ap.add_argument("--no-proxy", action="store_true",
                    help="DEF 骨被约束接管时不改摆驱动骨（恢复 2026-12-06 之前的 blocked 行为）")
    ap.add_argument("--quick", action="store_true", help="只跑核心骨（上肢/下肢/脊柱/头）")
    ap.add_argument("--height-pct", type=float, default=0.9, help="gate 线 = 身高 × 该百分比")
    ap.add_argument("--bones", default="",
                    help="只量这些骨（逗号分隔，支持 fnmatch 通配如 'DEF-upper_arm.*'）。"
                         "默认量全部形变骨；给名字时可指定非形变骨（ARP 的 arm.l/thigh.l 这类"
                         "驱动骨不是 deform，但旋转它才是动画师会做的动作）")
    ap.add_argument("--skip-bones", default="",
                    help="不摆这些骨（逗号分隔）。VRM spring 链专用：布料/头发的骨由物理"
                         "驱动，不归 LBS 形变闸门管，摆它只会量到扇区接缝剪切")
    ap.add_argument("--poses", action="store_true",
                    help="追加跑命名复合姿态（抬臂/屈肘/握拳/抬腿/屈膝/扭腰/转头/步行），"
                         "多骨同时摆，对接 forge 的绑定验收口径")
    return ap.parse_args(argv_after_ddash() if argv is None else argv)


def twist_axial_re():
    """扭骨正则：口径单源 TWIST_RE；独立分发时退回本地等价式。"""
    try:
        sys.path.insert(0, str(TOOL_REPO_ROOT))
        from rigcheck_util import TWIST_RE as _TWIST
        return _TWIST
    except Exception:
        import re as _re
        return _re.compile(r"(twist\d*|ねじり|捩)(り)?(骨|ぼね)?([._](l|r))?([._]\d+)?$", _re.I)


def select_probe_bones(arm, args, twist_re=None):
    """按 --bones/--skip-bones/--quick 选骨并返回 (bones, twist_re)，保持原日志。"""
    if args.bones:
        want = [x.strip() for x in args.bones.split(",") if x.strip()]
        bones = [pb.bone for pb in arm.pose.bones
                 if any(fnmatch.fnmatch(pb.name, w) for w in want)]
        print(f"BONES_FILTER {len(bones)}/{len(arm.pose.bones)}: " + ", ".join(b.name for b in bones))
    else:
        bones = [b for b in get_deform_bones(arm)]
        if args.skip_bones:
            skip = {x.strip() for x in args.skip_bones.split(",") if x.strip()}
            kept = [b for b in bones if b.name not in skip]
            print(f"SKIP_BONES {len(bones) - len(kept)}/{len(bones)}: "
                  + ", ".join(sorted(b.name for b in bones if b.name in skip))[:200])
            bones = kept
    if args.quick and not args.bones:
        bones = [b for b in bones if any(k in b.name.lower() for k in CORE)] or bones
    tre = twist_re or twist_axial_re()
    return bones, tre


def scan_single_bones(setup, rest_mats, rest, rest_len, edge_w, twist_re):
    """逐骨逐轴扫描单骨旋转；返回 (results, blocked)。"""
    arm, meshes, args, gate_mm = setup.arm, setup.meshes, setup.args, setup.gate_mm
    results, blocked = [], []
    n_twist = sum(1 for b in setup.bones if twist_re.search(b.name))
    if n_twist:
        print(f"TWIST_AXIAL {n_twist} 根扭骨只摆轴向 Y（X/Z 是甩，不是扭）")
    for b in setup.bones:
        axes = ((1, "Y"),) if twist_re.search(b.name) else ((0, "X"), (1, "Y"), (2, "Z"))
        for axis, aname in axes:
            for sign in (1, -1):
                clear_pose(arm)
                pb = arm.pose.bones.get(b.name)
                if pb is None:
                    continue
                e = [0.0, 0.0, 0.0]
                e[axis] = math.radians(args.deg * sign)
                pb.rotation_mode = "XYZ"
                pb.rotation_euler = Euler(e, "XYZ")
                bpy.context.view_layer.update()
                via = None
                chain = []
                if not pose_moved(arm, rest_mats, [b.name]):
                    proxy, chain = (None, []) if args.no_proxy else pose_proxy(arm, b.name)
                    if proxy and proxy != b.name:
                        clear_pose(arm)
                        arm.pose.bones[proxy].rotation_mode = "XYZ"
                        arm.pose.bones[proxy].rotation_euler = Euler(e, "XYZ")
                        bpy.context.view_layer.update()
                        if pose_moved(arm, rest_mats, [b.name, proxy]):
                            via = proxy
                    if via is None:
                        blocked.append({"bone": b.name, "axis": aname, "deg": args.deg * sign,
                                        "chain": chain})
                        continue
                dg = bpy.context.evaluated_depsgraph_get()
                m = measure_pose(meshes, dg, rest, rest_len, gate_mm, edge_w)
                rec = {"bone": b.name, "axis": aname, "deg": args.deg * sign, **m}
                if via:
                    rec["posed_via"] = via
                results.append(rec)
    return results, blocked


def scan_named_poses(setup, rest_mats, rest, rest_len, edge_w):
    """命名复合姿态扫描；返回 (pose_results, named_blocked)。"""
    arm, meshes, args, gate_mm = setup.arm, setup.meshes, setup.args, setup.gate_mm
    pose_results = []
    named_blocked = 0
    if not args.poses:
        return pose_results, named_blocked
    for pname, keywords in NAMED_POSES.items():
        pose_bones, miss = match_pose_bones(arm, keywords)
        mmd_hit = match_exact_bones(arm, MMD_POSES.get(pname, ()))
        arp_hit = match_exact_bones(arm, ARP_POSES.get(pname, ()), deform_only=False)
        pose_bones = sorted(set(pose_bones) | set(mmd_hit) | set(arp_hit))
        if mmd_hit:
            miss = [k for k in miss if k not in MMD_POSES.get(pname, ())]
        if arp_hit:
            miss = []
        if not pose_bones:
            pose_results.append({"pose": pname, "skipped": "no_bone_matched",
                                 "unmatched_keywords": miss})
            continue
        stuck = False
        for axis, aname in ((0, "X"), (1, "Y"), (2, "Z")):
            for sign in (1, -1):
                clear_pose(arm)
                for bn in pose_bones:
                    pb = arm.pose.bones.get(bn)
                    if pb is None:
                        continue
                    e = [0.0, 0.0, 0.0]
                    e[axis] = math.radians(args.deg * sign)
                    pb.rotation_mode = "XYZ"
                    pb.rotation_euler = Euler(e, "XYZ")
                bpy.context.view_layer.update()
                if not pose_moved(arm, rest_mats, pose_bones):
                    pose_results.append({"pose": pname, "skipped": "blocked_by_constraints",
                                         "bones": pose_bones})
                    named_blocked += 1
                    stuck = True
                    break
                dg = bpy.context.evaluated_depsgraph_get()
                m = measure_pose(meshes, dg, rest, rest_len, gate_mm, edge_w)
                pose_results.append({"pose": pname, "bones": pose_bones, "axis": aname,
                                     "deg": args.deg * sign, **m})
            if stuck:
                break
        clear_pose(arm)
        if miss:
            pose_results.append({"pose": pname, "unmatched_keywords": miss})
    return pose_results, named_blocked


def build_deform_report(setup, scan):
    """把扫描结果组装为 03_contract-style 报告；字段与判词口径保持原样。"""
    arm, meshes, args, gate_mm = setup.arm, setup.meshes, setup.args, setup.gate_mm
    results, blocked, pose_results, named_blocked = (
        scan.results, scan.blocked, scan.pose_results, scan.named_blocked)
    failed_p99 = sum(1 for r in results if r["p99_mm"] > gate_mm)
    failed_spike = sum(1 for r in results if r["max_mm"] > gate_mm * 2)
    failed_verdict = sum(1 for r in results if r.get("verdict") == "FAIL")
    agg_obj, agg_long, agg_short = {}, 0, 0
    for r in results:
        for k, v in (r.get("over_by_obj") or {}).items():
            agg_obj[k] = agg_obj.get(k, 0) + v
        agg_long += r.get("over_long") or 0
        agg_short += r.get("over_short") or 0
    worst = sorted(results, key=lambda r: (r["gt_edge"], r["max_mm"]), reverse=True)[:15]
    ecc = bone_axis_report(arm, meshes)
    rolls = roll_report(arm)
    report = {
        "generated": datetime.now().astimezone().isoformat(timespec="seconds"),
        "blend": repo_rel(bpy.data.filepath),
        "src_sha": sha256_of(bpy.data.filepath, short=16),
        "blender": bpy.app.version_string,
        "tool_rev": PROBE_DEFORM_REV,
        "measured_from": "blend",
        "armature": arm.name,
        "meshes": [m.name for m in meshes],
        "double_deform_fixed": setup.double_fixed,
        "non_exported_modifiers": setup.non_export,
        "bones_deform": len([b for b in arm.data.bones if b.use_deform]),
        "bones_filter": [b.name for b in setup.bones],
        "height_m": round(setup.height, 4),
        "gate_mm": round(gate_mm, 2),
        "poses_run": len(results),
        "failed_poses": sum(1 for r in results if r["gt_edge"] > 0),
        "failed_poses_p99": failed_p99,
        "failed_poses_spike": failed_spike,
        "deform_verdict": {
            "caliber": "p99>gate 或 max>2×gate",
            "verdict": "BLOCKED" if not results else ("FAIL" if failed_verdict else "PASS"),
            "failed_poses": failed_verdict,
            "failed_p99": failed_p99,
            "failed_spike": failed_spike,
            "gate_mm": round(gate_mm, 2),
            "max_mult": 2.0,
            "over_long": agg_long,
            "over_short": agg_short,
            "long_edge_mm": LONG_EDGE_MM,
            "over_by_obj": dict(sorted(agg_obj.items(), key=lambda kv: -kv[1])[:6]),
        },
        "poses_via_proxy": sum(1 for r in results if r.get("posed_via")),
        "failed_poses_via_proxy": sum(1 for r in results if r.get("posed_via") and r["verdict"] == "FAIL"),
        "failed_poses_via_direct": sum(1 for r in results if not r.get("posed_via") and r["verdict"] == "FAIL"),
        "poses_blocked": len(blocked),
        "blocked_bones": sorted({x["bone"] for x in blocked})[:20],
        "obj_info": obj_info(meshes, setup.lo, setup.hi),
        "worst": worst,
        "bone_axis": sorted(ecc, key=lambda x: (x["outside"], x["max_dist_mm"]), reverse=True),
        "roll_flags": rolls,
        "all_poses": results,
        "named_poses": pose_results,
        "named_pose_runs": len([r for r in pose_results if "gt_edge" in r]),
        "named_pose_failed": sum(1 for r in pose_results if r.get("gt_edge", 0) > 0),
        "named_pose_skipped": len([r for r in pose_results if r.get("skipped")]),
        "named_pose_blocked": named_blocked,
    }
    return report, ecc, agg_obj, agg_long, agg_short


def print_probe_summary(report, results, ecc, blocked, pose_results, agg_obj, agg_long, agg_short, args):
    """打印人类可读摘要（逐行与原输出一致）。"""
    arm_name = report["armature"]
    height, gate_mm = report["height_m"], report["gate_mm"]
    dv = report["deform_verdict"]
    failed_verdict = dv["failed_poses"]
    failed_p99, failed_spike = dv["failed_p99"], dv["failed_spike"]
    worst = report["worst"]
    print(f"ASSET {arm_name} height={height:.3f}m gate={gate_mm:.1f}mm poses={len(results)}")
    print(f"FAILED_POSES {report['failed_poses']} / {len(results)}  （旧口径：任一条边超 gate）")
    print(f"VERDICT {dv['verdict']}  {failed_verdict}/{len(results)}"
          f"  （p99 {failed_p99} + spike {failed_spike}；口径 p99>gate 或 max>2×gate）")
    if not results:
        print("VERDICT_BLOCKED 一条姿态都没跑成（骨架被动画/约束全量接管）"
              "——这不是 PASS；先关掉 action/NLA 或换无动画的 GLB 再量")
    if agg_obj:
        top = sorted(agg_obj.items(), key=lambda kv: -kv[1])[:3]
        print(f"OVER_EDGES long(≥{LONG_EDGE_MM:.0f}mm)={agg_long} short={agg_short}  "
              f"按对象 top: " + ", ".join(f"{k}:{v}" for k, v in top))
    if blocked:
        names = sorted({x["bone"] for x in blocked})
        print(f"BLOCKED_POSES {len(blocked)} 次旋转无效（骨上约束接管，未计入通过）: "
              f"{len(names)} 根骨，例 {', '.join(names[:5])}")
        print("  这份骨架的控制骨→形变骨是约束驱动：要量交付物，先把 GLB 导回来再跑（导出时已烘焙成 FK）")
    for r in worst[:8]:
        print(f"  {r['bone']:>18} {r['axis']}{r['deg']:+.0f}°  max={r['max_mm']:8.2f}mm  "
              f">gate={r['gt_edge']:5d}  >2x={r['gt_2x']:4d}")
    stray = [e for e in ecc if e["outside"] > 0]
    if stray:
        print("BONE_AXIS_OUTSIDE:")
        for e in stray[:8]:
            print(f"  {e['bone']:>18}  outside {e['outside']}/{e['stations']}  max={e['max_dist_mm']}mm")
    if args.poses:
        np_failed = [r for r in pose_results if r.get("gt_edge", 0) > 0]
        np_runs = [r for r in pose_results if "gt_edge" in r]
        print(f"NAMED_POSES {len(np_runs)} runs, {len(np_failed)} over gate")
        for r in sorted(np_failed, key=lambda x: (x["gt_edge"], x["max_mm"]), reverse=True)[:8]:
            print(f"  {r['pose']:>12} {r['axis']}{r['deg']:+.0f}°  max={r['max_mm']:8.2f}mm  "
                  f">gate={r['gt_edge']:5d}  >2x={r['gt_2x']:4d}  bones={len(r['bones'])}")
        unmatched = [r for r in pose_results if "unmatched_keywords" in r]
        if unmatched:
            print("NAMED_POSE_UNMATCHED (骨架无此关键词的骨，姿态被跳过):")
            for r in unmatched:
                print(f"  {r['pose']:>12}  no bone for {r['unmatched_keywords']}")
    print(f"report → {args.out}")


def main():
    args = parse_probe_deform_args()
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE" and mesh_children(o)]
    if not arms:
        print("NO_ARMATURE_WITH_MESH")
        return 2
    arms.sort(key=lambda a: len([b for b in a.data.bones if b.use_deform]), reverse=True)
    arm = arms[0]
    meshes = mesh_children(arm)
    double_fixed = neutralize_double_deform(meshes)
    if double_fixed:
        print(f"DOUBLE_DEFORM 已中和（parent_type ARMATURE + 修改器叠加）: {', '.join(double_fixed)}")
    non_export = [{"mesh": ob.name, "type": m.type, "name": m.name}
                  for ob in meshes for m in ob.modifiers if m.type != "ARMATURE"]
    if non_export:
        print(f"NON_EXPORTED_MODIFIERS {len(non_export)} 个（引擎里没有，读数偏乐观，交付看 glb_probe）: "
              + ", ".join(f"{x['mesh']}:{x['type']}" for x in non_export[:4]))

    clear_pose(arm)
    bpy.context.view_layer.update()
    rest_mats = {pb.name: np.array(pb.matrix) for pb in arm.pose.bones}
    dg = bpy.context.evaluated_depsgraph_get()
    rest = sample_world(meshes, dg)
    rest_len = {k: edge_lengths(v[0], v[1]) for k, v in rest.items()}
    edge_w = area_edge_weights(meshes, dg)
    lo, hi = rest_bbox(rest)
    height = float(hi[2] - lo[2])
    gate_mm = _gate_mm(height, ratio=args.height_pct / 100)
    bones, twist_re = select_probe_bones(arm, args)
    setup = ProbeSetup(arm, meshes, args, bones, height, gate_mm, lo, hi,
                       double_fixed, non_export)
    results, blocked = scan_single_bones(setup, rest_mats, rest, rest_len, edge_w, twist_re)
    pose_results, named_blocked = scan_named_poses(setup, rest_mats, rest, rest_len, edge_w)
    clear_pose(arm)
    bpy.context.view_layer.update()

    scan = ProbeScanResult(results, blocked, pose_results, named_blocked)
    report, ecc, agg_obj, agg_long, agg_short = build_deform_report(setup, scan)
    write_json(args.out, report, indent=1)
    print_probe_summary(report, results, ecc, blocked, pose_results,
                        agg_obj, agg_long, agg_short, args)
    return 4 if not results else 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
