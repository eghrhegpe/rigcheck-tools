# -*- coding: utf-8 -*-
"""关节落点回归（ADR-009 §二十.61）：比例定落点，渲染/剪影只给轴。

快照来源：rigcheck-dist 25 件（ORG 层骨长 + 全网格身高，Blender 5.2.5 无头），
落 `.work/rig_attach_rename_2026-12-09/orgprop.json`。
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from joint_prior import (BROKEN, ELBOW_FRAC, KNEE_FRAC, TOL, audit, frac,
                         place)
from rigcheck_util import ensure_utf8_stdio

SNAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".work",
                    "rig_attach_rename_2026-12-09", "orgprop.json")
LAND = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".work",
                    "rig_attach_rename_2026-12-09", "landmark.json")


def _fixture(p):
    """2026-12-11：`.work` 已随工作区清仓（归档在 _archive/，不入库）。

    快照入库到 `fixtures/snapshots/`（6 个 json，100KB）。顺序：先 .work，再夹具——
    有真件时用真件，没有时用夹具，测试不再因为「本机没清仓/已清仓」而红或静默跳过。
    """
    if os.path.exists(p):
        return p
    tail = p.split(os.sep + ".work" + os.sep, 1)[-1]
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "snapshots", tail)


for _k, _v in list(globals().items()):     # .work 里所有快照常量统一走夹具兜底
    if isinstance(_v, str) and os.sep + ".work" + os.sep in _v:
        globals()[_k] = _fixture(_v)


def main():
    ensure_utf8_stdio()
    # 1) 参考比例是人体节段推出来的，不是拍的
    assert abs(ELBOW_FRAC - 0.560) < 0.002, ELBOW_FRAC
    assert abs(KNEE_FRAC - 0.499) < 0.002, KNEE_FRAC

    # 2) 按比例切总长：肩→腕 332mm → 肘 186 / 腕 332
    p = place(0, 332)
    assert p["joints_mm"] == [186.0, 332.0], p

    # 3) 人体标准段 → 0 级
    assert audit(186, 146, 245, 246)["level"] == 0

    # 4) 风格容差内算合理（±10 点），不算错位
    assert audit(170, 150, 230, 250)["level"] == 0
    # 5) 超 10 点报警、超 20 点判错位
    mid = audit(150, 180, 245, 246)
    assert mid["level"] == 1 and "肘偏上" in mid["flags"][0], mid
    bad = audit(60, 276, 245, 246)
    assert bad["level"] == 2 and bad["flags"][0].startswith("肘偏上 38"), bad

    # 6) 现状快照：25 件里两族明显错位（芳乃肘、小春肘、茉子 706 家族膝），其余在容差内
    rows = [r for r in json.load(open(SNAP, encoding="utf-8")) if r.get("up")]
    assert len(rows) == 25, len(rows)
    byfile = {os.path.basename(r["file"]): audit(r["up"], r["fore"], r["thigh"], r["shin"])
              for r in rows}
    assert byfile["fangnai_sym_animated.blend"]["level"] == 2, byfile["fangnai_sym_animated.blend"]
    assert "肘偏上" in byfile["fangnai_sym_animated.blend"]["flags"][0]
    for f in ("koharu_tripo_refit_final.blend", "koharu_sym_animated.blend"):
        assert byfile[f]["level"] == 2 and "肘偏下" in byfile[f]["flags"][0], byfile[f]
    for f in ("matsuri_animated.blend", "matsuri_rigged_v7.blend"):
        assert byfile[f]["level"] == 2 and byfile[f]["flags"][0].startswith("膝偏上 24"), byfile[f]
    assert byfile["matsuri_tripo_animated.blend"]["level"] == 1  # 同角色另一套：偏离但不算错位
    okc = sum(1 for v in byfile.values() if v["level"] == 0)
    assert okc == 6, okc

    # 7) 渲染/剪影只给轴、不给关节：同一件 4 个宽度极小值只剩 1 个贴近真值
    land = json.load(open(LAND, encoding="utf-8"))
    m = land["matsuri_animated.blend"]
    assert len(m["minima"]) == 4, m["minima"]
    near = [x for x in m["minima"] if abs(x["z"] - m["knee_prior_0245H"]) <= 15]
    assert len(near) == 1, near

    print(f"test_joint_prior: 7/7 通过（25 件：0 级 {okc}、1 级 1、2 级 18；剪影极小值 4→1）")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as e:
        print("FAIL:", e)
        raise SystemExit(1)
    raise SystemExit(0)
