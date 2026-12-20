# -*- coding: utf-8 -*-
"""rig_profile.py — 绑定链路全部参数的唯一出处（docs/1003 §十三）

为什么有：同一根线曾在三个文件里各写一遍——
  - 长壳 45% / 35% / 85% / 3% 写死在 `part_split.zone_of`，`bind_audit.audit_classify`
    又手抄了一遍用来算 margin，改一处另一处就悄悄漂；
  - 边长 1.5× 在 `bind_audit` 里既当计数线又当文档验收线；
  - 出图分辨率 `pose_shot` 默认 560×820、`bind_audit --shots` 内部写 520×760。
这里只放**数值与归属**，不放逻辑：工具 import 常量，测试钉住默认值，`python rig_profile.py`
一张表看完「有多少个把、谁在用」。

分层（改之前先想清楚自己在改哪一层）：
  - GEOM_*   几何判据：决定「这壳是头发还是裙子」。改它等于改拆件结果，必须重跑拆件 + 24 项判据。
  - HAIR_*   长发链：根锚比例与段数，改它要重看摆动分带 / 发根滑移。
  - WEIGHT_* 权重加工：平滑轮数、每点最多几根骨、丢弃权重下限。
  - ACCEPT_* 验收线：判词用。改它不改资产，只改「什么算通过」。
  - SHOT_* / TEX_* 出图与贴图：纯口径。
"""
import sys
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

RIG_PROFILE_REV = 1

# ── 几何判据（part_split.zone_of / head_gap_of）────────────────────────────
GEOM_SPAN_LONG = 0.45      # 跨度超过身高 45% → 长壳（头发/长裙）
GEOM_SPAN_SECOND = 0.35    # 腿/髋/躯干/上衣跨过 35% → 按长裙处理
GEOM_TOP_HIGH = 0.85       # 长壳顶边高于 85% 身高 → 头发
GEOM_HEAD_GAP = 0.03       # 长壳顶边离头壳 < 3% 身高 → 头发（芦花那条）
GEOM_HEAD_GAP_BAND = 0.03  # 量 head_gap 时取顶边多厚（占壳自身高度）

# ── 长发链（part_split --hair-chain）──────────────────────────────────────
HAIR_ROOT_ANCHOR = 0.12    # 发根留给挂点骨的比例
HAIR_SEGMENTS = 2          # 默认段数

# ── 权重加工（weight_rebind）──────────────────────────────────────────────
WEIGHT_SMOOTH_ITERS = 6    # --fix 的 Laplacian 轮数
WEIGHT_MAX_INFLUENCES = 4  # 每顶点最多保留几根骨
WEIGHT_CUTOFF = 0.01       # 平滑后低于此值丢权重
WEIGHT_OFFZONE_LIFT = 0.10 # 单件越区权重占比超过 10% 才进报告「最脏件」

# ── 验收线（bind_audit 判词）──────────────────────────────────────────────
ACCEPT_XTALK_MM = 5.0        # 单骨测试里「不许动的件」允许的最大位移
ACCEPT_STRETCH_SKIN = 2.0    # 皮肤件最坏边长比
ACCEPT_STRETCH_CLOTH = 3.0   # 布料件最坏边长比
ACCEPT_STRETCH_HAIR = 3.0    # 头发件最坏边长比（手写链权重实测 1.00×，reheat 会飙到 3.6×）
ACCEPT_EDGE_COUNT = 1.5      # 统计「几条边超线」用的单边线
ACCEPT_SUM_UNDER = 1.0       # 权重和 <0.9 的顶点占比上限（%）
ACCEPT_SLIP_MM = 20.0        # 发根滑移上限
ACCEPT_NEAR_MARGIN = 0.01    # 归类余量小于 1 个百分点 → 提醒（不是失败）

# ── 出图 / 贴图口径 ───────────────────────────────────────────────────────
SHOT_RES = "560x820"        # pose_shot 默认
SHOT_GATE_RES = "520x760"   # bind_audit --shots 出图
SHOT_ORTHO_MARGIN = 1.06    # 正交取景留白
TEX_MAX = 2048              # run.py texture / 交付默认（4K/8K 只走特写与迁移）

