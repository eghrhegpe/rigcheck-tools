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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bone_census import CORE_DEF, audit, semantic

SNAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".work",
                    "tripo_image_mode_2026-12-09", "rig_bone_census.json")


def main():
    # 1) 合成用例：只给 21 根核 → L-min，且不谎报手指
    a = audit(list(CORE_DEF))
    assert a["level"] == "L-min" and a["n_hand"] == 0 and not a["core_missing"], a

    # 2) 加手指 → L-hand
    a = audit(list(CORE_DEF) + ["DEF-f_index.01.L", "DEF-thumb.03.R", "DEF-palm.02.L"])
    assert a["level"] == "L-hand" and a["n_hand"] == 3, a

    # 3) 加面部 → L-face；附加链单独登记，不算进任何档
    a = audit(list(CORE_DEF) + ["DEF-f_index.01.L", "DEF-lid.T.L", "DEF-tongue",
                                "DEF-hair_long_L_01_01", "DEF-skirt"])
    assert a["level"] == "L-face" and a["n_face"] == 2, a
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
    assert not [r for r in rows if r["core_missing"]], "有件缺核心 DEF"
    lmin = sorted(os.path.basename(r["file"]) for r in rows if r["level"] == "L-min")
    assert all("koharu" in f for f in lmin), lmin
    face = sorted(os.path.basename(r["file"]) for r in rows if r["level"] == "L-face")
    assert all(f.startswith("matsuri") for f in face), face

    # 7) 附加链命名混用两种风格，现状锁住（不让它悄悄变成"标准"）
    attached = [n for r in rows for n in r["attached"]]
    assert any(n.startswith("DEF-hair_long_") for n in attached), attached
    assert any("shell" in n for n in attached) and any("skirt" in n for n in attached), attached
    print("test_bone_census: 7/7 通过（26 件：L-hand 16 / L-face 5 / L-min 5）")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as e:
        print("FAIL:", e)
        raise SystemExit(1)
    raise SystemExit(0)
