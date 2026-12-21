# -*- coding: utf-8 -*-
"""bind_audit.py — 一条命令跑完绑定体检，给判词而不是给一堆数（docs/1003 §十二）

    blender -b x.blend -P _rigcheck/bind_audit.py -- --out audit.json [--shots <dir>] [--strict]
                                                    [--arm ArmatureName]
                                                    [--leak-dist 0.12] [--leak-min 20]

`--strict`：把 `NEAR_CLASS` 这类提醒也算不通过（默认只 WARN，退出码仍 0）。
`--arm`：多骨架文件（如 ArmA+ArmB、Metarig+RIG）里显式按对象名选择要审计的骨架；
其他骨架网格只记入 `other_armatures` 供追溯，不再阻断本次判词（不传时保持原有自动选主骨架 + OTHER_ARMATURE 严格口径）。

为什么有（2026-12-06）：
  体检口径散在 `measure.py / legonly.py / haircheck.py / near_thresh.py`（都在 /tmp 或 scratch，
  不进仓、不进 selftest），每次换资产都要人肉重跑五遍再拿眼睛比。这里把它们收成一道流程：
  权重和 → 跨件串扰 → 边长拉伸 → 头发三读 → 归类余量 → 判词，`--shots` 只给越线的姿态出热力图。

口径（与 pose_shot / weight_rebind / docs 1003 一套，改这里就等于改验收线）：
  - 串扰：单独摆一根骨，看**不该动**的件最大位移（mm）。默认线 `--xtalk 5`。
  - 拉伸：边摆后/摆前长度比的最坏值。默认线 `--stretch 1.5`。
  - 权重和：<0.9 的顶点占比（Blender 会自己归一，three/Unity 不会）。默认线 `--sum 1.0`%。
  - 头发：颈前屈 30° 后的发根滑移（相对头壳位移的残差）。默认线 `--slip 20` mm。
  - 归类余量：长壳离 span 45% / top 85% / gap 3% 三线多远，只报不判。
  - 肢端骨越区：主导骨是 hand/f_*/forearm/upper_arm/foot/shin，顶点却离骨段 > `--leak-dist`（米）；
    ≥ `--leak-min` 个顶点进 WARN `WEIGHT_LEAK`，**只报不判**（整模 heat 把发丝焊到手就是这条）。
判词：`OK` 或 `XTALK / STRETCH / WEIGHT_SUM / HAIR_SLIP`（可并列）；`NEAR_CLASS / WEIGHT_LEAK` 只是提醒。
"""
import math

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
def _co(ob):
    from core.eval import vert_array32 as _v
    return _v(ob)
import os
import sys

try:                     # 纯函数（FORBID / 判词）要能在没 bpy 的解释器里被测试
    import bpy
except ModuleNotFoundError:   # pragma: no cover
    bpy = None
import numpy as np

from core import part_split as ps    # noqa: E402
from core import rig_profile as rp    # noqa: E402
import riglib  # noqa: E402
from core import pose_state
from core import weight_rebind as wr    # noqa: E402
from rigcheck_util import ensure_utf8_stdio, parse_kv_argv, write_json, _finite_json  # noqa: E402
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

from bind import bind_scope as bs  # noqa: E402  骨架/网格/辅助件作用域唯一实现

BIND_AUDIT_REV = 2

# 单骨极值测试（与 measure.py 同一套，别改轴/度数，否则历史读数不可比）
TESTS = [("f_pinky.03.R", 0, 40), ("hand_fk.R", 2, 40), ("upper_arm_fk.R", 0, 40),
         ("spine_fk.002", 2, 30), ("neck", 0, 30), ("thigh_fk.L", 0, 30)]
# 串扰分组：每组取最大的那件（同 measure.py）
GROUPS = ("hair_long", "head", "leg_L", "cloth_long", "body")
# 单骨测试**不许动**的组。判词只在这些格子上取最大值——
# 不然「抬大腿 → 裙子跟着动 263 mm」会被当成串扰（它本来就该动），判词立刻失去意义。
FORBID = {
    "f_pinky.03.R": {"hair_long", "head", "leg_L", "cloth_long", "body"},
    "hand_fk.R": {"hair_long", "head", "leg_L", "cloth_long", "body"},
    "upper_arm_fk.R": {"hair_long", "head", "leg_L", "cloth_long", "body"},
    "spine_fk.002": {"leg_L"},
    "neck": {"leg_L", "cloth_long"},
    "thigh_fk.L": {"hair_long", "head", "body"},
}
# 分类的唯一实现搬到 `core.partclass`（批24）：这是按类取阈值的判断，不能每个体检脚本各写一版。
# 旧表只有六个带下划线的前缀 + `hair_long`，在 1 670 个真实件名上会判错 367 件（§36.5）：
# 300 个 `WGT-RIG-*` 控点被算成 cloth（ADR §十九：控点稀释 cloth 桶）、62 件皮肤与 5 件头发同理。
from core import partclass as _pc  # noqa: E402

