# -*- coding: utf-8 -*-
"""test_part_split.py — part_split 的归类判据钉住（docs/1003 §一）

纯函数测试：不启 Blender、不读资产。回答的只有一件事：
**同一个壳，什么时候该叫长发、什么时候只是腿**——2026-12-06 首版把丛雨两块长发
（2,262 / 1,872 顶点，z 跨 0.30–0.98）判成了 `leg_L/leg_R`，因为 heat 给它们的主导骨
是 `DEF-thigh`。所以「高度跨度优先于骨名」必须钉住，否则拆完等于没拆。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import part_split as p  # noqa: E402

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


def main():
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn()
        print(f"ok  {fn.__name__}")
    print(f"\npart_split 判据 {len(fns)} 项全过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