# 名称 → (默认值, 归属层, 谁在用, 改动代价)
PARAMS = [
    ("GEOM_SPAN_LONG", GEOM_SPAN_LONG, "几何", "part_split.zone_of / test_part_split(24)", "重跑拆件，件数会变"),
    ("GEOM_SPAN_SECOND", GEOM_SPAN_SECOND, "几何", "part_split.zone_of", "重跑拆件"),
    ("GEOM_TOP_HIGH", GEOM_TOP_HIGH, "几何", "part_split.zone_of", "重跑拆件"),
    ("GEOM_HEAD_GAP", GEOM_HEAD_GAP, "几何", "part_split.zone_of / bind_audit", "重跑拆件"),
    ("GEOM_HEAD_GAP_BAND", GEOM_HEAD_GAP_BAND, "几何", "part_split.head_gap_of", "只影响 gap 读数"),
    ("HAIR_ROOT_ANCHOR", HAIR_ROOT_ANCHOR, "长发链", "part_split.hair_chain_weights", "重看发根滑移"),
    ("HAIR_SEGMENTS", HAIR_SEGMENTS, "长发链", "part_split --hair-chain", "重看摆动分带"),
    ("WEIGHT_SMOOTH_ITERS", WEIGHT_SMOOTH_ITERS, "权重", "weight_rebind --fix", "重跑 --fix"),
    ("WEIGHT_MAX_INFLUENCES", WEIGHT_MAX_INFLUENCES, "权重", "weight_rebind --fix", "重跑 --fix"),
    ("WEIGHT_CUTOFF", WEIGHT_CUTOFF, "权重", "weight_rebind._smooth_all", "重跑 --fix"),
    ("WEIGHT_OFFZONE_LIFT", WEIGHT_OFFZONE_LIFT, "权重", "weight_rebind.report", "只影响报告"),
    ("ACCEPT_XTALK_MM", ACCEPT_XTALK_MM, "验收", "bind_audit / pose_shot --heat-thresh", "判词变"),
    ("ACCEPT_STRETCH_SKIN", ACCEPT_STRETCH_SKIN, "验收", "bind_audit", "判词变"),
    ("ACCEPT_STRETCH_CLOTH", ACCEPT_STRETCH_CLOTH, "验收", "bind_audit", "判词变"),
    ("ACCEPT_STRETCH_HAIR", ACCEPT_STRETCH_HAIR, "验收", "bind_audit", "判词变"),
    ("ACCEPT_EDGE_COUNT", ACCEPT_EDGE_COUNT, "验收", "bind_audit 计数", "只影响计数"),
    ("ACCEPT_SUM_UNDER", ACCEPT_SUM_UNDER, "验收", "bind_audit", "判词变"),
    ("ACCEPT_SLIP_MM", ACCEPT_SLIP_MM, "验收", "bind_audit", "判词变"),
    ("ACCEPT_NEAR_MARGIN", ACCEPT_NEAR_MARGIN, "验收", "bind_audit", "只影响提醒"),
    ("SHOT_RES", SHOT_RES, "出图", "pose_shot", "无风险"),
    ("SHOT_GATE_RES", SHOT_GATE_RES, "出图", "bind_audit --shots", "无风险"),
    ("SHOT_ORTHO_MARGIN", SHOT_ORTHO_MARGIN, "出图", "pose_shot", "无风险"),
    ("TEX_MAX", TEX_MAX, "贴图", "run.py texture", "交付口径变"),
]


def table() -> str:
    head = f"{'参数':24s}{'默认':>9s}  {'层':6s}{'谁在用':46s}改动代价"
    lines = [head, "-" * len(head)]
    for name, val, layer, users, cost in PARAMS:
        lines.append(f"{name:24s}{str(val):>9s}  {layer:6s}{users:46s}{cost}")
    return "\n".join(lines)


def main() -> int:
    print(f"rig_profile rev{RIG_PROFILE_REV}  共 {len(PARAMS)} 个参数")
    print(table())
    return 0


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    raise SystemExit(emit_rc(main()))