SKIN = _pc.SKIN           # 兼容旧引用；判据见 core/partclass.py
HAIR = _pc.HAIR
CONTROL = _pc.CONTROL

# 几何 role 覆盖态唯一实现在 core.partclass（pose_sweep / bind_audit / pose_prims 共用）。
# 这里保留旧名引用，避免外部读 _ROLE_CLASS 的代码拿到第二份字典。
_ROLE_CLASS = _pc._ROLE_CLASS


def _kind(name):
    """件 → 形变桶（按 role 口径已开时优先，否则按名）。"""
    return _pc.klass(name)


def enable_role_classification(meshes, arm, *, tag="AUDIT"):
    """按几何 role 重分类（开关 `--roles`）：共享实现见 core.part_features。"""
    from core import part_features as pf

    return pf.enable_role_classification(meshes, arm, tag=tag)


def _flush(n=3):
    riglib.flush_view(n)
def _world_co(ob):
    """静态（不动形变）世界坐标：foreach_get 一次拿完，别在 Python 里逐点乘矩阵。"""
    me = ob.data
    n = len(me.vertices)
    a = np.empty(n * 3, dtype=np.float32)
    me.vertices.foreach_get("co", a)
    mw = np.array(ob.matrix_world, dtype=np.float32)
    return a.reshape(n, 3) @ mw[:3, :3].T + mw[:3, 3]


# 姿态表写的是 rigify 控制骨名。DEF-only 骨架（docs/1003 §十六之二）上这些骨不存在，
# 以前 `_pose` 返回 False、调用方 `continue`，于是「一根骨都没动」被读成 0.0 mm 全绿。
# 这里给控制名到 DEF 名的映射，找不到才算真缺席。
DEF_FALLBACK = {
    "f_pinky.03.R": "DEF-f_pinky.03.R",
    "hand_fk.R": "DEF-hand.R",
    "upper_arm_fk.R": "DEF-upper_arm.R",
    "spine_fk.002": "DEF-spine.003",
    "neck": "DEF-spine.006",
    "thigh_fk.L": "DEF-thigh.L",
}


def resolve_pose_bone(arm, bone):
    """姿态表里的名字 → 这套骨架上真的存在的骨；两边都没有返回 None。

    解析链：控制名精确命中 → `DEF-` 变形骨（Rigify RIG / DEF-only 导出件）→
    去掉 `DEF-` 前缀的原始名（Metarig / 普通 Rig 的 `hand.R`、`spine.006` 等）。
    最后一级让同一套姿态表不再绑定 Rigify 前缀命名。
    """
    if bone in arm.pose.bones:
        return bone
    alt = DEF_FALLBACK.get(bone)
    if not alt:
        return None
    if alt in arm.pose.bones:
        return alt
    if alt.startswith("DEF-"):
        raw = alt[4:]
        if raw in arm.pose.bones:
            return raw
    return None


def _clear(arm, modes=None):
    """清临时姿态；传入本次审计局部捕获的 modes 时同时恢复四元数旋转模式。

    若先把四元数骨改成 XYZ，后续 bind_gate G8 读 rotation_quaternion Action 会静默全 0。
    """
    if modes:
        pose_state.restore_rotation_modes(arm, modes)
    riglib.clear_pose(arm, keep_mode=bool(modes), flush=_flush)


def _pose(arm, bone, axis, deg, modes=None):
    _clear(arm, modes)
    pb = arm.pose.bones.get(bone)
    if pb is None:
        return False
    pb.rotation_mode = "XYZ"
    e = [0.0, 0.0, 0.0]
    e[axis] = math.radians(deg)
    pb.rotation_euler = e
    _flush()
    return True


def _ang(r, q):
    c = r.mean(0)
    i = np.linalg.norm(r - c, axis=1).argmax()
    u = r[i] - c
    v = q[np.linalg.norm(q - q.mean(0), axis=1).argmax()] - q.mean(0)
    d = np.dot(u, v) / max(1e-9, np.linalg.norm(u) * np.linalg.norm(v))
    return math.degrees(math.acos(max(-1.0, min(1.0, d))))


def _big(meshes, pref):
    c = [o for o in meshes if o.name.startswith(pref)]
    return max(c, key=lambda o: len(o.data.vertices)) if c else None


