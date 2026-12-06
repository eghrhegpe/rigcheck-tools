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


def test_rev_pinned():
    assert p.PART_SPLIT_REV == 1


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
