# -*- coding: utf-8 -*-
"""骨架层位普查回归（ADR-009 §二十.58）：现状快照 + 判据边界。

快照来源：rigcheck-dist 26 件交付 .blend（不含 .work），Blender 5.2.5 无头打开取骨名，
落 `.work/tripo_image_mode_2026-12-09/rig_bone_census.json`。
这里锁的是**现状**：谁把某件补成 L-hand 或加了面部骨，测试会红——那说明标准被改了，
应当同步改快照与 ADR，而不是让测试跟着漂。
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from rigcheck_util import fixture_snapshot, rebind_snapshots  # noqa: E402
from bone.bone_census import CORE_DEF, audit, attached_styles, parse_attached, semantic

SNAP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..", ".work",
                    "tripo_image_mode_2026-12-09", "rig_bone_census.json")
ATTACH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..", ".work",
                      "tripo_image_mode_2026-12-09", "attach_bones.json")


_fixture = fixture_snapshot     # 唯一实现在 rigcheck_util（批32）
rebind_snapshots(globals())


def main():
    # 1) 合成用例：只给 21 根核 → L-min，且不谎报手指
    a = audit(list(CORE_DEF))
    assert a["level"] == "L-min" and a["n_hand"] == 0 and not a["core_missing"], a

    # 2) 只加 3 根手指骨 → 不再判 L-hand（2026-12-19 修：凑齐 38 根才算）
    #    profile 仍记「检测到手指」供检索，但 level/qualified_level 是验收档位
    a = audit(list(CORE_DEF) + ["DEF-f_index.01.L", "DEF-thumb.03.R", "DEF-palm.02.L"])
    assert a["level"] == "L-min" and a["qualified_level"] == "L-min", a
    assert a["profile"] == "L-hand" and a["n_hand"] == 3 and not a["capabilities"]["hand"], a
    assert a["completeness"]["hand"] == round(3 / 38.0, 3), a

    # 2b) 反例：单根下颌骨不再判 L-face
    a = audit(list(CORE_DEF) + ["DEF-jaw"])
    assert a["level"] == "L-min" and a["profile"] == "L-face" and a["n_face"] == 1, a

    # 2c) 凑齐 38 手指 → L-hand；再凑齐 32 面部 → L-face；只有面部没手 → L-min
    hand38 = ["DEF-f_%s.01.L" % chr(ord("a") + i) for i in range(26)]
    hand38 += ["DEF-f_%s.01.L" % ("a" + chr(ord("a") + i)) for i in range(11)]
    hand38 += ["DEF-palm.01.L"]
    face32 = ["DEF-brow", "DEF-lid", "DEF-lip", "DEF-cheek", "DEF-chin", "DEF-ear",
              "DEF-forehead", "DEF-jaw", "DEF-nose", "DEF-temple", "DEF-tongue"]
    face32 += ["DEF-nose.%02d" % (i + 1) for i in range(21)]
    a = audit(list(CORE_DEF) + hand38)
    assert a["level"] == "L-hand" and a["n_hand"] == 38 and a["capabilities"]["hand"], a
    assert a["completeness"]["hand"] == 1.0, a
    a = audit(list(CORE_DEF) + hand38 + face32)
    assert a["level"] == "L-face" and a["n_face"] == 32, a
    assert a["level"] == "L-face" and a["completeness"]["face"] == 1.0, a
    a = audit(list(CORE_DEF) + hand38 + face32[:-1])
    assert a["level"] == "L-hand" and a["capabilities"]["face"] is False, a
    a = audit(list(CORE_DEF) + face32)
    assert a["level"] == "L-min" and a["profile"] == "L-face", a

    # 2d) 缺核心骨 → 不是任何合格档（L-none），哪怕手指/面部齐全
    a = audit(hand38 + face32)
    assert a["level"] == "L-none" and a["qualified_level"] == "L-none", a

    # 3) 加面部 → profile=L-face；附加链单独登记，不算进任何档
    a = audit(list(CORE_DEF) + ["DEF-f_index.01.L", "DEF-lid.T.L", "DEF-tongue",
                                "DEF-hair_long_L_01_01", "DEF-skirt"])
    assert a["profile"] == "L-face" and a["n_face"] == 2 and a["level"] == "L-min", a
    assert a["attached"] == ["DEF-hair_long_L_01_01", "DEF-skirt"], a["attached"]

    # 4) 段号剥离：DEF-spine.001 与 DEF-spine 同语义
    assert semantic("DEF-spine.006") == "DEF-spine"
    assert audit(list(CORE_DEF) + ["DEF-spine.001"])["n_def_semantic"] == len(CORE_DEF)

    # 5) 缺核要报出来，不当通过
    a = audit(["DEF-spine", "DEF-hand.L"])
    assert a["core_missing"] and "DEF-thigh.L" in a["core_missing"], a

    # 6) 现状快照：26 件、三档分布 5/16/5、核全在、无手指的 5 件全是小春旧绑定
    snap = json.load(open(SNAP, encoding="utf-8"))
    rows = snap["files"]
    assert len(rows) == 26, len(rows)
    from collections import Counter
    assert Counter(r["level"] for r in rows) == {"L-hand": 16, "L-face": 5, "L-min": 5}, \
        Counter(r["level"] for r in rows)
    # 26 件真资产的 level 全部满足新完整性口径（手≥38 / 面≥32 才算达标）
    for r in rows:
        if r["level"] == "L-min":
            assert r["n_hand"] == 0 and r["n_face"] == 0, r
        elif r["level"] == "L-hand":
            assert r["n_hand"] >= 38 and r["n_face"] == 0, r
        else:
            assert r["n_hand"] >= 38 and r["n_face"] >= 32, r
    assert not [r for r in rows if r["core_missing"]], "有件缺核心 DEF"
    lmin = sorted(os.path.basename(r["file"]) for r in rows if r["level"] == "L-min")
    assert all("koharu" in f for f in lmin), lmin
    face = sorted(os.path.basename(r["file"]) for r in rows if r["level"] == "L-face")
    assert all(f.startswith("matsuri") for f in face), face

    # 7) 附加链命名混用两种风格，现状锁住（不让它悄悄变成"标准"）
    attached = [n for r in rows for n in r["attached"]]
    assert any(n.startswith("DEF-hair_long_") for n in attached), attached
    assert any("shell" in n for n in attached) and any("skirt" in n for n in attached), attached
    # 8) 附加链命名：新写法 dotted 可解析出 链/段/侧，且侧在末尾
    a = parse_attached("DEF-hair_long_01.02.L")
    assert a == {"style": "dotted", "stem": "hair_long_01", "seg": "02", "chain": "01", "side": "L"}, a
    assert parse_attached("DEF-shell_01.01")["style"] == "dotted"
    assert parse_attached("DEF-skirt")["style"] == "plain"

    # 9) 旧写法仍能解析（用于统计存量），但被标 legacy，不当新标准
    assert parse_attached("DEF-hair_long_L_01_01")["style"] == "legacy"
    assert parse_attached("DEF-shell01_01")["style"] == "legacy"
    assert parse_attached("DEF-arm_left")["style"] == "unknown"

    # 10) 现状：3 件附加链全是 legacy/plain，0 件 dotted（这就是要推的部分）
    rows = json.load(open(ATTACH, encoding="utf-8"))["files"]
    assert len(rows) == 3, len(rows)
    assert all(r["styles"]["dotted"] == 0 for r in rows), [r["styles"] for r in rows]
    assert sum(r["styles"]["legacy"] for r in rows) == 8, [r["styles"] for r in rows]

    # 11) 权重证据：6/2/1 根附加骨都真的带权（改名不是空转，断权=实际掉顶点）
    w = {k: v for r in rows for k, v in r["weights"].items()}
    assert w["DEF-hair_long_L_01_01"] == 1400 and w["DEF-hair_long_R_01_01"] == 1652, w
    assert w["DEF-shell01_01"] == 2430 and w["DEF-skirt"] == 6310, w

    print("test_bone_census: 11/11 通过（26 件：L-hand 16 / L-face 5 / L-min 5；附加链 8 legacy + 1 plain）")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as e:
        print("FAIL:", e)
        raise SystemExit(1)
    raise SystemExit(0)