def audit_weights(arm, meshes):
    names = [b.name for b in arm.data.bones]
    sums, off, off_parts = [], 0, []
    for o in meshes:
        wl = wr.whitelist_union(o, names)
        n_off = 0
        vgn = [g.name for g in o.vertex_groups]
        if wl:
            # 显式循环 + 预取组名：旧写法每顶点建生成器/列表并反复 o.vertex_groups[idx]，
            # 25k 顶点在莲 audit profile 0.45s；这里与 sum/far_ratio 口径逐项一致。
            for v in o.data.vertices:
                tot = 0.0
                far = 0.0
                for g in v.groups:
                    w = g.weight
                    tot += w
                    if vgn[g.group] not in wl:
                        far += w
                sums.append(tot)
                if tot > 0 and (far / tot) > rp.WEIGHT_OFFZONE_LIFT:
                    n_off += 1
        else:
            for v in o.data.vertices:
                tot = 0.0
                for g in v.groups:
                    tot += g.weight
                sums.append(tot)
        if n_off:
            off_parts.append({"part": o.name, "n": n_off})
        off += n_off
    st = wr.sum_stats(sums)
    st["off_zone_verts"] = off
    st["off_zone_parts"] = sorted(off_parts, key=lambda d: -d["n"])[:5]
    return st


POSE_MIN_MM = 0.5  # 位移小于这个值就当"没动"：0.5mm 在 1.6m 角色上小于半个像素


def audit_leaks(arm, meshes, dist_m=0.12):
    """肢端骨越区：主导骨是 hand/palm/f_*/forearm/upper_arm/foot/shin，顶点却离该骨段 > dist。

    为什么有（2026-12-07 校服实测）：整模 heat 绑完，垂到手边的长发丝整段挂 `DEF-hand.L`；
    抬左臂 90° 有一千多顶点被拖走、最远 272mm（weight≥0.5 口径），图上是「头发跟着手飞」。
    扫描本身在 `misbind_audit.scan`（那里是唯一实现），这里只筛肢端骨并折成告警读数。
    只报不判：进 WARN `WEIGHT_LEAK`，不进 FAIL；thigh/spine/head 不在肢端骨里，
    长裙挂 thigh、长发挂 spine.006 属合法远距。
    """
    from core import weight_misbind_audit as mb
    limbs = {b.name for b in arm.data.bones if wr.is_limb_end_bone(b.name)}
    doc = mb.scan(arm, meshes, tol=dist_m, bones=limbs, quiet=True)
    return {"verts": doc["over_total"], "dist_mm": round(dist_m * 1000.0, 1),
            "by_bone": [{"bone": b["name"], "n": b["over"], "max_mm": b["max_dist_mm"],
                         "zones": b.get("zones"), "bbox": b.get("bbox")}
                        for b in doc["bones"]],
            "by_part": doc["meshes"]}


def audit_xtalk(arm, meshes, modes=None, skipped=None):
    if modes is None:
        modes = pose_state.capture_rotation_modes(arm)
    skipped = [] if skipped is None else skipped
    groups = {k: _big(meshes, k) for k in GROUPS}
    groups = {k: v for k, v in groups.items() if v}
    _clear(arm, modes)
    rest = {k: _co(o) for k, o in groups.items()}
    rows = []
    for bone, axis, deg in TESTS:
        real = resolve_pose_bone(arm, bone)
        if real is None or not _pose(arm, real, axis, deg, modes):
            skipped.append(bone)
            continue
        cur = {k: _co(o) for k, o in groups.items()}
        cells = {k: round(float(np.linalg.norm(cur[k] - rest[k], axis=1).max()) * 1000.0, 1)
                 for k in groups}
        rows.append({"bone": bone, "deg": deg, "displacement_mm": cells})
    _clear(arm, modes)
    return rows


def _pose_move(arm, bone, axis, deg, rest, meshes, modes=None):
    """转一根骨，返回 ({网格: 顶点坐标}, 最大绝对位移 mm)；骨不存在/转不了返回 (None, 0)。"""
    if not _pose(arm, bone, axis, deg, modes):
        return None, 0.0
    cur = {o.name: _co(o) for o in meshes}
    move = max(float(np.abs(np.asarray(cur[n]) - np.asarray(rest[n])).max())
               for n in rest) * 1000
    return cur, move


