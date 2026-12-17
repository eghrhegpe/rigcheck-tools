# -*- coding: utf-8 -*-
"""weight_rebind.py — 件级骨白名单重绑：把 heat 焊到隔壁肢体的权重赶出去

    blender -b x.blend --python weight_rebind.py -- --report [--json r.json]
    blender -b x.blend --python weight_rebind.py -- --fix --out x.fixed.blend [--smooth 6]
    blender -b x.blend --python weight_rebind.py -- --reheat --out x.reheat.blend

为什么要有（docs/1003 §十一）：
  拆件只解决了「壳的归属」，**没解决权重**——拆出来的每件仍背着整模那一次 heat 的遗产。
  丛雨私服实测（48 件，`head_follow=1` 版）：
    - 抬**右大臂** 40° → **左腿**走 178.6 mm、边长最坏拉伸 13.6×；腿件顶点最高 74% 权重
      挂在 `DEF-f_pinky.03.R`——A-pose 手贴腿，热扩散把手指焊到大腿/臀上；
    - 弯**右手小指** 40° → 左腿 23.4 mm（5.2×）；
    - 头壳（5,546 顶点）挂 `DEF-breast` 单点 0.26、`DEF-shoulder` 0.73、`DEF-spine.004` 0.68；
    - 35% 顶点权重和 <0.90（最差 0.428）。Blender 的 armature deform **会自己归一**
      （某件权重整体乘 0.5，逐点出图 0.0 mm 不变，已实测），本地看不出，
      导出到 three/Unity 这类不归一的运行时才偏（头壳 653 顶点 >5 mm、max 11.7 mm）。

做法：
  1. **件级骨白名单**（`zone_bones`，纯函数）：按件名前缀给允许的骨——腿件不许有手指/前臂，
     头件不许有 breast/shoulder，长发件只留自己那条链 + `DEF-spine.006`；
  2. 逐顶点留下白名单内的权重，其余丢弃；一个不剩的按「到骨段距离的四次方反比」在允许骨里
     重建（top 4），避免硬分配出尖刺；
  3. 归一（和为 1）；
  4. 可选 Laplacian 权重平滑（`--smooth N`，沿件内边扩散，只抹件内硬缝）。

边界：
  - 白名单按部位写死（`_ZONE_BONES`），骨架命名认不出时 `zone_bones` 返回 `None` = 该件不动；
  - 归一会把原资产掩盖住的**髋部硬缝**暴露成更大的边长拉伸（thigh 30° 从 2.8× 到 7.1×），
    平滑治不动（6 轮 7.1×、15 轮 8.0×），得按件重跑 heat 或手修（`docs/1003 §十一·边界`）；
  - 只改权重，不动几何/材质/骨架。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

try:                      # 纯函数要能被 selftest 导入
    import bpy           # noqa: F401
except ModuleNotFoundError:  # pragma: no cover
    bpy = None

sys.path.insert(0, str(Path(__file__).resolve().parent))
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rig.rig_profile import (WEIGHT_CUTOFF, WEIGHT_MAX_INFLUENCES,
                         WEIGHT_OFFZONE_LIFT, WEIGHT_SMOOTH_ITERS)
from rigcheck_util import ensure_utf8_stdio, parse_kv_argv, seg_dist, write_json
from rigcheck_util import side_of as _side_of  # noqa: E402

ensure_utf8_stdio()

WEIGHT_REBIND_REV = 2

# 带袖长衣的「袖子半径」：离臂骨超过这个距离的顶点不许吃臂权重，否则整片前襟被
# `upper_arm` 带着一起抬（芦花修后 p95 235mm、左半片连下摆整体掀起）。
COAT_SLEEVE_R = 0.05
# 碎件阈值：顶点少于这个数的件整件刚性挂最近骨。86 顶点的腕口碎块被 thumb.L/R 分食，
# 抬臂撕到 6.36×（芦花 G6 唯一的 skin 堵点），刚性后 ≈1.0×。
RIGID_MAX_VERTS = 120

_SPINE = ("DEF-spine", "DEF-spine.001", "DEF-spine.002",
          "DEF-spine.003", "DEF-spine.004", "DEF-spine.005", "DEF-spine.006")

# 件名前缀 → 允许的骨模板。`{s}` = 左右，**按顶点主导骨的左右定**，不按件名——
# 丛雨 `leg_L_01`（4,007 顶点）实测横跨 x -0.136…+0.151、主导骨 thigh.L 1,147 / thigh.R 1,147，
# 是「骨盆 + 两条大腿根」的合壳；只按件名定侧会把右腿强行吸到左大腿骨上。
_ZONE_BONES = {
    "leg": (("DEF-thigh.{s}", "DEF-thigh.{s}.001", "DEF-shin.{s}", "DEF-shin.{s}.001",
             "DEF-foot.{s}", "DEF-toe.{s}", "DEF-pelvis.{s}"),
            ("DEF-spine", "DEF-spine.001")),
    "foot": (("DEF-foot.{s}", "DEF-toe.{s}", "DEF-shin.{s}", "DEF-shin.{s}.001"), ()),
    "arm": (("DEF-shoulder.{s}", "DEF-upper_arm.{s}", "DEF-upper_arm.{s}.001",
             "DEF-forearm.{s}", "DEF-forearm.{s}.001", "DEF-hand.{s}",
             "DEF-palm.01.{s}", "DEF-palm.02.{s}", "DEF-palm.03.{s}", "DEF-palm.04.{s}",
             "DEF-thumb.01.{s}", "DEF-thumb.02.{s}", "DEF-thumb.03.{s}",
             "DEF-f_index.01.{s}", "DEF-f_index.02.{s}", "DEF-f_index.03.{s}",
             "DEF-f_middle.01.{s}", "DEF-f_middle.02.{s}", "DEF-f_middle.03.{s}",
             "DEF-f_ring.01.{s}", "DEF-f_ring.02.{s}", "DEF-f_ring.03.{s}",
             "DEF-f_pinky.01.{s}", "DEF-f_pinky.02.{s}", "DEF-f_pinky.03.{s}"),
            ("DEF-spine.003", "DEF-spine.004")),
    "hand": (("DEF-hand.{s}", "DEF-forearm.{s}", "DEF-forearm.{s}.001",
              "DEF-palm.01.{s}", "DEF-palm.02.{s}", "DEF-palm.03.{s}", "DEF-palm.04.{s}",
              "DEF-thumb.01.{s}", "DEF-thumb.02.{s}", "DEF-thumb.03.{s}",
              "DEF-f_index.01.{s}", "DEF-f_index.02.{s}", "DEF-f_index.03.{s}",
              "DEF-f_middle.01.{s}", "DEF-f_middle.02.{s}", "DEF-f_middle.03.{s}",
              "DEF-f_ring.01.{s}", "DEF-f_ring.02.{s}", "DEF-f_ring.03.{s}",
              "DEF-f_pinky.01.{s}", "DEF-f_pinky.02.{s}", "DEF-f_pinky.03.{s}"),
             ("DEF-spine.003", "DEF-spine.004")),
    "head": ((), ("DEF-spine.004", "DEF-spine.005", "DEF-spine.006")),
    # `DEF-spine.005` 是颈根：交领/立领件会吃到它（`cloth_top_01` 269 顶点实测越区）
    "cloth_top": (("DEF-breast.{s}", "DEF-shoulder.{s}", "DEF-upper_arm.{s}", "DEF-pelvis.{s}"),
                  ("DEF-spine.001", "DEF-spine.002", "DEF-spine.003", "DEF-spine.004",
                   "DEF-spine.005")),
    # 裙摆只认骨盆 + 大腿：带上 `shin` 会让长裙下半段被小腿拽着走
    # （芦花 `cloth_long_L_01` 抬腿 30° 实测 4.42× / 99 条边，去掉 shin 后 2.24× / 1 条）
    "cloth_long": (("DEF-pelvis.{s}", "DEF-thigh.{s}"),
                   ("DEF-spine", "DEF-spine.001", "DEF-spine.002")),
    # 连体外套（带袖长衣）：身段吃躯干/胯/腿，袖段吃肩/上臂/前臂。
    # 不能并进 `cloth_top`（缺 forearm，袖到手肘以下就断）也不能并进 `cloth_long`（缺臂骨，
    # 整件跟裙走）。芦花那件名叫 `hair_long_R_01`、实为连体外套的壳就是被前两条漏掉的。
    "coat": (("DEF-shoulder.{s}", "DEF-upper_arm.{s}", "DEF-upper_arm.{s}.001",
              "DEF-forearm.{s}", "DEF-forearm.{s}.001",
              "DEF-pelvis.{s}", "DEF-thigh.{s}"),
             ("DEF-spine", "DEF-spine.001", "DEF-spine.002", "DEF-spine.003",
              "DEF-spine.004", "DEF-spine.005")),
    "body": (("DEF-pelvis.{s}", "DEF-breast.{s}"), _SPINE),
    "hip": (("DEF-pelvis.{s}", "DEF-breast.{s}"), _SPINE),
}


def side_of(part_name: str) -> str:
    """名字里的左右（默认 "L"：资产本身非解剖对称，认不出时按左侧白名单走）。"""
    return _side_of(part_name, default="L")


def zone_bones(part_name: str, bone_names, dom_bone: str = "") -> set | None:
    """件名（+ 可选的主导骨）→ 允许的骨名集合；认不出返回 None（该件不动）。

    纯函数，不碰 bpy。左右优先取 `dom_bone` 的侧（逐点），否则取件名的侧。
    长发件单独一条：只留「自己那条链 + `DEF-spine.006`」，
    否则 §十 的收权会被整模 heat 的 thigh/spine 权重稀释回去。
    """
    bones = set(bone_names)
    n = part_name
    if n.startswith("hair_long"):
        tag = "DEF-hair_" + n.replace("hair_long", "long")
        own = {b for b in bones if b.startswith(tag)}
        if own:
            return own | {"DEF-spine.006"}
        # 骨架里没有这根发骨 → 这件"头发"没有可挂的链，只能掉到 head 上（芦花实测 100%
        # `DEF-spine.006`，抬臂 0 位移、G6 1.00× 假绿）。而拆件的头发件不可能没有骨：真发
        # 要么并进 head 壳、要么带链。所以"叫 hair 却没有发骨"基本就是**带袖长衣**，
        # 走 coat 白名单（躯干 + 肩/上臂/前臂 + 腿），让身段和袖段各自就近吃骨。
        return _coat_zone(bones)
    side = side_of(dom_bone) if re.search(r"[._](L|R)(?:[._]|$)", dom_bone or "") else side_of(n)
    if n.startswith("cloth_long"):
        return _cloth_long_zone(bones)
    # 旧资产（小春）命名别名：kimono/sleeve_trim/obi/hair_tail 都不是本项目的标准前缀，
    # 之前 zone_bones 一律返回 None → 整模重建会跳过这些件，只能一件件白名单（打地鼠）。
    # 按「件在身上的位置」给别名，等于把「逐件修」换成「整族一次重建」（ADR §十七）。
    if n.startswith(("kimono_01", "kimono_02")):
        return _coat_zone(bones)                  # 上半身：躯干 + 肩/上臂/前臂 + 胯/腿
    if n.startswith("kimono_03"):
        return _cloth_long_zone(bones)            # 下摆段：按裙件，只吃胯 + 大腿
    if n.startswith("sleeve_trim"):
        return _coat_zone(bones)                  # 袖口贴边：允许臂骨
    if n.startswith("obi"):
        out = {"DEF-spine.001", "DEF-spine.002", "DEF-pelvis.L", "DEF-pelvis.R"}
        return {b for b in out if b in bones} or None   # 腰带：腰段两根 + 胯
    if n.startswith(("hair_tail", "hair_bun", "hair_cap")):
        return {"DEF-spine.006"} & bones          # 没有发链骨：只能整根跟头，宁可僵不可撕
    if n.startswith(("face", "brow", "eyelid", "iris", "lash", "glint", "mouth", "neck_head")):
        return {b for b in _ZONE_BONES["head"][1] if b in bones} or None   # 头部件
    if n.startswith("shoe"):
        sd = side_of(n)
        out = {t.format(s=sd) for t in _ZONE_BONES["foot"][0]}
        return {b for b in out if b in bones} or None
    if n.startswith("skirt"):
        return _cloth_long_zone(bones)
    if n in ("body", "Body", "skin", "Skin"):
        # **整壳皮肤**（小春 `body` z 0.00–0.69，含腿脚与躯干）：白名单必须是全骨架，
        # 否则腿被锁在 spine/pelvis 上、膝盖不动（这件的 heat 权重本来就是全骨架）。
        # 只认**精确名**：`body_01` 这种横跨中线的胸段件仍走前缀规则、按主导骨定侧，
        # 否则左右侧白名单会互相越区（test_midline_piece_gets_both_sides 钉这条）。
        return set(bones)
    if n.startswith("coat"):
        return _coat_zone(bones)
    if _is_minimal_rig(bones):
        mz = _minimal_zone(n, bones)
        if mz:
            return mz
    for pref, (sided, plain) in _ZONE_BONES.items():
        if n.startswith(pref):
            out = {t.format(s=side) for t in sided} | set(plain)
            return {b for b in out if b in bones} or None
    return None


def _is_minimal_rig(bones) -> bool:
    """rig_stub 自建最小骨架（DEF-hips/spine/chest/neck/head + 四肢），没有 Rigify 的
    DEF-spine.00x / DEF-pelvis.{s} / DEF-breast.{s}。判据只认「有 DEF-hips 且无 DEF-spine.001」。"""
    return "DEF-spine.001" not in bones and "DEF-hips" in bones


def _min_pick(bones, roots) -> set:
    """最小骨架里按词根（去 DEF- 后第一段）挑骨，左右自动都给。"""
    out = set()
    for b in bones:
        core = b[4:] if b.startswith("DEF-") else b
        if core.lower().split(".")[0] in roots:
            out.add(b)
    return out


def _minimal_zone(part_name: str, bones) -> set | None:
    """最小骨架的件名分区兜底（2026-12-17 蕾娜实测）：原 Rigify 模板对
    body_hi/body_lo 只剩 {DEF-spine} → rebuild 整件单骨（G4 spine 47%、G6r FAIL 51%）；
    head 只剩 None → geo 兜底整件 {DEF-head} 刚性（G9 颈链接不上）；
    cloth_skirt 认不出 → 全集骨。这里按件名前缀映射到**实际存在的**词根骨：
      body*/hip* → 躯干（hips/spine/chest/neck）；head* → head/neck；
      cloth_skirt*/skirt*/cloth_long* → 胯+脊柱+两侧大腿。"""
    n = part_name
    if n.startswith(("body_", "body", "hip")):
        return _min_pick(bones, {"hips", "spine", "chest", "neck"}) or None
    if n.startswith("head"):
        return _min_pick(bones, {"head", "neck"}) or None
    if n.startswith(("cloth_skirt", "skirt", "cloth_long")):
        return (_min_pick(bones, {"hips", "spine"})
                | _min_pick(bones, {"thigh"})) or None
    return None


def legacy_rule(part_name: str) -> str:
    """旧件名表里匹配到哪条规则（给 breadth 清单的 legacy_source 用）。

    清单必须写清「legacy 是经验档」的来源：`legacy` 不是几何推断，而是这条名字规则
    在历史资产上跑出来的读数；不标来源，跨资产复用时会被误当「可泛化宽档」（ADR §十八.5）。
    """
    n = part_name
    if n.startswith("hair_long"):
        return "hair_long/own_chain+spine.006"
    if n.startswith("cloth_long"):
        return "cloth_long"
    if n.startswith(("kimono_01", "kimono_02")):
        return "kimono_01|02→coat"
    if n.startswith("kimono_03"):
        return "kimono_03→cloth_long"
    if n.startswith("sleeve_trim"):
        return "sleeve_trim→coat"
    if n.startswith("obi"):
        return "obi→spine.001/.002+pelvis"
    if n.startswith(("hair_tail", "hair_bun", "hair_cap")):
        return "hair_tail|bun|cap→spine.006"
    for pref in ("face", "brow", "eyelid", "iris", "lash", "glint", "mouth", "neck_head"):
        if n.startswith(pref):
            return f"{pref}→head"
    if n.startswith("shoe"):
        return "shoe→foot(side)"
    if n.startswith("skirt"):
        return "skirt→cloth_long"
    if n in ("body", "Body", "skin", "Skin"):
        return "body|skin(exact)→ALL"
    if n.startswith("coat"):
        return "coat"
    return "prefix:" + n.split("_")[0]


def _coat_zone(bones) -> set | None:
    """连体外套的白名单：**两侧都给**。

    外套横跨中线，左右袖各在一边；按"主导骨定侧"会把右袖那几十个顶点按 `spine.005`
    判到左侧（spine 没有 L/R），左右袖拿到同一侧的臂骨，抬一边时整片前襟被拉成三角披风
    （芦花 12-07 实测：529 顶点吃臂权重、z 跨 0.42–0.80，差异图是一整块三角形）。
    两侧都给之后，顶点各自的**到骨距离**会自己选对边。
    """
    sided, plain = _ZONE_BONES["coat"]
    out = set(plain)
    for sd in ("L", "R"):
        out |= {t.format(s=sd) for t in sided}
    return {b for b in out if b in bones} or None


def _cloth_long_zone(bones) -> set | None:
    """裙件白名单：**两侧都给**。合并成一件后名字里没有 L/R，按件名定侧会只给 thigh.L，
    右半条裙子拿不到右腿 → 抬右腿裙子不动、腿穿出（card1 实测 277 顶点全是 thigh.L）。"""
    sided, plain = _ZONE_BONES["cloth_long"]
    out = set(plain)
    for sd in ("L", "R"):
        out |= {t.format(s=sd) for t in sided}
    return {b for b in out if b in bones} or None


def dominant(groups):
    """[(骨名, 权重)] → 主导骨名（空则空串）。"""
    return max(groups, key=lambda t: t[1])[0] if groups else ""


def sum_stats(sums) -> dict:
    """权重和分布（纯列表，selftest 不启 Blender）。"""
    n = len(sums) or 1
    return {
        "verts": len(sums),
        "min": round(float(min(sums)), 3) if sums else 0.0,
        "lt_090": round(100.0 * sum(1 for x in sums if x < 0.90) / n, 1),
        "lt_099": round(100.0 * sum(1 for x in sums if x < 0.99) / n, 1),
    }


def far_ratio(groups, allowed) -> float:
    """越区权重占比。`groups` = [(骨名, 权重)]，`allowed` = 白名单或 None。"""
    if allowed is None:
        return 0.0
    tot = sum(w for _, w in groups)
    if tot <= 0:
        return 0.0
    return sum(w for n, w in groups if n not in allowed) / tot


def _pdist(p, a, b):
    ab = b - a
    den = float((ab * ab).sum())
    t = 0.0 if den < 1e-12 else max(0.0, min(1.0, float(((p - a) * ab).sum()) / den))
    return float(((p - (a + t * ab)) ** 2).sum()) ** 0.5


ARM_CHAIN = ("DEF-shoulder.", "DEF-upper_arm.", "DEF-forearm.", "DEF-hand.")

# 「肢端骨」：自带窄骨域，几何离骨段不会超过 ~10cm。零件远在 12cm 外却由它主导 =
# 权重越区（丛雨校服 25,431 顶点整模 heat，发丝垂到手边就整段挂 DEF-hand.L，抬臂拖出 752mm）。
# 刻意**不含** thigh/pelvis/spine/shoulder/head：长裙挂 thigh、长发挂 spine.006 是合法远距。
LIMB_END_PREFIX = ("hand", "palm", "f_", "thumb", "finger", "forearm", "upper_arm",
                   "foot", "toe", "shin")


def _bone_base(name):
    n = str(name)
    for pre in ("DEF-", "ORG-", "MCH-", "VIS-"):
        if n.startswith(pre):
            n = n[len(pre):]
    return n.lower()


def is_limb_end_bone(name):
    """是不是「骨域窄」的肢端骨（手/指/前臂/大臂/脚/趾/小腿）。"""
    return _bone_base(name).startswith(LIMB_END_PREFIX)


HAIR_FOLLOW_MIN = 0.75      # 低于此算「迟滞」：发片只拿到不到 3/4 的头部位移
HAIR_STR_MAX = 1.15         # 高于此算「失真」：边长 p99 已超过 15%（可见）


def hair_verdict(follow, str_p99, follow_min=HAIR_FOLLOW_MIN, str_max=HAIR_STR_MAX):
    """头发跟头方案的单格判词：PASS / LAG(迟滞) / DISTORT(失真) / NA(参照为0)。"""
    if follow is None:
        return "NA"
    if str_p99 is not None and str_p99 > str_max:
        return "DISTORT"
    if follow < follow_min:
        return "LAG"
    return "PASS"


def mix_share(z, z0, z1, power=1.0):
    """z 在 [z0,z1] 里的归一高度（0=底, 1=顶）；越界钳位。power 可压曲率。"""
    t = 0.0 if z1 <= z0 else (float(z) - float(z0)) / (float(z1) - float(z0))
    t = max(0.0, min(1.0, t))
    return t ** float(power)


def vertex_islands(nverts, edges):
    """连通分量 → 每顶点的岛标签（np.int32，长度 = 顶点数）。

    实现走 `core.topo.components`（唯一实现源）。**标签是体积降序编号，不是稳定身份**：
    同一岛内标签相同、不同岛不同，但编号本身跨轮次/跨网格不可比——`island_signature`
    就是为此存在的（顶点数 + z/x 范围）。现存消费方（`leak_preview._island_rows` 只拿
    标签当 `ids == r` 的掩码，行序按 flagged/nv 排）不依赖编号值。
    """
    import numpy as np
    from core.topo import components
    return components(int(nverts), edges)[0].astype(np.int32)


def island_signature(nv, bb_mm):
    """岛的稳定身份证：顶点数 + z/x 范围（毫米取整）。不随连通分量编号/顺序变。"""
    z0, z1 = int(round(bb_mm[2][0])), int(round(bb_mm[2][1]))
    x0, x1 = int(round(bb_mm[0][0])), int(round(bb_mm[0][1]))
    return "i%d-z%d-%d-x%d-%d" % (int(nv), z0, z1, x0, x1)


def reclaim_weights(p, targets, seg, k=3, power=4.0, cutoff=0.0):
    """点 p 的权重在 targets 里按「到骨段距离^-power」分给最近 k 根（和为 1）。

    单骨刚性回收会把发片曲率拉直（docs/1106 边界），所以在最近几根骨之间留一点
    混合：最近骨仍是主力，次近骨只吃零头，边界顶点不会整块瞬移。

    `cutoff > 0` 走「软截断」：全部候选先按 d^-power 归一，只丢权重 < cutoff 的零头，
    影响数由 cutoff 决定、不再受 k 硬帽（第 k+1 根骨从 0 连续长进来；多余影响数由导出期
    `weight_prune4` 类步骤裁，和现有管线口径一致）。硬 top-k 下 part_6 袖根
    `upper_arm.L` 0.145↔0 在 2–3mm 边上 → 抬臂 45° 3.42×。`cutoff == 0` 保持旧行为。
    """
    import numpy as np
    p = np.asarray(p, dtype=float)
    cand = sorted(((n, _pdist(p, np.asarray(a, float), np.asarray(b, float)))
                   for n, (a, b) in seg.items() if n in targets), key=lambda t: t[1])
    if not cand:
        return []
    kk = max(1, int(k))
    if cutoff and cutoff > 0:
        inv = [(n, 1.0 / max(d, 0.005) ** power) for n, d in cand]
        s0 = sum(w for _, w in inv) or 1.0
        keep = [(n, w) for n, w in inv if w / s0 >= cutoff]
        if not keep:
            keep = [(cand[0][0], 1.0)]
        s1 = sum(w for _, w in keep) or 1.0
        return [(n, w / s1) for n, w in keep]
    cand = cand[:kk]
    inv = [(n, 1.0 / max(d, 0.005) ** power) for n, d in cand]
    s0 = sum(w for _, w in inv) or 1.0
    return [(n, w / s0) for n, w in inv]


def _seg_matrix(P, names, seg):
    """点云到多骨段的距离矩阵 (N,T)，float64；按块广播，内存峰值与 N×T 同阶（只多一块）。"""
    import numpy as np
    P = np.asarray(P, dtype=float)
    T = len(names)
    if len(P) == 0 or T == 0:
        return np.zeros((len(P), T), dtype=float)
    A = np.asarray([seg[nm][0] for nm in names], dtype=float)       # (T,3)
    B = np.asarray([seg[nm][1] for nm in names], dtype=float)
    ab = B - A
    den = (ab * ab).sum(axis=1)                                     # (T,)
    small = den < 1e-12                                             # 与 _pdist 零长骨段判据一致
    inv_den = np.where(small, 1.0, den)
    D = np.empty((len(P), T), dtype=float)
    # 广播块大小：按 T 限幅，rigify 500 骨 × 大件也不会一次展开成数百 MB 中间量
    CH = max(64, min(2048, 2_000_000 // max(1, T * 3)))
    for s in range(0, len(P), CH):
        pb = P[s:s + CH]
        rel = pb[:, None, :] - A[None, :, :]                         # (b,T,3)
        dots = (rel * ab[None, :, :]).sum(axis=2)
        t = np.where(small[None, :], 0.0, np.clip(dots / inv_den[None, :], 0.0, 1.0))
        diff = rel - t[:, :, None] * ab[None, :, :]
        D[s:s + CH] = np.sqrt((diff * diff).sum(axis=2))
    return D


def _plan_part_block(P, names, seg, kk, power, cutoff):
    """一批顶点的向量化权重计划（语义与逐点 `reclaim_weights` 逐项一致）。"""
    import numpy as np
    n = len(P)
    T = len(names)
    if T == 0:
        return [[] for _ in range(n)]
    D = _seg_matrix(P, names, seg)
    W = 1.0 / np.maximum(D, 0.005) ** float(power)
    order = np.argsort(D, axis=1, kind="stable")   # 稳定排序：等距时保留 seg 顺序，与 sorted 一致
    out = []
    if cutoff and cutoff > 0:
        s0 = W.sum(axis=1, keepdims=True)
        s0 = np.where(s0 > 0.0, s0, 1.0)
        nw = W / s0
        keep = nw >= float(cutoff)
        any_keep = keep.any(axis=1)
        for i in range(n):
            js = order[i]
            if not any_keep[i]:              # 全被截掉 → 只留最近骨 1.0（reclaim_weights 旧语义）
                out.append([(names[int(js[0])], 1.0)])
                continue
            js = js[keep[i, js]]
            w = W[i, js]
            s1 = float(w.sum()) or 1.0
            out.append([(names[int(j)], float(x)) for j, x in zip(js, w / s1)])
    else:
        top = order[:, :min(max(1, int(kk)), T)]
        for i in range(n):
            js = top[i]
            w = W[i, js]
            s0 = float(w.sum()) or 1.0
            out.append([(names[int(j)], float(x)) for j, x in zip(js, w / s0)])
    return out


def plan_part(points, targets, seg, k=4, power=4.0, cutoff=0.0):
    """整件权重计划（L1 确定性）：返回 [[(骨, w), ...], ...]，与逐点 `reclaim_weights` 同口径。

    和 `fix()` 的差别：`fix` 只修**已有**权重（无权重顶点直接跳过，空件永远空）；
    这里从零开始给每个顶点算权重，所以「无骨架干拉建模」出来的件第一次绑就有满覆盖。
    纯函数：不碰 bpy，测试直接喂点列 + 骨段字典。`cutoff` 见 `reclaim_weights`。
    实现按批（4096 点）向量化距离矩阵 + 稳定排序；原来逐点调 reclaim_weights 在莲 103
    分件上产生 10 万次 _pdist/2 万次 sorted（rebuild profile 7.4s 热点）。
    """
    import numpy as np
    P = np.asarray(points, dtype=float)
    if P.ndim != 2 or len(P) == 0:
        return []
    names = [nm for nm in seg if nm in targets]   # 保留 seg 插入序，等距时与 sorted 稳定序一致
    if not names:
        return [[] for _ in range(len(P))]
    kk = max(1, int(k))
    out = []
    CH = 2048
    for s in range(0, len(P), CH):
        out.extend(_plan_part_block(P[s:s + CH], names, seg, kk, power, cutoff))
    return out


ARM_BONE_PREF = ("DEF-shoulder.", "DEF-upper_arm.", "DEF-forearm.", "DEF-hand.",
                  "DEF-palm.", "DEF-thumb.", "DEF-f_")


# 只放「袖段/袖口」：kimono_01/02 是胸腰件，臂骨从肩点斜穿胸腔，
# 按距离反比会抢走躯干侧面顶点（实测 kimono_02 2.52→8.88×，ADR §二十 R6）
KEEP_ARM_PREFIX = ("arm", "coat", "sleeve", "trim", "cuff")
KEEP_ARM_ROLES = ("accessory_sleeve", "skin_arm")


def arm_reach(xspan: float, char_h: float, h_ratio: float = 0.40) -> bool:
    """这件布是否**真的包住手臂**：横向跨度 ≥ 0.22×骨架高。

    为什么不用「整类 cloth_upper 一律放行」（ADR §二十.10）：
    unicorn `cloth_top` 含袖（xspan 0.526m），放行臂骨 4.90→4.34；但 card1/card2 的
    上衣 xspan 只有 0.28–0.29m，同样放行会 1.76→3.41、1.82→3.45 —— 整类放行是错的。
    几何上「跨到两只手」才是袖：实测 card1/card2 上衣 xspan/H = 0.29/0.28，
    unicorn 含袖上衣 0.53 → 阈值取 0.40（两者之间有 0.11 的空隙，不是贴着卡）。
    """
    if char_h <= 1e-6:
        return False
    return xspan >= h_ratio * char_h


ARM_SHARE_MIN = 0.5   # 件内「最近骨是臂链」的顶点占比 ≥ 它 → 这件包住手臂


def _seg_dists(pts, a, b):
    """点云到一段骨的距离（向量化，与 `_pdist` 同一欧氏口径）。"""
    import numpy as np
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    ab = b - a
    L2 = float(ab @ ab)
    rel = pts - a
    if L2 <= 1e-18:
        return np.linalg.norm(rel, axis=1)
    t = np.clip((rel @ ab) / L2, 0.0, 1.0)
    return np.linalg.norm(rel - t[:, None] * ab, axis=1)


WHOLE_BODY_SPAN_MIN = 0.75   # 件自身 z 跨度 ≥ 此比例 × 身高 → 合并全身件（不是拆出来的局部件）


def arm_geometry_from_points(pts, seg, char_h, *, lat=0, lo=0.60, hi=0.95, ratio=0.30,
                             dist=None, dist_names=None):
    """件级几何判据（纯函数）：这件几何里**真的有手臂**。

    三条任一成立即放行臂骨：
    1. 合并全身件：件自身 z 跨度 ≥ 0.75×身高，且肩高带沿左右轴 `lat` 的跨度 ≥ ratio×身高。
       单件全身网格（蕾娜 混元 v1 / 29,813 顶点，实测臂链最近骨只占 25.2%、但 z 跨度 1.0H、
       肩带跨度 0.717H）走最近骨占比只有 0.252 < ARM_SHARE_MIN → 臂骨被 strip_arm_bones
       全摘 → 抬臂 0 位移（蕾娜「手臂死骨」的根因）。全身件显然包住手臂，用「纵向覆盖 +
       肩带横向跨度」认它；分件资产的宽头/躯干壳 z 跨度只有 ~0.2H，不会被误放行。
    2. 给了 `seg`（骨名 → 段）→ 逐顶点最近骨占比 ≥ `ARM_SHARE_MIN`（袖子等局部件）。
    3. 没给 `seg` → 旧判据：肩高带沿左右轴 `lat` 的跨度 ≥ ratio×身高（仅兼容旧调用）。
    `lat` 是左右轴下标（0=x，1=y）：从全角色点云用 `riglib.lateral_axis` 取，
    不能再写死 p.x —— 手臂沿 Y 的 Tripo 原始朝向会让 x 只是前后轴。
    """
    import numpy as np
    pts = np.asarray(pts, dtype=float)
    if len(pts) == 0 or char_h <= 1e-6:
        return False
    band = pts[(pts[:, 2] >= lo * char_h) & (pts[:, 2] <= hi * char_h)]
    band_span = (float(band[:, int(lat)].max() - band[:, int(lat)].min()) if len(band) else 0.0)
    if (float(pts[:, 2].max() - pts[:, 2].min()) >= WHOLE_BODY_SPAN_MIN * char_h
            and band_span >= ratio * char_h):
        return True
    if seg:
        allnames = list(seg)
        armnames = {n for n in allnames if n.startswith(ARM_BONE_PREF)}
        if not armnames:
            return False
        if dist is not None and dist_names is not None:
            dmap = {n: i for i, n in enumerate(dist_names)}
            cols = [dmap[n] for n in allnames if n in dmap]
            use_names = [n for n in allnames if n in dmap]
            if not cols:
                return False
            D = dist[:, cols]
            arm_mask = np.array([n in armnames for n in use_names], dtype=bool)
            near = D.argmin(axis=1)
            return float(arm_mask[near].mean()) >= ARM_SHARE_MIN
        D = np.stack([_seg_dists(pts, *seg[n]) for n in allnames], axis=1)
        near = D.argmin(axis=1)
        arm_mask = np.array([n in armnames for n in allnames], dtype=bool)
        return float(arm_mask[near].mean()) >= ARM_SHARE_MIN
    return band_span >= ratio * char_h


def arm_in_geometry(ob, char_h, lo=0.60, hi=0.95, ratio=0.30, *, pts=None, seg=None, lat=0,
                    dist=None, dist_names=None):
    """这件几何里**真的有手臂**（bpy 包装：取世界坐标点云后交 `arm_geometry_from_points`）。

    为什么（ADR §二十.29）：合并成一件的全身皮肤（matsuri `Matsuri_Body` 26745 顶点）
    名字不带 arm/sleeve，role 是 skin，`strip_arm_bones` 就把臂骨全摘了 → 源文件里
    0.99 的 `DEF-upper_arm.L` 权重被重绑清零，G3 报「手臂死骨」。判几何而不是判名字。
    调用方应传 `pts`（已算好的世界坐标）与 `seg`（骨段），并给出全局左右轴 `lat`。
    """
    if char_h <= 1e-6 or not len(ob.data.vertices):
        return False
    if pts is None:
        import numpy as np
        mw = ob.matrix_world
        pts = np.array([(mw @ v.co)[:] for v in ob.data.vertices], dtype=float)
    return arm_geometry_from_points(pts, seg, char_h, lat=lat, lo=lo, hi=hi, ratio=ratio,
                                    dist=dist, dist_names=dist_names)


SIDE_VOTE_MIN = 0.10   # 最近骨投票 ≤ 它（或 ≥ 1−它）→ 件是单侧的，摘掉对侧骨


def prune_opposite_side(wl, pts, seg, side_vote_min=SIDE_VOTE_MIN, *, dist=None, dist_names=None):
    """件级左右隔离（纯函数）：最近骨投票几乎全在一侧时，摘掉对侧的 `.L`/`.R` 骨。

    为什么（2026-12-17 莲 Tripo 103 分件实测）：件名认不出左右（`tripo_part_9`）时
    `zone_bones` 给全集 → 一只鞋拿到 foot.R 0.85 + foot.L 0.09 的混权；抬左大腿 30° 时
    同件相邻顶点 foot.L 份额 0.15↔0.07 跳变，3.2 mm 的边拉到 3.84×（腿侧超 2× 的边
    几乎全是鞋/脚件贡献）。跨中线件（裙/躯干，投票在 0.1–0.9 之间）不剪，保持双侧。
    """
    import numpy as np
    pts = np.asarray(pts, dtype=float)
    sided = [n for n in seg if n.endswith(".L") or n.endswith(".R")]
    if len(pts) == 0 or len(sided) < 2:
        return wl
    if dist is not None and dist_names is not None:
        dmap = {n: i for i, n in enumerate(dist_names)}
        cols = [dmap[n] for n in sided if n in dmap]
        if len(cols) < 2:
            return wl
        D = dist[:, cols]
    else:
        D = np.stack([_seg_dists(pts, *seg[n]) for n in sided], axis=1)
    near = D.argmin(axis=1)
    is_l = np.array([n.endswith(".L") for n in sided])
    lshare = float(is_l[near].mean())
    if lshare <= side_vote_min:
        drop = ".L"
    elif lshare >= 1.0 - side_vote_min:
        drop = ".R"
    else:
        return wl
    return {n for n in wl if not n.endswith(drop)}


SIDE_GATE_MINORITY = 0.20   # 件内「最近左右骨在对侧」的顶点占比 ≤ 此值 → 可视作单侧件，逐顶点门控

def side_gate_plan(plan, pts, seg, minority=SIDE_GATE_MINORITY, *, dist=None, dist_names=None):
    """单侧件的逐顶点左右门控（纯函数）：顶点明确在右侧，就摘掉它身上所有 `.L` 骨零头。

    为什么（2026-12-17 莲 Tripo 103 分件 + 软截断实测）：无档件走全集骨距离赋权，软截断
    让第 5+ 根骨连续长进来后，右腿/右脚内侧出现 shin.L/foot.L 1–2% 的零头 —— 0.5–0.7 mm
    的细边上 1% 权重 × 关节位移 100+ mm 就是 3× 拉伸（part_1 thigh30 2.71×/28 边 →
    3.48×/39 边）。`prune_opposite_side` 按「件最近骨投票」整件剪，剪不了占比 13% 的
    合并件 part_1（右腿 + 跨到左侧的裆桥，单连通）；于是这里对**单侧件**逐顶点判边：
    `dL = min(到 .L 骨段距离)`、`dR` 同理，取近者那侧，丢掉对侧左右骨再归一（摘空则不动）。
    跨中线件（裙/躯干，少数侧占比 > minority）整件不碰 —— 实测 p4/p7 若也逐顶点门控，
    裙中线两侧 0↔1 翻面会新造 3.8× 边（实验 0.01 下 p4 1.87× → 3.84×）。
    只动 `.L`/`.R` 后缀骨，spine/head 等非左右骨原样保留。
    """
    import numpy as np
    pts = np.asarray(pts, dtype=float)
    if len(pts) == 0 or not plan:
        return plan
    L = [n for n in seg if n.endswith(".L")]
    R = [n for n in seg if n.endswith(".R")]
    if not L or not R:
        return plan
    if dist is not None and dist_names is not None:
        dmap = {n: i for i, n in enumerate(dist_names)}
        cL = [dmap[n] for n in L if n in dmap]
        cR = [dmap[n] for n in R if n in dmap]
        if not cL or not cR:
            return plan
        dL = np.min(dist[:, cL], axis=1)
        dR = np.min(dist[:, cR], axis=1)
    else:
        dL = np.min(np.stack([_seg_dists(pts, *seg[n]) for n in L], axis=1), axis=1)
        dR = np.min(np.stack([_seg_dists(pts, *seg[n]) for n in R], axis=1), axis=1)
    isL = dL < dR
    share = float(isL.mean())
    if min(share, 1.0 - share) > minority:
        return plan                      # 跨中线件：保持双侧混合
    out = []
    for i, lst in enumerate(plan):
        drop = ".R" if isL[i] else ".L"
        keep = [(n, w) for n, w in lst if not n.endswith(drop)]
        if not keep or len(keep) == len(lst):
            out.append(lst); continue
        tot = sum(w for _, w in keep) or 1.0
        out.append([(n, w / tot) for n, w in keep])
    return out


# 无档件（件名认不出，如 tripo_part_N）的「头区」几何兜底参数：
# 顶点到 head 骨段 ≤ 0.16H 的占比 ≥ 50% → 整件归 {head}。
# 2026-12-17 莲 103 分件实测：脸 0.94 / 头发 0.65 / 眼嘴唇发花(10,14,17,42…) 1.0 全部入选；
# 下一个非头件（肩褶 part_27）只有 0.28 —— 阈值落在 0.28–0.63 的宽空档里。
HEAD_SHARE_MIN = 0.5
HEAD_RADIUS = 0.16


def _head_bone_name(bones, seg):
    """deform 骨里「头骨」的名字：名字以 head 结尾的优先，其次 tail.z 最高的那根。"""
    names = [b for b in bones if b in seg]
    if not names:
        return None
    hit = [b for b in names if b.lower().endswith("head")]
    pool = hit or names
    return max(pool, key=lambda b: float(seg[b][1][2]))


def geo_zone_bones(bones, seg, pts, H, *, share_min=HEAD_SHARE_MIN, radius=HEAD_RADIUS,
                   dist=None, dist_names=None):
    """件名认不出时的几何兜底分区（纯函数）：与头骨贴近的件整件归 {头骨}，其余返回 None。

    为什么（2026-12-17 莲 Tripo 103 分件 + 实际渲染）：`zone_bones("tripo_part_*")` 返回
    None 后走「全集骨」距离赋权；头骨段只有 0.93–0.985H，脸/头发/五官都在它下面 → 距离
    更近的 chest/neck 抢走权重：头皮肤件 2,225 顶点里 2,128 个主导骨是 DEF-chest、只有
    33 个是 DEF-head。转头 35° 时脸最大位移 15mm（刚性应 46mm），眼/嘴/发花仍是
    chest/shoulder 刚性 —— 渲染里五官留在原地、头发从脸上滑过去。拉伸读数（1.07× 等）
    全部是绿的，所以必须用几何归属兜底，而不是看姿态拉伸。
    判据只用「骨位 + 件点云」，不写死 z：到 head 骨段的距离（欧氏）≤ radius·H 的顶点占比
    达 share_min → 整件 {head}。只认头区；其余仍回全集（不给未见过的区乱猜）。
    """
    import numpy as np
    pts = np.asarray(pts, dtype=float)
    if len(pts) == 0 or not H or H <= 0:
        return None
    hb = _head_bone_name(bones, seg)
    if hb is None:
        return None
    if dist is not None and dist_names is not None:
        idx = dist_names.index(hb) if hb in dist_names else None
        if idx is None:
            return None
        d = dist[:, idx]
    else:
        a, b = seg[hb]
        d = _seg_dists(pts, a, b)
    if float((d <= float(radius) * float(H)).mean()) >= float(share_min):
        return {hb}
    return None


GEO_CHAIN_SHARE_MIN = 0.60   # 无档件主链投票占比下限
GEO_CHAIN_OPPOSITE_MAX = 0.10  # 对侧同链（arm.L↔arm.R / leg.L↔leg.R）占比上限


def geo_chain_bones(bones, seg, pts, *, share_min=GEO_CHAIN_SHARE_MIN,
                    opposite_max=GEO_CHAIN_OPPOSITE_MAX, dist=None, dist_names=None):
    """无档件（件名认不出、且未被头区兜底收走）的肢体链几何锁定（纯函数）。

    为什么（2026-12-17 莲 103 分件实测）：tripo_part_27（136 顶点，z 0.72–0.88 的垂挂件）
    最近骨投票 arm.R 81.6%，但全骨距离赋权仍把 25 个顶点判给 DEF-spine.006（头骨）
    → forearm.R 100 + spine.006 25 混权，抬上臂 60° 拉出 6.77×。
    判据：整件最近骨投票 ≥share_min 落在单一肢体链、且对侧同链 ≤opposite_max → 白名单锁到
    这条链的全部骨（只留单链，链内按距离软截断依然连续）。对侧占比卡住的原因是双腿/双臂
    合壳（part_1/2：leg.L 0.64 / leg.R 0.35）不能锁死单侧，否则另一半腿失去权重。
    torso 多数锁躯干链（脊柱/骨盆/胸/头颈，按距离赋权），剔掉混入的 thigh/arm 边角；
    头区多数不走这里（geo_zone_bones 已先兜底）。
    """
    import numpy as np
    from collections import Counter
    from core.part_vote import chain_of_bone
    pts = np.asarray(pts, dtype=float)
    if len(pts) == 0:
        return None
    names = [n for n in bones if n in seg]
    if not names:
        return None
    if dist is not None and dist_names is not None:
        dmap = {n: i for i, n in enumerate(dist_names)}
        cols = [dmap[n] for n in names if n in dmap]
        use_names = [n for n in names if n in dmap]
        if not cols:
            return None
        D = dist[:, cols]
        names = use_names
    else:
        D = np.stack([_seg_dists(pts, *seg[n]) for n in names], axis=1)
    # 最近骨投票按「骨索引 → 链」bincount 聚合：旧写法对每个顶点重复 chain_of_bone(str)，
    # 莲 103 件产生 1.3 万次链判定（profile 0.4s），且 near 的 object 数组逐顶点建。
    chains = [chain_of_bone(str(n)) for n in names]
    uniq = list(dict.fromkeys(chains))
    ci = {c: i for i, c in enumerate(uniq)}
    bone_ci = np.array([ci[c] for c in chains], dtype=np.int64)
    near_idx = D.argmin(axis=1)
    counts = np.bincount(bone_ci[near_idx], minlength=len(uniq))
    top_i = int(counts.argmax())
    top = uniq[top_i]
    topn = int(counts[top_i])
    if topn / float(len(pts)) < float(share_min):
        return None
    if top == "torso":
        # 躯干多数件（莲 tripo_part_4 1587v 长裙/袍身上段）：只留躯干链（脊柱/骨盆/胸），
        # 剔掉 distance 全骨时混进来的 thigh/arm 边角权重——G6t 脊柱弯折曾 3.31×、
        # audit 大腿旋转 cloth 3.94×（DEF-thigh.L 拖裙摆），锁躯干后两者同源消失。
        return {n for n in names if chain_of_bone(n) == "torso"} or None
    kind, _dot, side = top.partition(".")
    if kind not in ("arm", "leg") or not side:
        return None
    opp = "%s.%s" % (kind, "L" if side == "R" else "R")
    oppn = int(counts[ci[opp]]) if opp in ci else 0
    if oppn / float(len(pts)) > float(opposite_max):
        return None
    out = {n for n in names if chain_of_bone(n) == top}
    return out or None


def strip_arm_bones(part_name: str, wl, role: str = "", allow_arm: bool = False,
                    *, semantic_bones=None):
    """非臂件把臂骨从白名单里摘掉（纯函数）。

    为什么（card1 H3.5 实测）：比例骨架的上臂骨从肩点斜穿胸腔内侧，胸/腰顶点到骨段
    只有 2cm，按距离四次方反比 → 躯干侧面顶点 0.947 归 `upper_arm.L`，紧邻顶点归脊柱，
    抬臂 20° 直接 16.4×。拆件之后袖子在 `arm_*` 件里，躯干件本来就不该有臂骨。
    """
    if part_name.startswith("hand"):
        # 手件只许臂链：手上被平均进来的脊柱权重会让「手随躯干、腕随手」撕开
        if semantic_bones is not None:
            return {n for n in wl if semantic_bones[n]["family"] != "spine"}
        return {n for n in wl if not n.startswith("DEF-spine")}
    if allow_arm:
        # 只对「几何上真包住手臂」的上衣放行（arm_reach 判定），不对整类放行
        return set(wl)
    if part_name.startswith(KEEP_ARM_PREFIX) or role in KEEP_ARM_ROLES:
        # 袖类必须留臂骨：按名字一刀切会把 `sleeve_trim_*` 的臂骨摘掉，
        # 袖口只剩 spine.003/.004 → 抬臂不动（跟随 105mm 的来源，ADR §二十）。
        return set(wl)
    if semantic_bones is not None:
        arms = {"shoulder", "upper_arm", "forearm", "hand", "finger"}
        return {n for n in wl if semantic_bones[n]["family"] not in arms}
    return {n for n in wl if not n.startswith(ARM_BONE_PREF)}


def stitch_plans(plans, allow=None, max_inf=4, quant=1e-5) -> int:
    """把「同一位置、分属不同件」的顶点权重取平均，返回被对齐的位置数。

    为什么必须做（card1 H3.5 实测）：拆件后同一圈接缝顶点被复制成 N 份，各件按自己的
    骨白名单算距离权重 → 袖根吃 `shoulder`、躯干吃 `spine.003`，抬臂 20° 时接缝两侧
    位移不同，G6 拉伸 p99.9 直接 6.39×。位置相同的点本应拿同一份权重，这就是那条约束。

    `allow`：件名 → 白名单。**两个件的白名单没有交集就不缝**——手正好垂在裙边、
    两腿在裆部贴在一起这类「不同曲面碰巧同点」不是切缝，混权重会把手/腿的位移
    带到裙子上（card1 实测 48.98×）。切缝两侧一定共享脊柱系骨头，交集非空。
    """
    from collections import defaultdict

    allow = allow or {}
    pos_map = defaultdict(list)
    for o, plan in plans:
        mw = o.matrix_world
        for vi, lst in enumerate(plan):
            p = mw @ o.data.vertices[vi].co
            pos_map[(round(p.x, 5), round(p.y, 5), round(p.z, 5))].append((o, vi, lst))
    touched = 0
    for items in pos_map.values():
        if len(items) < 2:
            continue
        names = {o.name for o, _vi, _lst in items}
        if allow:
            wl = [set(allow.get(n) or ()) for n in names]
            common = set.intersection(*wl) if all(wl) else set()
            if not common:
                continue
        acc = defaultdict(float)
        for _o, _vi, lst in items:
            for n, w in lst:
                acc[n] += w
        k = float(len(items))
        # **只留两边白名单里的交集**：头壳和上衣在领口同点，交集是 spine.004/.005，
        # 不能把上衣的 shoulder/upper_arm 平均进头壳（否则转头带肩、肩动扯头）。
        if common:
            acc = defaultdict(float, {n: w for n, w in acc.items() if n in common})
        tot = sum(acc.values())
        if tot <= 1e-9:
            continue
        merged = dict(sorted(((n, w / tot) for n, w in acc.items()), key=lambda t: -t[1])[:max_inf])
        tot2 = sum(merged.values()) or 1.0
        merged = [(n, w / tot2) for n, w in merged.items()]
        for _o, _vi, lst in items:
            lst[:] = merged   # 直接写回每个成员自己的计划列表（不查 id：bpy 代理的 id 不稳）
        touched += 1
    return touched


def _lbs_points(arm, ob, plan, pose_bone, deg):
    """不写权重，直接按 LBS 预算摆姿后的顶点位置（窄/宽白名单的 A/B 试算用）。"""
    import numpy as np
    from pose.pose_util import mute, set_world, unmute_all
    pb = arm.pose.bones[pose_bone]
    unmute_all(); mute(pb); set_world(pb, "x", deg)
    bpy.context.view_layer.update()
    M = {}
    for n in {n for lst in plan for n, _ in lst}:
        if n in arm.pose.bones:
            M[n] = np.array(arm.pose.bones[n].matrix @
                            arm.data.bones[n].matrix_local.inverted(), dtype=float)
    P = np.array([(ob.matrix_world @ v.co)[:] for v in ob.data.vertices], dtype=float)
    out = np.zeros_like(P)
    for vi, lst in enumerate(plan):
        acc = 0.0
        for n, w in lst:
            if n in M:
                m = M[n]
                out[vi] += w * (P[vi] @ m[:3, :3].T + m[:3, 3])
        acc += 1
    unmute_all()
    return out


def _plan_score(arm, ob, plan, rest, edges, bone, deg=70.0):
    """一根骨 ±deg 的 p99.9 + 尖刺占比，作为「这一档白名单好不好」的排序键。"""
    import numpy as np
    best = None
    for d in (deg, -deg):
        try:
            P = _lbs_points(arm, ob, plan, bone, d)
        except Exception:
            return 9.9, 1.0
        l0 = np.linalg.norm(rest[edges[:, 0]] - rest[edges[:, 1]], axis=1)
        l1 = np.linalg.norm(P[edges[:, 0]] - P[edges[:, 1]], axis=1)
        ok = l0 >= 0.002
        r = l1[ok] / l0[ok]
        rate = float(((r > 2.5) & ((l1[ok] - l0[ok]) > 0.010)).mean())
        v = float(np.quantile(r, 0.999)) + 3.0 * rate
        best = v if best is None else max(best, v)
    return best, rate


REBUILD_CUTOFF = WEIGHT_CUTOFF   # rebuild 默认软截断阈值（0 = 旧硬 top-k；与权重加工下限同一档 0.01）
REBUILD_POWER = 8.0              # rebuild 默认距离衰减：4→8 让软截断天然只留 ≤6 根，cap 到 4 影响只动 0.7% 顶点

def rebuild(arm, meshes, out_path, *, k=4, power=REBUILD_POWER, smooth=0, cutoff=REBUILD_CUTOFF, side_gate=True, stitch=False,
            roles=False, autobreadth=False, manifest=None, fold_bbones="", trace_path=None, semantic=False) -> dict:
    """把所有网格的权重**清空重建**，落盘。

    `stitch` 默认 **关**：card1 H3.5 实测「同位置跨件取平均」反而更坏（1.09× → 122×）——
    同位置的点分属不同曲面（手垂在裙边、两腿贴裆），平均会把别的部件的骨位移带过来。
    真要缝接缝，得先有「哪些重合点是切缝」的判据（按原壳 id 对齐），那是下一步。
    """
    import bpy
    import numpy as np

    bones = [b.name for b in arm.data.bones if b.use_deform]
    mw_a = arm.matrix_world
    # 必须是 ndarray：_pdist 用的是 numpy 的 .sum()，mathutils.Vector 没有
    # （rigid 路径只在小件上跑，巫女服三件都 >RIGID_MAX_VERTS，所以这个坑一直没露——小春的
    #  WGT 控件 32 顶点件一进整模重建就 AttributeError）
    seg = {b.name: (np.array((mw_a @ b.head_local)[:], dtype=float),
                    np.array((mw_a @ b.tail_local)[:], dtype=float)) for b in arm.data.bones}
    if trace_path or semantic:
        from rig.rig_bind_semantics import Bone, inspect, part_side, small_piece_region
        from weight.weight_bind_contract import audit, mesh_plan, trace_part
        rig = inspect([Bone(b.name, b.parent.name if b.parent else None,
                            tuple(mw_a @ b.head_local), b.use_deform) for b in arm.data.bones])
        trace_rows = {}
    rigid_names = set()
    stat = {"breadth": {}, "parts": 0, "rigid": 0, "verts": 0, "zero": 0, "min_sum": 1.0,
            "no_zone": [], "max_inf": 0, "stitched": 0}
    sums_all = []
    plans = []
    feats = None
    mrows = []
    if manifest:
        import breadth_manifest as bm
        mrows = bm.load(str(manifest).split(","))
        stat["manifest_rows"] = len(mrows)
    if roles:
        # 角色驱动（ADR §十八）：白名单不再按件名查表，而是「几何+权重特征 → 角色 → 骨族表达式」
        from part import part_features as pf
        from part import part_roles as pr
        allz = [(m.matrix_world @ v.co).z for m in meshes for v in m.data.vertices]
        H = (max(allz) - min(allz)) if allz else 1.0
        feats, raw_feats = {}, {}
        head_segments = ([seg[n] for n, row in rig["bones"].items() if row["family"] == "head"]
                         if semantic else [])
        for m in meshes:
            f = pf.features_for(m, H, bones)
            if f:
                raw_feats[m.name] = f
                head_region = False
                small_region = None
                if head_segments and pr.name_hint(m.name) == "skin_head" and f["verts"] < 64:
                    bb = f["bbox"]
                    center = np.array([(bb[i] + bb[i + 1]) * 0.5 for i in (0, 2, 4)])
                    head_region = min(_pdist(center, a, b) for a, b in head_segments) <= 0.10 * H
                if semantic and not f["top_bones"] and pr.is_small_fragment(f):
                    lineage = m.get("source_verts")
                    try:
                        ids = tuple(lineage) if not isinstance(lineage, (str, bytes)) else ()
                    except TypeError:
                        ids = ()
                    if (len(m.data.polygons) and len(ids) == f["verts"]
                            and all(type(idx) is int and idx >= 0 for idx in ids)
                            and len(set(ids)) == len(ids)):
                        pts = [(m.matrix_world @ v.co)[:] for v in m.data.vertices]
                        small_region = small_piece_region(m.name, pr.name_hint(m.name), pts, seg,
                                                          rig, H, split_surface=True)
                feats[m.name] = pr.propose(f, head_region=head_region, small_region=small_region)
        stat["roles"] = {n: p["role"] for n, p in feats.items()}
        stat["role_conf"] = {c: sum(1 for p in feats.values() if p["conf"] == c)
                            for c in ("high", "mid", "low")}
        stat["_raw"] = raw_feats
    import numpy as _np
    _cloud = (_np.concatenate([_np.array([(o.matrix_world @ v.co)[:] for v in o.data.vertices],
                                         dtype=float) for o in meshes], axis=0)
              if meshes else _np.zeros((0, 3)))
    _allz = _cloud[:, 2] if len(_cloud) else _np.zeros(1)
    _char_h = float(_allz.max() - _allz.min())
    # 左右轴从**全角色点云**取（riglib.lateral_axis，与 axis_guard/facing 同一取轴口径）。
    # 写死 x 的话，手臂沿 Y 的 Tripo 原始朝向会被当成「x 是左右」→ 全部袖子判无臂。
    from riglib import lateral_axis as _lateral_axis
    _lat = 0 if (_lateral_axis(_cloud) if len(_cloud) else "x") == "x" else 1
    stat["lateral_axis"] = "XY"[_lat]
    for o in meshes:
        bdec = "role"
        pts = np.array([(o.matrix_world @ v.co)[:] for v in o.data.vertices], dtype=float)
        # 一件一份共享距离矩阵：arm_in_geometry / prune_opposite_side / geo_zone / geo_chain
        # / side_gate_plan 原来各自重算（莲 profile 里 _seg_dists 6000+ 次、rebuild 几何段 0.7s）。
        _dnames = list(seg)
        _Dpart = _seg_matrix(pts, _dnames, seg)
        side_check = part_side(pts, o.name, rig) if trace_path or semantic else None
        if feats is not None:
            p = feats.get(o.name) or {}
            chosen_side = p.get("side", "L")
            if semantic and side_check["geometry"] in ("L", "R"):
                capability = {"shoe": "leg_chain", "skin_leg": "leg_chain", "skin_arm": "arm_chain"}
                cap = capability.get(p.get("role"))
                if cap and side_check["geometry"] in rig["capabilities"][cap]:
                    chosen_side = side_check["geometry"]
            wl = pr.zone_for(p.get("role", "unknown"), chosen_side, bones, rig=rig if semantic else None) if p else None
            if mrows:
                import breadth_manifest as bm
                fp = bm.fingerprint(raw_feats.get(o.name, {}), len(o.data.vertices))
                row = bm.match(mrows, o.name, fp)
                bdec = bm.decide(row)
                if bdec == "broad" and wl and not semantic:
                    role_b = ("cloth_coat" if p.get("role") in ("cloth_upper", "cloth_coat")
                              else p.get("role"))
                    wl = pr.mirrored(pr.zone_for(role_b, p.get("side", "L"), bones) or wl, bones)
                elif bdec == "legacy" and not semantic:
                    lw = zone_bones(o.name, bones)
                    if lw:
                        wl = lw
                stat.setdefault("breadth", {})[o.name] = bdec
        else:
            wl = zone_bones(o.name, bones)
        o["rig_role"] = (feats.get(o.name) or {}).get("role", "unknown") if feats else "unknown"
        # 记「这件实际用了哪个档」：跨尺交叉验证必须知道链用的是哪一档，
        # 否则会把「档不同」误判成「尺差」（kimono_01/02、unicorn 就是这么误判的）
        o["rig_breadth"] = bdec
        if trace_path:
            requested = None if wl is None else set(wl)
        if wl is None or len(wl) == 0:
            # 空集不是「白名单为空」而是「白名单里的骨这具骨架一个都没有」（rig_stub 的
            # 19 骨没有 DEF-spine.001..004 这族名字，`head` 档就返回空集）。按「无档」处理，
            # 否则下一行 sorted(wl)[0] 直接 IndexError（2026-12-14 芳乃实测）。
            wl = set() if semantic else set(bones)
            stat.setdefault("no_zone", []).append(o.name)
            if not semantic:
                # 无档件先过「头区几何兜底」：头像/头发/五官/发饰归 head，不再被 chest/neck 抢走
                _gz = geo_zone_bones(bones, seg, pts, _char_h, dist=_Dpart, dist_names=_dnames)
                if _gz:
                    wl = _gz
                    stat.setdefault("geo_zone", []).append((o.name, sorted(_gz)))
                else:
                    # 非头区无档件再过「肢体链锁定」：单一肢体链多数投票 → 只留该链，
                    # 防跨链混权（莲 tripo_part_27 forearm.R+spine.006 6.77×）
                    _gc = geo_chain_bones(bones, seg, pts, dist=_Dpart, dist_names=_dnames)
                    if _gc:
                        wl = _gc
                        stat.setdefault("geo_chain", []).append((o.name, sorted(_gc)))
        _role = (feats.get(o.name) or {}).get("role", "") if feats else ""
        allow_arm = ((len(pts) and _role == "cloth_upper" and arm_reach(
            float(pts[:, _lat].max() - pts[:, _lat].min()), _char_h))
            or arm_in_geometry(o, _char_h, pts=pts, seg=seg, lat=_lat,
                               dist=_Dpart, dist_names=_dnames))
        if trace_path:
            before_filter = set(wl)
        wl = strip_arm_bones(o.name, wl, _role, allow_arm=allow_arm,
                             semantic_bones=rig["bones"] if semantic and rig["profile"] == "generic" else None)
        _wl_pre = wl
        wl = prune_opposite_side(wl, pts, seg, dist=_Dpart, dist_names=_dnames)
        if len(wl) != len(_wl_pre):
            stat.setdefault("side_pruned", []).append(o.name)
        if trace_path:
            after_filter = set(wl)
        stat["parts"] += 1
        if semantic and (not wl or not len(pts)):
            plan, method = [[] for _ in pts], "no_candidates"
        elif len(pts) <= RIGID_MAX_VERTS:
            ctr = pts.mean(axis=0)
            cands = [(n, _pdist(ctr, *seg[n])) for n in wl if n in seg]
            if cands:
                near = min(cands, key=lambda t: t[1])[0]
            elif wl:
                near = sorted(wl)[0]
            else:
                near = sorted(seg)[0]      # 白名单被 strip 空：退回最近骨，别崩
            plan = [[(near, 1.0)] for _ in pts]
            if trace_path:
                method = "rigid" if cands else "rigid_fallback"
            stat["rigid"] += 1
            rigid_names.add(o.name)
        else:
            if trace_path:
                method = "distance"
            plan = plan_part(pts, wl, seg, k=k, power=power, cutoff=cutoff)
            if side_gate:
                _gated = side_gate_plan(plan, pts, seg, dist=_Dpart, dist_names=_dnames)
                if _gated is not plan:
                    plan = _gated
                    stat.setdefault("side_gated", []).append(o.name)
            if autobreadth and feats is not None and (feats.get(o.name) or {}).get("role") in pr.CLOTH_ROLES:
                wl2 = pr.mirrored(wl, bones)
                if wl2 != wl:
                    plan2 = plan_part(pts, wl2, seg, k=k, power=power, cutoff=cutoff)
                    edges = np.array([[e.vertices[0], e.vertices[1]] for e in o.data.edges])
                    probe = min(((n, _pdist(pts.mean(axis=0), *seg[n])) for n in wl if n in seg),
                                key=lambda t: t[1], default=(None, 0.0))[0]
                    if probe:
                        s1, _ = _plan_score(arm, o, plan, pts, edges, probe)
                        s2, _ = _plan_score(arm, o, plan2, pts, edges, probe)
                        pick = "broad" if s2 < s1 - 0.02 else "narrow"
                        if pick == "broad":
                            plan, wl = plan2, wl2
                        stat.setdefault("autobreadth", []).append(
                            (o.name, round(s1, 2), round(s2, 2), pick))
        if trace_path:
            trace_rows[o.name] = dict(vertices=len(pts), requested=requested,
                                      before_filter=before_filter, after_filter=after_filter,
                                      final_candidates={near} if method.startswith("rigid") else set(wl),
                                      method=method, initial_zero=sum(not any(w > 0 for _, w in r) for r in plan),
                                      role=(feats or {}).get(o.name),
                                      geometric_sleeve=bool(allow_arm), breadth=bdec,
                                      side=side_check)
            if semantic:
                trace_rows[o.name]["chosen_side"] = chosen_side
        plans.append((o, plan, wl))
    if stitch:
        stat["stitched"] = stitch_plans([(o, plan) for o, plan, _w in plans],
                                        allow={o.name: wl for o, _p, wl in plans}, max_inf=k)
    for o, plan, _w in plans:
        for g in list(o.vertex_groups):
            o.vertex_groups.remove(g)
        groups = {}
        for vi, lst in enumerate(plan):
            for n, w in lst:
                if w <= 0:
                    continue
                if n not in groups:
                    groups[n] = o.vertex_groups.new(name=n)
                groups[n].add([vi], float(w), "REPLACE")
        stat["verts"] += len(plan)
        inf = max((len(x) for x in plan), default=0)
        stat["max_inf"] = max(stat["max_inf"], inf)
        for lst in plan:
            s_ = sum(w for _, w in lst)
            if s_ <= 0:
                stat["zero"] += 1
            sums_all.append(s_)
            stat["min_sum"] = min(stat["min_sum"], s_)
    # 件内 Laplacian（默认 0=不引入算子，便于复现）。要它的原因只有一个：
    # top-k 截断会在「第 k 与第 k+1 名距离打平」处翻面，相邻顶点第 4 项在两根骨之间跳
    # （unicorn arm_R 腋下 v908/v923：forearm.R.001 0.10 ↔ spine.003 0.10，抬臂 60° 撕 3.3×）。
    # 截断翻面是**逐顶点**决定的，只能靠邻接平均把它抹平；刚性件不参与，否则被抹成半刚。
    if cutoff and cutoff > 0:
        # 软截断不再有 top-k 硬帽：默认 power=8 时 max_inf 也只有 5–6，这里按
        # WEIGHT_MAX_INFLUENCES(4) 收口（与 smooth 后的 cap 同一函数，先截再归一）。
        stat["capped"] = cap_influences(meshes, WEIGHT_MAX_INFLUENCES)
        stat["max_inf"] = min(stat["max_inf"], WEIGHT_MAX_INFLUENCES)
    if smooth:
        _smooth_all([o for o in meshes if o.name not in rigid_names], int(smooth))
        # 平滑会把邻点的第 5/6 根骨带进来，超出引擎 4 影响预算，所以抹完必须重新截断
        stat["capped"] = cap_influences([o for o in meshes if o.name not in rigid_names], k)
        stat["smooth"] = int(smooth)
    if trace_path:
        deform = set(bones)
        rows = {}
        for o in meshes:
            d = trace_rows[o.name]
            actual = audit(mesh_plan(o), deform, allowed=d["final_candidates"])
            evidence = {key: d.pop(key) for key in ("role", "geometric_sleeve", "breadth", "side")}
            if semantic:
                evidence["chosen_side"] = d.pop("chosen_side")
                arm_sides = {rig["bones"][b]["name_side"] for b in d["final_candidates"]
                             if b in rig["bones"] and rig["bones"][b]["family"] == "upper_arm"}
                if (evidence["geometric_sleeve"] and evidence["side"]["geometry"] == "both"
                        and (evidence["role"] or {}).get("role") == "cloth_upper"
                        and len(arm_sides & {"L", "R"}) < 2):
                    evidence["warnings"] = ["BILATERAL_SLEEVE_UNDERMODELED"]
            rows[o.name] = trace_part(**d, written_zero=actual["zero"]) | evidence | {"written": actual}
        from hashlib import file_digest
        with open(bpy.data.filepath, "rb") as source:
            source_sha = file_digest(source, "sha256").hexdigest()
        write_json(trace_path, {"rev": 1, "source_sha256": source_sha, "rig": rig, "parts": rows, "smooth": smooth,
                                "stitch": bool(stitch), "candidate_limit": k, "semantic_mode": bool(semantic)})
    stats = sum_stats(sums_all)
    stat.update(stats)
    print(f"REBUILD parts={stat['parts']} verts={stat['verts']} rigid={stat['rigid']} "
          f"zero={stat['zero']} min_sum={stat['min_sum']:.3f} "
          f"lt0.90={stats['lt_090']}% max_inf={stat['max_inf']} seam={stat['stitched']} "
          f"no_zone={stat['no_zone']}")
    if stat.get("breadth"):
        bs = {}
        for v in stat["breadth"].values():
            bs[v] = bs.get(v, 0) + 1
        print("BREADTH " + " ".join(f"{k}={v}" for k, v in sorted(bs.items())))
    for row in stat.get("autobreadth", []):
        print(f"AUTOBREADTH {row[0]} narrow={row[1]} broad={row[2]} → {row[3]}")
    # 件级/资产级「折段」声明（ADR §二十.13/§二十.14）：多段 B-Bone 的顶点会落进不同段矩阵，
    # 相邻顶点跨段即跳变。只有作者骨架（unicorn）靠它救命；对 LBS 资产是 no-op，
    # 对 matsuri 反而更差（2.92→3.02），所以**默认不折**，由调用方显式点名骨链。
    n_fold = 0
    pats = [t.strip() for t in str(fold_bbones).split(",") if t.strip()]
    if pats:
        for b in arm.data.bones:
            if b.bbone_segments > 1 and any(t in b.name for t in pats):
                b.bbone_segments = 1
                n_fold += 1
        print("白名单重绑 FOLD_BBONE %d 根 → 单段（%s）" % (n_fold, ",".join(pats)))
    stat["fold_bbone"] = n_fold
    if n_fold:
        import bpy as _b
        stat["fold_bbone_tested_on"] = "blender %s" % _b.app.version_string
    _stamp_source(arm, "rebuild")
    bpy.ops.wm.save_as_mainfile(filepath=str(out_path))
    print(f"→ {out_path}")
    return stat


def _segments(arm):
    import numpy as np
    return {b.name: (np.array(b.head_local[:]), np.array(b.tail_local[:])) for b in arm.data.bones}


def _pick_arm():
    import bpy as _b
    arms = [o for o in _b.data.objects if o.type == "ARMATURE"]
    return max(arms, key=lambda o: len(o.data.bones)) if arms else None


def _meshes():
    import bpy as _b
    return [o for o in _b.data.objects
            if o.type == "MESH" and any(m.type == "ARMATURE" for m in o.modifiers)]


def report(arm, meshes, json_path=None) -> dict:
    seg = _segments(arm)
    sums_all = []
    parts = []
    for o in meshes:
        piece_none = zone_bones(o.name, seg.keys()) is None
        sums = [sum(g.weight for g in v.groups) for v in o.data.vertices]
        sums_all += sums
        far = tot = 0.0
        top = (0.0, "")
        for v in o.data.vertices:
            gs = [(o.vertex_groups[g.group].name, g.weight) for g in v.groups]
            wl = None if piece_none else zone_bones(o.name, seg.keys(), dominant(gs))
            for nm, w in gs:
                tot += w
                if wl is not None and nm not in wl:
                    far += w
                    if w > top[0]:
                        top = (w, nm)
        parts.append({"name": o.name, "verts": len(o.data.vertices),
                      "offzone_ratio": round(far / tot, 3) if tot else 0.0,
                      "offzone_top": top[1], "offzone_top_w": round(top[0], 2)})
    parts.sort(key=lambda d: -d["offzone_ratio"])
    rep = {"rev": WEIGHT_REBIND_REV, "parts": len(parts),
           "weight_sum": sum_stats(sums_all),
           "offzone_parts_gt10pct": sum(1 for d in parts
                                     if d["offzone_ratio"] > WEIGHT_OFFZONE_LIFT),
           "worst": parts[:12]}
    if json_path:
        write_json(json_path, rep)
    print(f"件数 {rep['parts']}  权重和 <0.90 的顶点 {rep['weight_sum']['lt_090']}%"
          f"（最低 {rep['weight_sum']['min']}）")
    print(f"越区权重 >10% 的件 {rep['offzone_parts_gt10pct']} 个：")
    for d in parts[:8]:
        print(f"  {d['name']:18s} v={d['verts']:5d} 越区 {100*d['offzone_ratio']:5.1f}%"
              f"  最大 {d['offzone_top_w']:.2f}@'{d['offzone_top']}'")
    return rep


def fix(arm, meshes, out_path, smooth=WEIGHT_SMOOTH_ITERS, max_inf=WEIGHT_MAX_INFLUENCES) -> dict:
    import numpy as np
    seg = _segments(arm)
    stat = {"parts": 0, "untouched": 0, "verts": 0, "offzone_verts": 0, "refill": 0,
            "rigid": 0}
    rough = []
    for o in meshes:
        if zone_bones(o.name, seg.keys()) is None:
            stat["untouched"] += 1
            continue
        stat["parts"] += 1
        wl_piece = zone_bones(o.name, seg.keys())
        is_coat = o.name.startswith(("coat", "hair_long")) and any(
            n in wl_piece for n in ("DEF-upper_arm.L", "DEF-upper_arm.R",
                                    "DEF-forearm.L", "DEF-forearm.R"))
        if RIGID_MAX_VERTS and len(o.data.vertices) <= RIGID_MAX_VERTS:
            pts = np.array([v.co[:] for v in o.data.vertices])
            ctr = pts.mean(axis=0)
            near = min(((n, _pdist(ctr, *seg[n])) for n in wl_piece if n in seg),
                       key=lambda t: t[1], default=(None, 0.0))[0]
            plan = {}
            for v in o.data.vertices:
                plan[v.index] = [(near or sorted(wl_piece)[0], 1.0)]
            stat["rigid"] += 1
            stat["verts"] += len(plan)
            rough.append((o, plan))
            continue
        plan = {}
        for v in o.data.vertices:
            ws = [(o.vertex_groups[g.group].name, g.weight) for g in v.groups]
            if not ws:
                continue
            wl = zone_bones(o.name, seg.keys(), dominant(ws))
            if is_coat:   # 袖子半径门：远离臂骨的顶点把臂骨从白名单里摘掉
                p0 = np.array(v.co[:])
                wl = {n for n in wl if not n.startswith(ARM_CHAIN)
                      or _pdist(p0, *seg[n]) <= COAT_SLEEVE_R} or wl
            keep = [t for t in ws if t[0] in wl]
            if not keep:
                p = np.array(v.co[:])
                cand = sorted(((n, _pdist(p, *seg[n])) for n in wl if n in seg),
                              key=lambda t: t[1])[:max_inf]
                if not cand:
                    keep = [(sorted(wl)[0] if wl else sorted(seg)[0], 1.0)]
                else:
                    inv = [(n, 1.0 / max(d, 0.005) ** 4) for n, d in cand]
                    s0 = sum(w for _, w in inv) or 1.0
                    keep = [(n, w / s0) for n, w in inv]
                stat["refill"] += 1
            s_new = sum(w for _, w in keep) or 1.0
            if len(keep) != len(ws):
                stat["offzone_verts"] += 1
            plan[v.index] = [(n, w / s_new) for n, w in keep]
            stat["verts"] += 1
        for g in o.vertex_groups:
            g.remove(range(len(o.data.vertices)))
        cache = {}
        for vi, lst in plan.items():
            for n, w in lst:
                if n not in cache:
                    cache[n] = o.vertex_groups.get(n) or o.vertex_groups.new(name=n)
                cache[n].add([vi], min(1.0, w), "REPLACE")
    if smooth:   # 刚性碎件不参与平滑，否则会被邻件抹成半刚
        skip = {o.name for o, _ in rough}
        _smooth_all([o for o in meshes if o.name not in skip], smooth)
    _stamp_source(arm, "rebuild")
    bpy.ops.wm.save_as_mainfile(filepath=out_path)
    stat["smooth"] = smooth
    print(f"白名单重绑 {stat}")
    print(f"→ {out_path}")
    return stat


WEIGHTS_SOURCE_KEY = "rigcheck_weights_source"


def _stamp_source(arm, source: str) -> None:
    """在骨架上盖「这份权重从哪来」的戳（gate/账本可读）。

    为什么（ADR §二十.29）：G2 口径错了两年，凡是「源权重和 <0.9」的资产都会被 rebuild；
    修好口径后要靠这个字段把「artist|heat|rebuild|fix」分清楚，才能查出哪些资产被误降级。
    """
    try:
        arm[WEIGHTS_SOURCE_KEY] = str(source)
    except (AttributeError, TypeError, RuntimeError):
        pass


def keep_weights(arm, meshes, out_path) -> dict:
    """原样保留权重落盘（只盖 provenance 戳），供「源资产已蒙皮」的资产跳过重绑。

    判据只在**闸门**里：覆盖不到 99% 时 gate G2 会判红，这里不提前拦截——
    因为「和 0.5–0.9」是正常的美术手刷（Blender 变形时归一化，ADR §二十.29），
    不能拿它当「没权重」。
    """
    deform = {b.name for b in arm.data.bones if b.use_deform}
    total = good = 0
    for m in meshes:
        names = [g.name for g in m.vertex_groups]
        for v in m.data.vertices:
            total += 1
            s = sum(gr.weight for gr in v.groups
                    if names[gr.group] in deform and gr.weight > 0)
            if s > 1e-4:
                good += 1
    stat = {"keep": True, "verts": total, "covered": good,
            "cov": round(good / max(1, total), 4)}
    _stamp_source(arm, "source")
    bpy.ops.wm.save_as_mainfile(filepath=str(out_path))
    print("权重保留 KEEP 覆盖 %.1f%%（%d/%d）→ %s"
          % (100 * stat["cov"], good, total, out_path))
    return stat


def cap_influences(meshes, k=4) -> int:
    """每顶点只留最大的 k 组并归一（平滑后必做：引擎/glTF 只吃 4 影响）。

    返回「被截断的顶点数」。**归一很关键**：挑完 top-k 权重和会小于 1，不补平均会让
    整件位移不足（看起来像「没绑住」）。
    """
    import numpy as np
    n_cut = 0
    for o in meshes:
        nv, ng = len(o.data.vertices), len(o.vertex_groups)
        if nv < 2 or ng == 0:
            continue
        W = np.zeros((nv, ng), dtype=np.float32)
        for v in o.data.vertices:
            for g in v.groups:
                W[v.index, g.group] = g.weight
        n_cut += int(((W > 1e-6).sum(1) > k).sum())
        if ng > k:
            keep = np.argpartition(-W, k - 1, axis=1)[:, :k]
            mask = np.zeros_like(W, dtype=bool)
            np.put_along_axis(mask, keep, True, axis=1)
            W = W * mask
        s = W.sum(1)
        s[s <= 1e-9] = 1.0
        W /= s[:, None]
        for gi, g in enumerate(o.vertex_groups):
            col = W[:, gi]
            g.remove(range(nv))
            for vi in np.nonzero(col > 0)[0]:
                g.add([int(vi)], float(col[vi]), "REPLACE")
    return n_cut


def _smooth_all(meshes, iterations):
    """沿件内边做 Laplacian 权重平滑（`bpy.ops.object.vertex_group_smooth` 在 headless 下 poll 不过）。"""
    import numpy as np
    for o in meshes:
        me = o.data
        nv, ng = len(me.vertices), len(o.vertex_groups)
        if nv < 3 or ng == 0 or not len(me.edges):
            continue
        W = np.zeros((nv, ng), dtype=np.float32)
        for v in me.vertices:
            for g in v.groups:
                W[v.index, g.group] = g.weight
        E = np.array([e.vertices[:] for e in me.edges])
        deg = np.bincount(E[:, 0], minlength=nv) + np.bincount(E[:, 1], minlength=nv)
        deg[deg == 0] = 1
        for _ in range(iterations):
            acc = np.zeros_like(W)
            np.add.at(acc, E[:, 0], W[E[:, 1]])
            np.add.at(acc, E[:, 1], W[E[:, 0]])
            W = 0.5 * W + 0.5 * (acc / deg[:, None])
        W[W < WEIGHT_CUTOFF] = 0.0
        s = W.sum(1)
        s[s == 0] = 1.0
        W /= s[:, None]
        for gi, g in enumerate(o.vertex_groups):
            col = W[:, gi]
            g.remove(range(nv))
            for vi in np.nonzero(col > 0)[0]:
                g.add([int(vi)], float(col[vi]), "REPLACE")



def whitelist_union(obj, bone_names) -> set:
    """一件的白名单并集：逐顶点按主导骨定侧再合并（合壳会同时拿到两侧）。

    再补一条：**横跨中线**的件两侧都合法。反例 `body_01`（胸口一片，x −0.142…+0.047）——
    每个顶点的主导骨都是 `breast.R`，于是并集只有右侧，它自己左半边那 1480 个顶点的
    `breast.L` 权重就全被算成「越区」。胸口本来就有左右两块胸骨，这不是越界是常态。
    """
    wl = set()
    for v in obj.data.vertices:
        gs = [(obj.vertex_groups[g.group].name, g.weight) for v in [v] for g in v.groups]
        s = zone_bones(obj.name, bone_names, dominant(gs))
        if s is None:
            return set()
        wl |= s
    # 只有「本来就是左右对称躯干件」才补两侧。脚/腿/手这种单侧件即便几何上压到中线
    # （脚掌内缘越过 x=0）也不能拿对侧的骨，否则抬左脚把右脚拽变形（实测 2.7×）
    midline_cls = ("body", "cloth_top", "cloth_long", "hip", "coat")
    mw = obj.matrix_world
    xs = [(mw @ v.co).x for v in obj.data.vertices]
    if obj.name.startswith(midline_cls) and xs and min(xs) < 0 < max(xs):
        for side in ("L", "R"):
            extra = zone_bones(obj.name, bone_names, "DEF-probe.%s" % side)
            if extra:
                wl |= extra
    return wl


def nearest_bone(p, bones, allowed=None):
    """离点最近的骨名；`bones` = [(名字, head, tail)]，`allowed` 非空时只在白名单里挑。

    为什么要有（2026-12-07）：按件 heat 在碎壳/自交的长发上会**整件失败**——
    权重全 0、且 `ARMATURE_AUTO` 不抛异常，只有回滚，于是这件就成了「不动」的假绿。
    校服 v4 实测：00_src 整模 heat 0 权重（25,748/25,748），reheat 后仍 95.3% 权重和<0.9，
    长发那件 13,599 顶点全 0。`tripo_stageb` 的「零权重最近骨吸附」是同一条兜底，
    这里补进主链，否则每个新件都要人肉看一眼。
    """
    cand = [b for b in bones if allowed is None or b[0] in allowed]
    if not cand:
        cand = list(bones)
    return min(((nm, seg_dist(p, h, t)) for nm, h, t in cand), key=lambda x: x[1])[0]


def snap_zero_weights(obj, arm, bone_names, min_sum=0.1):
    """把权重和 < `min_sum` 的顶点吸附到最近骨（白名单内），权重 1.0。返回吸附点数。"""
    bones = []
    mw = arm.matrix_world
    inv = obj.matrix_world.inverted()
    for b in arm.data.bones:
        if not b.use_deform:
            continue
        bones.append((b.name, mw @ b.head_local, mw @ b.tail_local))
    if not bones:
        return 0
    groups = {g.name: g for g in obj.vertex_groups}
    n = 0
    for v in obj.data.vertices:
        if sum(g.weight for g in v.groups) >= min_sum:
            continue
        p = inv @ (obj.matrix_world @ v.co)
        gs = [(obj.vertex_groups[g.group].name, g.weight) for g in v.groups]
        allowed = zone_bones(obj.name, bone_names, dominant(gs))
        name = nearest_bone(p, [(nm, h, t) for nm, h, t in bones], allowed)
        if name not in groups:
            groups[name] = obj.vertex_groups.new(name=name)
        groups[name].add([v.index], 1.0, "REPLACE")
        n += 1
    return n


def _snap_weights(obj) -> dict:
    """权重 + ARMATURE modifier 的快照（heat 失败回滚用；失败率低但代价是整件没权重）。"""
    gname = [vg.name for vg in obj.vertex_groups]
    groups = {}
    for v in obj.data.vertices:
        for g in v.groups:
            groups.setdefault(gname[g.group], []).append((v.index, g.weight))
    mods = [(m.name, m.object) for m in obj.modifiers if m.type == "ARMATURE"]
    return {"groups": groups, "mods": mods, "parent": obj.parent}


def _restore_weights(obj, snap) -> None:
    for m in list(obj.modifiers):
        if m.type == "ARMATURE":
            obj.modifiers.remove(m)
    for vg in list(obj.vertex_groups):
        obj.vertex_groups.remove(vg)
    for name, pairs in snap["groups"].items():
        vg = obj.vertex_groups.new(name=name)
        for vi, w in pairs:
            vg.add([vi], w, "REPLACE")
    for name, target in snap["mods"]:
        md = obj.modifiers.new(name, "ARMATURE")
        md.object = target
    obj.parent = snap["parent"]


def reheat(arm, meshes, out_path, normalize=True, keep_hair=False) -> dict:
    """按件重跑 bone heat：每件只带白名单骨进解算器，让 heat 自己给平滑过渡。

    与 `--fix`（剪枝已有权重）的区别：剪枝只是删掉越区权重、剩下的是原 heat 的硬阶梯；
    重跑会让边界重新按测地距离平滑，髋褶那条「pelvis 1.0 挨着 thigh 1.0」的二值缝才消得掉。
    代价：`torso["head_follow"]` 这类**骨架级**开关不受影响，但**手写权重**（长发 12% 根锚 +
    帐篷核）会被换掉，头发要看 §十 那套读数有没有退。
    """
    names = [b.name for b in arm.data.bones]
    stat = {"parts": 0, "skip": 0, "failed": 0, "kept": 0, "verts": 0}
    for obj in meshes:
        if keep_hair and obj.name.startswith("hair_long"):
            stat["kept"] += 1          # 手写帐篷核 + 根锚比 heat 更懂长发，别覆盖
            continue
        wl = whitelist_union(obj, names)
        if not wl:
            stat["skip"] += 1
            continue
        tmp = arm.copy()
        tmp.data = arm.data.copy()
        tmp.name = "TMP_" + obj.name
        bpy.context.scene.collection.objects.link(tmp)
        keep = set()
        for n in wl:
            b = tmp.data.bones.get(n)
            while b:
                keep.add(b.name)
                b = b.parent
        bpy.context.view_layer.objects.active = tmp
        bpy.ops.object.mode_set(mode="EDIT")
        for eb in list(tmp.data.edit_bones):
            if eb.name not in keep:
                tmp.data.edit_bones.remove(eb)
        bpy.ops.object.mode_set(mode="OBJECT")
        snap = _snap_weights(obj)
        for m in list(obj.modifiers):
            if m.type == "ARMATURE":
                obj.modifiers.remove(m)
        for vg in list(obj.vertex_groups):
            obj.vertex_groups.remove(vg)
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        tmp.select_set(True)
        bpy.context.view_layer.objects.active = tmp
        try:
            bpy.ops.object.parent_set(type="ARMATURE_AUTO")
        except Exception:                     # heat 拒绝（零面积面/非流形）→ 原样回滚，别留白模
            _restore_weights(obj, snap)
            stat["failed"] += 1
            bpy.data.objects.remove(tmp, do_unlink=True)
            continue
        got = {}
        for v in obj.data.vertices:
            for g in v.groups:
                got.setdefault(obj.vertex_groups[g.group].name, {})[v.index] = g.weight
        for vg in list(obj.vertex_groups):
            obj.vertex_groups.remove(vg)
        for nm, d in got.items():
            vg = obj.vertex_groups.new(name=nm)
            for vi, w in d.items():
                vg.add([vi], w, "REPLACE")
        if normalize:                          # heat 出来的权重和 <1（实测 0.902–1.000）
            for v in obj.data.vertices:
                s = sum(g.weight for g in v.groups)
                if s > 1e-6 and abs(s - 1) > 1e-4:
                    for g in v.groups:
                        g.weight = g.weight / s
        for m in list(obj.modifiers):
            if m.type == "ARMATURE":
                obj.modifiers.remove(m)
        md = obj.modifiers.new("Armature", "ARMATURE")
        md.object = arm
        obj.parent = arm
        bpy.data.objects.remove(tmp, do_unlink=True)
        stat["parts"] += 1
        stat["verts"] += len(obj.data.vertices)
    # 兜底必须放在**逐件结束之后**：白名单认不出的件（`other_*`）走 `skip`、
    # 手写权重的长发走 `kept`，两条路都不会被上面的 heat 修好，权重还是 0。
    for obj in meshes:
        nz = snap_zero_weights(obj, arm, names)
        if nz:
            stat["snap"] = stat.get("snap", 0) + nz
            print("SNAP  %-16s %5d 顶点权重为 0 → 吸附最近骨" % (obj.name, nz))
    _stamp_source(arm, "heat")
    bpy.ops.wm.save_as_mainfile(filepath=out_path)
    print(f"按件重跑 heat {stat}")
    print(f"→ {out_path}")
    return stat

def envelope(arm, meshes, out_path, smooth_iters=8, max_inf=4) -> dict:
    """公共候选后端：壳分类包络权重（多壳/多层服装无法 heat 时的兜底）。

    只生成确定性权重并写回场景；不替代绑定/动态验收，也不改变默认距离后端。
    """
    from weight.weight_shell_envelope import apply_shell_envelope, envelope_frame, SHELL_ENVELOPE_SOURCE
    meshes = [m for m in meshes if len(m.data.vertices)]
    frame = envelope_frame([(m.matrix_world @ v.co)[:] for m in meshes for v in m.data.vertices]) if meshes else None
    stats = {}
    for m in meshes:
        stats[m.name] = apply_shell_envelope(arm, m, smooth_iters=smooth_iters,
                                             max_inf=max_inf, frame=frame)
    _stamp_source(arm, SHELL_ENVELOPE_SOURCE)
    bpy.ops.wm.save_as_mainfile(filepath=str(out_path))
    print(f"壳分类包络权重 {stats.get(meshes[0].name, {}).get('envelope', {}) if meshes else {}}")
    print(f"→ {out_path}")
    return stats


def main(argv=None) -> int:
    o = parse_kv_argv(argv) if argv is not None else parse_kv_argv()
    arm = _pick_arm()
    if arm is None:
        print("NO_ARMATURE")
        return 2
    meshes = _meshes()
    if not meshes and any(o.get(key) for key in ("rebuild", "reheat", "keep", "fix", "envelope")):
        print("NO_SKIN_MESH：场景有骨架，但无带 Armature 修改器的网格；先关联网格，再计算权重。", file=sys.stderr)
        return 2
    if o.get("semantic-rig"):
        mismatched = [m.name for m in meshes
                      if [mod.object for mod in m.modifiers if mod.type == "ARMATURE"] != [arm]]
        if mismatched:
            print(f"AMBIGUOUS_SKIN_RIG：下列网格并非只连选定骨架：{mismatched[:8]}", file=sys.stderr)
            return 2
    if o.get("report") or not any(o.get(key) for key in ("fix", "audit-contract", "envelope")):
        report(arm, meshes, o.get("json"))
    if o.get("reheat"):
        out = o.get("out")
        if not out:
            print("--reheat 需要 --out", file=sys.stderr)
            return 2
        reheat(arm, meshes, out, keep_hair=bool(o.get("keep-hair")))
    if o.get("envelope"):
        out = o.get("out")
        if not out:
            print("--envelope 需要 --out", file=sys.stderr)
            return 2
        st = envelope(arm, meshes, out, smooth_iters=int(o.get("smooth", 8) or 8),
                      max_inf=int(o.get("k", 4) or 4))
        if o.get("json"):
            write_json(o["json"], st)
        return 0
    if o.get("audit-contract"):
        from weight.weight_bind_contract import audit, mesh_plan
        deform = {b.name for b in arm.data.bones if b.use_deform}
        write_json(o["audit-contract"], {"rev": 1, "parts": {
            mesh.name: {"vertices": len(mesh.data.vertices)} | audit(mesh_plan(mesh), deform)
            for mesh in meshes}})
        return 0
    if o.get("probe"):
        deform = {b.name for b in arm.data.bones if b.use_deform}
        tot = cov = 0
        armg = set()
        for m in meshes:
            names = [g.name for g in m.vertex_groups]
            for n in names:
                ln = n.lower()
                if any(k in ln for k in ("upper_arm", "forearm", "hand", "shoulder")):
                    armg.add(n)
            for v in m.data.vertices:
                tot += 1
                s = sum(gr.weight for gr in v.groups
                        if names[gr.group] in deform and gr.weight > 0)
                if s > 1e-4:
                    cov += 1
        print("PROBE cov=%.4f verts=%d arm_groups=%d deform=%d"
              % (cov / max(1, tot), tot, len(armg), len(deform)))
        return 0
    if o.get("keep"):
        out = o.get("out")
        if not out:
            print("--keep 需要 --out", file=sys.stderr)
            return 2
        st = keep_weights(arm, meshes, out)
        if o.get("json"):
            import json as _json
            from pathlib import Path as _P
            _P(o["json"]).parent.mkdir(parents=True, exist_ok=True)
            _P(o["json"]).write_text(_json.dumps(st, ensure_ascii=False, indent=2),
                                     encoding="utf-8")
    if o.get("rebuild"):
        out = o.get("out")
        if not out:
            print("--rebuild 需要 --out", file=sys.stderr)
            return 2
        if o.get("semantic-rig") and (not o.get("roles") or o.get("manifest")):
            print("--semantic-rig 需要 --roles，且不能与旧宽窄清单混用", file=sys.stderr)
            return 2
        st = rebuild(arm, meshes, out, k=int(o.get("k", 4)),
                     power=float(o.get("power", REBUILD_POWER)),
                     cutoff=float(o.get("cutoff", REBUILD_CUTOFF) or 0.0),
                     side_gate=not o.get("no-side-gate"),
                     stitch=bool(o.get("stitch")),
                     roles=bool(o.get("roles")),
                     autobreadth=bool(o.get("autobreadth")),
                     smooth=int(o.get("smooth", 0) or 0),
                     manifest=str(o.get("manifest") or "") or None,
                     fold_bbones=str(o.get("fold-bbones") or ""),
                     trace_path=o.get("trace"), semantic=bool(o.get("semantic-rig")))
        if o.get("json"):
            import json as _json
            from pathlib import Path as _P
            _P(o["json"]).parent.mkdir(parents=True, exist_ok=True)
            _P(o["json"]).write_text(_json.dumps(st, ensure_ascii=False, indent=2),
                                     encoding="utf-8")
    if o.get("fix"):
        out = o.get("out")
        if not out:
            print("--fix 需要 --out", file=sys.stderr)
            return 2
        fix(arm, meshes, out, smooth=int(o.get("smooth", 6)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
