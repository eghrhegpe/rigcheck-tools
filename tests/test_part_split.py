# -*- coding: utf-8 -*-
"""test_part_split.py — part_split 的归类判据钉住（docs/1003 §一）

纯函数测试：不启 Blender、不读资产。回答的只有一件事：
**同一个壳，什么时候该叫长发、什么时候只是腿**——2026-12-06 首版把丛雨两块长发
（2,262 / 1,872 顶点，z 跨 0.30–0.98）判成了 `leg_L/leg_R`，因为 heat 给它们的主导骨
是 `DEF-thigh`。所以「高度跨度优先于骨名」必须钉住，否则拆完等于没拆。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.part import part_split as p    # noqa: E402

H = 1.0  # 归一化身高，判据都按比例写


def test_hair_long_beats_bone_name():
    """跨 55% 身高 + 顶到 85% 以上 ⇒ 长发，哪怕主导骨是 thigh。"""
    assert p.zone_of("DEF-thigh.L", 0.30, 0.98, H) == "hair_long"


def test_cloth_long_when_not_reaching_head():
    """同样跨半身但不顶到头 ⇒ 长摆/长裙，不冒充头发。"""
    assert p.zone_of("DEF-pelvis.L", 0.03, 0.62, H) == "cloth_long"
    assert p.zone_of("DEF-thigh.L", 0.30, 0.60, H) != "hair_long"


def test_short_thigh_stays_leg():
    """正常的腿（跨度小）不许被改成头发。"""
    assert p.zone_of("DEF-thigh.L", 0.30, 0.52, H) == "leg"
    assert p.zone_of("DEF-shin.R", 0.05, 0.30, H) == "leg"


def test_rigify_head_bones():
    """spine.005/.006 是颈/头，别并进 body（首版把整个头判成 body）。"""
    assert p.zone_of("DEF-spine.006", 0.74, 0.97, H) == "head"
    assert p.zone_of("DEF-spine.005", 0.70, 0.74, H) == "head"
    assert p.zone_of("DEF-spine.002", 0.60, 0.70, H) == "body"


def test_head_piece_split():
    """头主导的壳一律 head：Tripo 线上头发与脸常同一壳，靠壳分不出「发卡」，不猜。"""
    assert p.zone_of("DEF-spine.006", 0.74, 0.97, H) == "head"
    assert p.zone_of("DEF-spine.006", 0.90, 0.94, H) == "head"


def test_side_prefers_bone_tail():
    """左右先认骨名尾，没有尾巴才用重心 x（丛雨 .L 落在解剖右手侧，x 会反）。"""
    assert p.side_of("DEF-thigh.R", -0.10) == "R"     # x 说左，骨名说右 → 以骨名为准
    assert p.side_of("DEF-thigh.L", 0.10) == "L"
    assert p.side_of("DEF-spine", -0.02) == "L"
    assert p.side_of("DEF-spine", 0.02) == "R"


def test_never_empty_zone():
    """认不出的骨必须落到 other，不能空串（空串会和命名拼出 `_01` 这种坏名）。"""
    for bone in ("", "DEF-unknown_thing", "WGT-foo"):
        z = p.zone_of(bone, 0.4, 0.5, H)
        assert z and z.isascii(), (bone, z)


def test_chain_weights_conserve():
    """链骨权重：任意 u 三项和为 1，且没有负数（NaN 会静默丢权重）。"""
    for i in range(101):
        w = p.hair_chain_weights(i / 100.0)
        assert len(w) == 3, w
        assert abs(sum(w) - 1.0) < 1e-9, (i, w)
        assert min(w) >= -1e-12, (i, w)


def test_chain_weights_ends():
    """发根 100% 挂头骨（否则转头撕缝），发梢 100% 在末段骨。"""
    assert p.hair_chain_weights(0.0)[0] == 1.0
    assert p.hair_chain_weights(1.0) == (0.0, 0.0, 1.0)


def test_chain_weights_monotone():
    """往下走只能一层层交权：根骨不增、末段骨不减，不许回摆。"""
    prev = p.hair_chain_weights(0.0)
    for i in range(1, 101):
        w = p.hair_chain_weights(i / 100.0)
        assert w[0] <= prev[0] + 1e-12, (i, w, prev)
        assert w[2] >= prev[2] - 1e-12, (i, w, prev)
        prev = w


def test_chain_weights_blend_zone():
    """分界处必须是混合，不是阶跃：0.45 上下两段骨都得有份。

    分界在 u = root_end + (1-root_end)/segments = 0.56（发根留 12% 给头骨，其余两等分）。
    """
    w = p.hair_chain_weights(0.56)
    assert w[1] > 0.05 and w[2] > 0.05, w


def test_hair_by_head_adjacency():
    """芦花实测：4,625 v 壳 z 0.299–0.808（跨度 50.8%、顶到 81%），两条阈值全差一点点；
    但它顶部离头壳 1mm —— 贴着头就是头发，不许判成衣服。"""
    assert p.zone_of("DEF-shoulder.R", 0.299, 0.808, H, head_gap=0.001) == "hair_long"
    assert p.zone_of("DEF-shoulder.R", 0.299, 0.808, H) == "cloth_long"   # 没有贴头事实就只能是衣服


def test_long_drape_far_from_head_stays_cloth():
    """长摆离头 0.199m（芦花 1,900 v：z 0.159–0.551）——跨度够长也不许冒充头发。"""
    assert p.zone_of("DEF-shin.L", 0.159, 0.551, H, head_gap=0.199) == "cloth_long"


def test_feet_never_hair():
    """脚：跨度 14%，哪怕 gap 数值再小也不是头发（跨度门槛先挡）。"""
    assert p.zone_of("DEF-toe.R", 0.0, 0.137, H, head_gap=0.60) == "foot"


def test_head_gap_of():
    """顶 3% 高度那一圈到最近头壳点的距离；没有头壳时返回 inf（=不许因此判头发）。"""
    import numpy as np
    a = np.array([[0.0, 0.0, 1.0], [0.0, 0.0, 0.0], [0.5, 0.5, 0.2]])
    head = np.array([[0.03, 0.0, 1.0]])
    # 顶 3% 只圈住 (0,0,1)；(0.03,0,1) 到它 0.03 m；(0.5,0.5,0.2) 在下面不参与
    assert abs(p.head_gap_of(a, head) - 0.03) < 1e-6
    assert p.head_gap_of(a, None) == float("inf")


def test_rev_pinned():
    assert p.PART_SPLIT_REV == 2



# ── 易混淆样本矩阵（2026-12-06 扩搜）：每条都贴着一条阈值，改动阈值必须让它变红 ──

def test_span_threshold_edges():
    """45% 跨度是「长壳」的分界，卡在边界两侧的必须分得开。"""
    # 45% 之外还有 35% 那道坎，所以腿在 0.30–0.66（跨度 0.36）就已经是 cloth_long；
    # 干净的边界要在「臂」这类不在 35% 名单里的骨上看。
    assert p.zone_of("DEF-upper_arm.L", 0.30, 0.749, H) == "arm"        # 0.449，差 0.001
    assert p.zone_of("DEF-upper_arm.L", 0.30, 0.752, H) == "cloth_long"  # 0.452，过线


def test_long_shell_needs_top_or_head_gap():
    """长壳要「顶到 85% 以上」或「贴着脑袋」才是头发；两条都不满足 = 衣服。"""
    assert p.zone_of("DEF-pelvis.L", 0.20, 0.849, H, head_gap=0.031) == "cloth_long"
    assert p.zone_of("DEF-pelvis.L", 0.20, 0.852, H) == "hair_long"     # 过 85%
    assert p.zone_of("DEF-pelvis.L", 0.20, 0.700, H, head_gap=0.029) == "hair_long"  # 贴头


def test_long_sleeve_near_head_is_known_false_positive():
    """⚠ 已知误判：长袖顶到脑袋附近（芦花 arm_L_01 gap 5.6 mm、跨度 0.47）会被判 hair_long。
    留着不修是因为改它要人判；这条测试的作用是**锁住现状**，谁改阈值谁看见。"""
    assert p.zone_of("DEF-upper_arm.L", 0.40, 0.87, H, head_gap=0.006) == "hair_long"


def test_skirt_reaching_shoulder_is_cloth_not_hair():
    """长裙顶到肩（80%）但离头远、跨度大：不许冒充头发，否则会被挂上头发链骨。"""
    assert p.zone_of("DEF-pelvis.L", 0.05, 0.80, H, head_gap=0.20) == "cloth_long"


def test_leg_spanning_35pct_flips_to_cloth():
    """35% 的第二道坎：正常大腿（0.36 跨度）会被叫 cloth_long —— 这是**已知口径**，
    因为同一条判据要挡住「裙摆摊到腿上」。腿件白名单不看名字，看主导骨，所以这里不算事故。"""
    assert p.zone_of("DEF-thigh.L", 0.30, 0.66, H) == "cloth_long"


def test_hair_hanging_to_knee_beats_thigh_bone():
    """丛雨原始事故的最近邻变体：头发垂到膝、主导骨还是 thigh，必须仍是头发。"""
    assert p.zone_of("DEF-thigh.L", 0.25, 0.93, H) == "hair_long"
    assert p.zone_of("DEF-shin.R", 0.10, 0.75, H, head_gap=0.02) == "hair_long"


def test_head_bones_win_over_span():
    """头骨（spine.005/.006）哪怕跨度小，也不许落到 body。"""
    assert p.zone_of("DEF-spine.006", 0.70, 0.95, H) == "head"
    assert p.zone_of("DEF-spine.005", 0.68, 0.80, H) == "head"


def test_prefix_variants_same_verdict():
    """三种前缀（DEF-/ORG-/MCH-）与无前缀，判词必须一致——Rigify 三套命名会混进来。"""
    for b in ("DEF-thigh.L", "ORG-thigh.L", "MCH-thigh.L", "thigh.L"):
        assert p.zone_of(b, 0.30, 0.50, H) == "leg"




def test_midline_crossing_shell_is_not_hand():
    """A-pose 手贴髋：腰饰被判给拇指、且横跨中线 → 不许当手（芦花 hand_L_02 86 顶点那条）。"""
    import numpy as np

    co = np.array([[0.06, 0.0, 0.50], [-0.06, 0.0, 0.52], [0.0, 0.02, 0.51]])
    assert p.crosses_midline(co, 1.0) is True
    one_side = np.array([[0.09, 0.0, 0.50], [0.13, 0.0, 0.52]])
    assert p.crosses_midline(one_side, 1.0) is False


def test_midline_epsilon_scales_with_height():
    """±1 cm 的半壳在 1 m 角色上算「跨线」，在 0.5 m 角色上也会（eps = 1% 身高）。"""
    import numpy as np

    tiny = np.array([[-0.004, 0, 0.5], [0.004, 0, 0.5]])   # 只跨 ±4 mm
    assert p.crosses_midline(tiny, 1.0) is False            # 1 m 角色 eps=10 mm → 属噪声
    assert p.crosses_midline(tiny, 0.05) is True            # 5 cm 角色 eps=0.5 mm → 真跨线
from infrastructure.ci import testkit  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


def main():
    return testkit.sweep_or_raise(globals(), "part_split")
if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