def audit_stretch(arm, meshes, modes=None, skipped=None, noop=None):
    """逐骨姿态下的边长拉伸。**先问"这一步到底动没动肉"，再谈拉伸**：

    2026-12-11 实测两件 rigify 导出件（matsuri / koharu）：6 个姿态里 5 个最大顶点
    位移是 0.000mm——骨转了，肉没动（glTF 把 rigify 约束图烘焙掉了，`*_fk.*` 与
    `DEF-*` 之间没有驱动关系）。旧读法把它们记成 ratio 1.0 / edges_gt 0，看着像
    "这个部位没问题"，其实**根本没测**。

    所以姿态按**效果**选骨，不按存在：
      1. 姿态表里的控制骨（`thigh_fk.L`）——原语义，能用就用；
      2. 空转则回退到 `DEF-` 变形骨（`DEF-thigh.L`），它是导出后仍然有效的那个；
      3. 两个都空转 → NOOP（不出 ratio 行、不计入 worst），且 `SKIPPED ∪ NOOP` 占满即 REFUSED。
    `RIGCHECK_POSE_NO_FALLBACK=1` 关掉第 2 步，供批24 那种"只验证分类改动"的 A/B 使用。
    """
    if modes is None:
        modes = pose_state.capture_rotation_modes(arm)
    skipped = [] if skipped is None else skipped
    noop = [] if noop is None else noop
    _clear(arm, modes)
    rest = {o.name: _co(o) for o in meshes}
    edges = {o.name: np.array([e.vertices[:] for e in o.data.edges])
             for o in meshes if len(o.data.edges)}
    base = {n: np.linalg.norm(rest[n][e[:, 0]] - rest[n][e[:, 1]], axis=1) for n, e in edges.items()}
    rows = []
    worst = {k: {"ratio": 0.0, "part": "", "bone": ""} for k in ("skin", "hair", "cloth")}
    fallback_on = not os.environ.get("RIGCHECK_POSE_NO_FALLBACK")
    for bone, axis, deg in TESTS:
        real = resolve_pose_bone(arm, bone)
        cands = [real]
        if fallback_on:
            alt = DEF_FALLBACK.get(bone)
            if alt and alt != real and alt in arm.pose.bones:
                cands.append(alt)
        cands = [c for c in cands if c]
        if not cands:
            skipped.append(bone)
            continue
        cur, move, used = None, 0.0, cands[0]
        for cand in cands:
            cur_c, move_c = _pose_move(arm, cand, axis, deg, rest, meshes, modes)
            if cur_c is not None and move_c > move:
                cur, move, used = cur_c, move_c, cand
            if move_c >= POSE_MIN_MM:
                cur, move, used = cur_c, move_c, cand
                break
        if cur is None or move < POSE_MIN_MM:
            noop.append((bone, used, round(move, 3)))
            _clear(arm, modes)
            continue
        per = []
        for n, e in edges.items():
            L = np.linalg.norm(cur[n][e[:, 0]] - cur[n][e[:, 1]], axis=1)
            rat = L / np.maximum(base[n], 1e-9)
            per.append((float(rat.max()), n, int((rat > rp.ACCEPT_EDGE_COUNT).sum())))
            kind = _kind(n)
            # 控点/空件不进 worst：它们本来就是零形变占位，混进 cloth 桶会把真实布料读数稀释
            # （ADR §十九：每资产 132 件 WGT-* 曾在 cloth 桶里刷出 p99.9 1.000 的假绿）。
            # 仍留在 `per` 行里，人眼要看得到它们没有形变。
            if kind != "control" and float(rat.max()) > worst[kind]["ratio"]:
                worst[kind] = {"ratio": round(float(rat.max()), 2), "part": n, "bone": used}
        per.sort(reverse=True)
        label = f"{bone}:{deg}" if used == bone else f"{bone}:{deg}->{used}"
        rows.append({"bone": label, "used": used, "move_mm": round(move, 2),
                     "worst": [{"part": p, "ratio": round(r, 2), "edges_gt_1_5": c}
                               for r, p, c in per[:3]]})
    _clear(arm, modes)
    return rows, worst


def audit_hair(arm, meshes, modes=None):
    if modes is None:
        modes = pose_state.capture_rotation_modes(arm)
    hair = [o for o in meshes if o.name.startswith("hair_long")]
    head = _big(meshes, "head")
    if not hair or head is None:
        return None
    _clear(arm, modes)
    R = {o.name: _co(o) for o in hair}
    RH = _co(head)
    out = {"parts": [o.name for o in hair], "neck": {}, "slip": {}, "sway": {}}
    if _pose(arm, resolve_pose_bone(arm, "neck") or "neck", 0, 30, modes):
        Q = {o.name: _co(o) for o in hair}
        QH = _co(head)
        out["neck"] = {"head_angle": round(_ang(RH, QH), 1),
                       "parts": {o.name: {"angle": round(_ang(R[o.name], Q[o.name]), 1),
                                          "move_mm": round(float(np.linalg.norm(
                                              Q[o.name] - R[o.name], axis=1).max()) * 1000, 1)}
                                 for o in hair}}
        dH = QH - RH
        for o in hair:
            r, q = R[o.name], Q[o.name]
            u = (r[:, 2].max() - r[:, 2]) / max(1e-9, float(np.ptp(r[:, 2])))
            m = u < 0.10
            if not m.any():
                continue
            idx = ((r[m][:, None, :] - RH[None, :, :]) ** 2).sum(-1).argmin(1)
            slip = np.linalg.norm((q - r)[m] - dH[idx], axis=1) * 1000
            out["slip"][o.name] = {"max": round(float(slip.max()), 1),
                                   "mean": round(float(slip.mean()), 1)}
    _clear(arm, modes)
    for b in arm.pose.bones:
        if b.name.endswith("_02") and "hair" in b.name:
            b.rotation_mode = "XYZ"
            b.rotation_euler = (math.radians(25), 0, 0)
    _flush()
    for o in hair:
        r, q = R[o.name], _co(o)
        u = (r[:, 2].max() - r[:, 2]) / max(1e-9, float(np.ptp(r[:, 2])))
        bands = []
        for a, b in ((0, .25), (.25, .5), (.5, .75), (.75, 1.01)):
            m = (u >= a) & (u < b)
            bands.append(round(float(np.linalg.norm(q[m] - r[m], axis=1).max()) * 1000, 1) if m.any() else 0.0)
        out["sway"][o.name] = bands
    _clear(arm, modes)
    return out


def audit_classify(meshes):
    """长壳离三条线多远：span 45% / top 85% / head_gap 3%（只报，不判）。"""
    clouds = {o.name: _world_co(o) for o in meshes}
    allco = np.vstack(list(clouds.values()))
    H = float(allco[:, 2].max() - allco[:, 2].min())
    z0 = float(allco[:, 2].min())
    head = _big(meshes, "head")
    hc = clouds[head.name] if head else None
    rows = []
    for o in meshes:
        co = clouds[o.name]
        zl, zh = float(co[:, 2].min()) - z0, float(co[:, 2].max()) - z0
        span, top = (zh - zl) / H, zh / H
        if span <= 0.30:
            continue
        gap = ps.head_gap_of(co, hc) / H
        margin = min(abs(span - rp.GEOM_SPAN_LONG), abs(top - rp.GEOM_TOP_HIGH),
                     abs(gap - rp.GEOM_HEAD_GAP))
        rows.append({"part": o.name, "span": round(span, 3), "top": round(top, 3),
                     "gap": round(gap, 3), "margin": round(margin, 3)})
    rows.sort(key=lambda d: d["margin"])
    near = [d for d in rows if d["margin"] < rp.ACCEPT_NEAR_MARGIN]
    return {"height": round(H, 4), "long_shells": rows, "near": near}


def xtalk_hits(xtalk, a):
    """只统计「不许动却动了」的格子。"""
    out = []
    for r in xtalk:
        forb = FORBID.get(r["bone"], set())
        for g, mm in r["displacement_mm"].items():
            if g in forb and mm > a["xtalk"]:
                out.append({"bone": r["bone"], "deg": r["deg"], "group": g, "mm": mm})
    return out


def audit_mesh_scope(meshes):
    """体检网格范围（纯函数）：返回 (绑定件名, 未绑定件名)。

    只收有 Armature modifier 的网格会让「丢修改器」的件从权重和/串扰/拉伸里整体消失；
    未绑定件必须单列并进 UNBOUND 判词（WGT-/VIS- 与 SECTION_* 渲染辅助体除外）。
    """
    bound, unbound = bs.mesh_scope(meshes)
    return [getattr(ob, "name", "") or "" for ob in bound], unbound


def semantic_cli_options(o):
    """`--semantic` 分支参数唯一解析入口：只看 parse_kv_argv 的结果，不读 sys.argv。"""
    flag = str(o.get("semantic", "")).strip().lower()
    return {"requested": flag not in ("", "0", "false", "no", "off"),
            "rules": o.get("rules"), "out": o.get("out")}


def verdict(st, hits, worst, hair, cls, a, strict=False, unbound=None, other=None):
    bad, warn = [], []
    if unbound:
        bad.append("UNBOUND")
    if other:
        bad.append("OTHER_ARMATURE")
    if st["lt_090"] > a["sum"]:
        bad.append("WEIGHT_SUM")
    if hits:
        bad.append("XTALK")
    if worst["skin"]["ratio"] > a["stretch_skin"]:
        bad.append("STRETCH_SKIN")
    if worst["cloth"]["ratio"] > a["stretch_cloth"]:
        bad.append("STRETCH_CLOTH")
    if worst["hair"]["ratio"] > a["stretch_hair"]:
        bad.append("STRETCH_HAIR")
    if hair:
        slip = max((v["max"] for v in hair["slip"].values()), default=0.0)
        if slip > a["slip"]:
            bad.append("HAIR_SLIP")
    if cls["near"]:
        (bad if strict else warn).append("NEAR_CLASS")
    return bad, warn



ARM_FAMILY = ("DEF-upper_arm.", "DEF-forearm.", "DEF-hand.", "DEF-palm.",
              "DEF-thumb.", "DEF-f_index.", "DEF-f_middle.", "DEF-f_ring.", "DEF-f_pinky.",
              "DEF-shoulder.")
SPINE_FAMILY = ("DEF-spine.",)
HAIR_ALLOW = ("DEF-spine.006", "hair_01", "hair_02", "DEF-spine.005")
CUFF_Z = (0.53, 0.66)
CUFF_X = 0.07


def _in_cuff(co):
    return CUFF_Z[0] <= co.z <= CUFF_Z[1] and abs(co.x) > CUFF_X


# 袖口区不设规则：袖口蕾丝与长发几何粘连、且垂在胯侧带 thigh 权是合理的，
# 该区语义不可判（"不可判 ≠ 已验证正确"）。只判干净区。
SEMANTIC = {
    "Body_hair": [{"region": "not_cuff", "allow": HAIR_ALLOW}],
    "HeadShell": [{"region": "all", "allow": ("DEF-spine.006",)}],
}


def _cuff_vids(ob):
    """面级袖口集：任一面有顶点落在盒内，该面全部顶点算袖口（与 420 顶点口径一致）。"""
    vids = set()
    for p in ob.data.polygons:
        if any(_in_cuff(ob.data.vertices[i].co) for i in p.vertices):
            vids.update(p.vertices)
    return vids


def _allowed(obj_name, co, in_cuff=False):
    rules = SEMANTIC.get(obj_name)
    if not rules:
        return None
    for r in rules:
        if r["region"] == "all":
            return r["allow"]
        if r["region"] == "cuff" and in_cuff:
            return r["allow"]
        if r["region"] == "not_cuff" and not in_cuff:
            return r["allow"]
    return None


def run_semantic(meshes):
    """部件-骨语义白名单：某区域该不该有某骨权重。
    注意：不看 Armature modifier —— 「件没绑定」正是要抓的对象，不能静默跳过。"""
    bad = {}
    targets = [ob for ob in bpy.data.objects
               if ob.type == "MESH" and ob.name in SEMANTIC]
    missing = sorted(set(SEMANTIC) - {ob.name for ob in targets})
    for ob in targets:
        rules = SEMANTIC.get(ob.name)
        if not rules:
            continue
        cv = _cuff_vids(ob)
        gname = {g.index: g.name for g in ob.vertex_groups}
        for v in ob.data.vertices:
            allow = _allowed(ob.name, v.co, v.index in cv)
            if allow is None:
                continue
            for g in v.groups:
                if g.weight <= 1e-4:
                    continue
                n = gname[g.group]
                inj = any(n.startswith(p) for p in allow)
                if not inj:
                    k = (ob.name, n)
                    bad[k] = bad.get(k, 0) + 1
    viol = [{"object": k[0], "bone": k[1], "verts": v} for k, v in
            sorted(bad.items(), key=lambda x: -x[1])]
    fail = bool(viol or missing)
    return {"verdict": "FAIL_SEMANTIC" if fail else "OK",
            "violations": viol[:12], "missing_objects": missing,
            "scan_objects": [o.name for o in targets]}


def _main_impl(argv=None) -> int:
    o = parse_kv_argv(argv) if argv is not None else parse_kv_argv()
    strict = bool(o.get("strict"))
    a = {"xtalk": float(o.get("xtalk", rp.ACCEPT_XTALK_MM)),
         "leak_dist": float(o.get("leak-dist", 0.12)),
         "leak_min": int(o.get("leak-min", 20)),
         "stretch_skin": float(o.get("stretch_skin", rp.ACCEPT_STRETCH_SKIN)),
         "stretch_cloth": float(o.get("stretch_cloth", rp.ACCEPT_STRETCH_CLOTH)),
         "stretch_hair": float(o.get("stretch_hair", rp.ACCEPT_STRETCH_HAIR)),
         "sum": float(o.get("sum", rp.ACCEPT_SUM_UNDER)),
         "slip": float(o.get("slip", rp.ACCEPT_SLIP_MM))}
    _objects = list(bpy.context.view_layer.objects)
    _all_meshes = [m for m in _objects if m.type == "MESH"]
    _want_arm = str(o.get("arm", "") or "")
    if _want_arm:
        # 多骨架文件（如 ArmA+ArmB 连续审计 / Metarig+RIG）：显式按名字选中骨架，
        # 不再让“绑定顶点最多”默默替调用方做决定。
        _arms = [x for x in bpy.data.objects if x.type == "ARMATURE"]
        arm = next((x for x in _arms if x.name == _want_arm), None)
        if arm is None:
            print("AUDIT arm 找不到骨架 %s（有：%s）"
                  % (_want_arm, ", ".join(x.name for x in _arms)))
            return 2
    else:
        # 主骨架口径与 cov/gate/views 统一：被绑定顶点最多的骨架；无绑定网格才回退旧选法
        arm = bs.pick_primary_armature(_all_meshes) or riglib.pick_armature() or wr._pick_arm()
    _scope = bs.scope_summary(_all_meshes, arm=arm)
    meshes, unbound, other = _scope["meshes"], _scope["unbound"], _scope["other"]
    # 显式 --arm 时，其他骨架属于调用方明确排除的另一个资产，不再用
    # OTHER_ARMATURE 阻断本次判词；默认自动选主骨架的严格口径保持不变。
    _other_verdict = None if _want_arm else other
    if arm is None or not meshes:
        print("NO_ARMATURE_WITH_MESH")
        return 2
    modes = pose_state.capture_rotation_modes(arm)
    pose_snap = pose_state.capture_pose_transform(arm)
    skipped, noop = [], []
    try:
        if unbound:
            print("AUDIT 未绑定网格（无 Armature modifier）：" + ", ".join(unbound))
        if _want_arm:
            print("AUDIT 指定骨架 %s" % arm.name)
            if other:
                print("AUDIT 其他骨架网格不在本次范围：" + "; ".join(
                    "%s(%s)" % (k, ",".join(v)) for k, v in other.items()))
        elif other:
            print("AUDIT 其他骨架网格未体检：" + "; ".join(
                "%s(%s)" % (k, ",".join(v)) for k, v in other.items()))
        try:
            riglib.fk_mode(arm)
        except Exception as e:                     # 非 rigify 骨不需要切
            print(f"WARN fk_mode 跳过：{e}", file=sys.stderr)
        _flush()

        role_diff = []
        if o.get("roles"):
            role_diff = enable_role_classification(meshes, arm)

        _sem_opt = semantic_cli_options(o)
        if _sem_opt["requested"]:
            global CUFF_Z, CUFF_X, SEMANTIC
            from core import assetrules
            _r = assetrules.load(_sem_opt["rules"])
            if _r:
                SEMANTIC = _r["semantic"]
                _c = _r["regions"]["cuff"]
                CUFF_Z, CUFF_X = tuple(_c["z"]), _c["abs_x"]
            sem = run_semantic([m for m in bpy.data.objects if m.type == "MESH"])
            from core import reportlib
            reportlib.emit("BIND_AUDIT", sem, _sem_opt["out"], limit=None)
            return 0 if sem["verdict"] == "OK" else 2

        print(f"AUDIT {os.path.basename(bpy.data.filepath)} rev{BIND_AUDIT_REV} "
              f"parts={len(meshes)} bones={len(arm.data.bones)}")
        st = audit_weights(arm, meshes)
        print(f"AUDIT weights sums<0.9 {st['lt_090']}% min {st['min']} | 越区件 {st['off_zone_verts']} 顶点"
              + (f"（{st['off_zone_parts'][0]['part']} 最多）" if st["off_zone_parts"] else ""))

        leaks = audit_leaks(arm, meshes, a["leak_dist"])
        def _zone(b):
            z = b.get("zones") or {}
            return "/".join(f"{k}{v}" for k, v in z.items() if v)
        lk = " | ".join(f"{b['bone']} {b['n']} max{b['max_mm']:.0f}mm"
                        + (f" {_zone(b)}" if _zone(b) else "")
                        for b in leaks["by_bone"][:3])
        print(f"AUDIT leak 离肢端骨>{a['leak_dist'] * 1000:.0f}mm 仍主导 {leaks['verts']} 顶点"
              + (f" | {lk}" if lk else ""))

        xtalk = audit_xtalk(arm, meshes, modes, skipped)
        hits = xtalk_hits(xtalk, a)
        xt = max((max(r["displacement_mm"].values(), default=0.0) for r in xtalk), default=0.0)
        if not any(r["displacement_mm"] for r in xtalk):
            print("AUDIT xtalk -（没有 GROUPS 前缀件：整模 Body 这类单件资产无从分组，只跳过不判）")
        print(f"AUDIT xtalk max {xt:.1f}mm（全矩阵）/ 越线格 {len(hits)}")
        for r in xtalk:
            cells = " ".join(f"{k}:{v:.1f}" for k, v in r["displacement_mm"].items())
            print(f"AUDIT   {r['bone']:16s}{r['deg']:3d}°  {cells}")

        stretch, worst = audit_stretch(arm, meshes, modes, skipped, noop)
        print(f"AUDIT stretch skin {worst['skin']['ratio']}x @{worst['skin']['part']}"
              f" | hair {worst['hair']['ratio']}x @{worst['hair']['part']}"
              f" | cloth {worst['cloth']['ratio']}x @{worst['cloth']['part']}")

        hair = audit_hair(arm, meshes, modes)
        if hair:
            slip = max((v["max"] for v in hair["slip"].values()), default=0.0)
            ang = {k: v["angle"] for k, v in hair["neck"].get("parts", {}).items()}
            print(f"AUDIT hair {len(hair['parts'])} 件 颈30° 转角 "
                  + " ".join(f"{k.replace('hair_long_', '')}:{v}°" for k, v in ang.items())
                  + f" | 滑移 max {slip:.1f}mm")
        else:
            print("AUDIT hair -（无 hair_long 件）")

        cls = audit_classify(meshes)
        if cls["near"]:
            print("AUDIT near-threshold " + " ".join(
                f"{d['part']}(span{d['span']}/top{d['top']}/gap{d['gap']})" for d in cls["near"]))

        if noop:
            print("AUDIT stretch noop %d/%d " % (len({n[0] for n in noop}), len(TESTS))
                  + " ".join("%s(%.2fmm)" % (n[0], n[2]) for n in noop)
                  + "（骨在、转不动肉：约束已被 glTF 烘焙掉，这些姿态没被测过）")
        if skipped:
            print("AUDIT skipped " + " ".join(sorted(set(skipped))) + "（这套骨架没有这些控制骨）")
            if len(set(skipped) | {n[0] for n in noop}) >= len(TESTS):
                print("VERDICT REFUSED 姿态表一根骨都对不上/全线空转，0.0mm 只是没动，不是没事")
                return 2

        bad, warn = verdict(st, hits, worst, hair, cls, a, strict,
                            unbound=unbound, other=_other_verdict)
        if noop:
            warn.append("POSE_NOOP(%d/%d)" % (len({n[0] for n in noop}), len(TESTS)))
        if leaks["verts"] >= a["leak_min"]:
            warn.append("WEIGHT_LEAK")
        print("VERDICT " + ("OK" if not bad else "FAIL " + " ".join(bad))
              + (" | WARN " + " ".join(warn) if warn else ""))
        for h in hits:
            print(f"AUDIT   XTALK {h['bone']}:{h['deg']} -> {h['group']} {h['mm']:.1f}mm")

        rep = {"file": bpy.data.filepath, "rev": BIND_AUDIT_REV, "thresholds": a,
               "selected_arm": arm.name,
               "pose_noop": [{"bone": n[0], "real": n[1], "move_mm": n[2]} for n in noop],
               "weights": st, "xtalk": xtalk, "stretch": stretch, "stretch_worst": worst,
               "hair": hair, "classify": cls, "xtalk_hits": hits, "leaks": leaks,
               "unbound_meshes": unbound, "other_armatures": other,
               "role_class": {"enabled": bool(o.get("roles")), "diff": role_diff},
               "verdict": bad or ["OK"], "warnings": warn, "strict": strict}
        if o.get("out"):
            # 非有限 float（如退化短边 L0=0 的 stretch 比值 inf）→ null：严格 JSON 落盘不许炸
            # （2026-12-17 莲 103 件 Tripo 分件实测：AUDIT 算出 inf，write_json allow_nan=False 直接抛错）
            write_json(o["out"], _finite_json(rep))
            print(f"JSON {o['out']}")

        shots = o.get("shots")
        if shots and bad:
            from core import pose_shot
            need = [r for r in xtalk if any(
                g in FORBID.get(r["bone"], set()) and mm > a["xtalk"]
                for g, mm in r["displacement_mm"].items())]
            axis_of = {t[0]: "xyz"[t[1]] for t in TESTS}
            for r in need:
                tag = f"xtalk_{r['bone'].replace('.', '_')}_{r['deg']}"
                pose_shot.main(["--", "--outdir", shots, "--tag", tag,
                                "--poses", f"{r['bone']}:{axis_of.get(r['bone'], 'x')}:{r['deg']}",
                                "--views", "front,side", "--res", rp.SHOT_GATE_RES,
                                "--heat", "--heat-thresh", str(a["xtalk"])])
            print(f"SHOTS {len(need)} 个越线姿态 -> {shots}")
        return 0 if not bad else 3
    finally:
        # 完整姿态事务：审计内部仍用 _clear 清临时姿态，但退出恢复进入前的真实
        # matrix_basis / rotation_mode / 约束 mute / IK_FK，而不是统一归零。
        pose_state.restore_pose_transform(arm, pose_snap, flush=_flush)


def main(argv=None) -> int:
    """入口：审计状态全部局部持有；无论正常返回还是中途抛异常，退出都恢复进入前的完整姿态（matrix_basis/mode/约束/IK_FK）。"""
    return _main_impl(argv)


if __name__ == "__main__":
    ensure_utf8_stdio()
    raise SystemExit(emit_rc(main()))
