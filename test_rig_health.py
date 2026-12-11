# -*- coding: utf-8 -*-
"""绑定体检回归（ADR-009 §二十.69）。

真件数字：matsuri_animated.blend（改前备份 / 改后真件），快照
`.work/tripo_image_mode_2026-12-09/knee_rebind/rig_health.json`。
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rig_health import (INF_MAX, VOL_DROP, classify_orphans, health_issues, is_fk_prop,
                        mask_diff, scan_all, silhouette_grid, spread_ratio, volume_ratio,
                        weights_stats)
from rigcheck_util import ensure_utf8_stdio

SNAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".work",
                    "tripo_image_mode_2026-12-09", "knee_rebind", "rig_health.json")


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

    # 1) 权重三数：干净
    ok = weights_stats([{"sum": 1.0, "n": 2}, {"sum": 0.9999, "n": 4}])
    assert ok["ok"] and ok["max_influences"] == 4

    # 2) 三数各自会点名：未加权 / 和不为 1 / 影响数超限
    bad = weights_stats([{"sum": 0, "n": 0}, {"sum": 0.9, "n": 2}, {"sum": 1.0, "n": 6}])
    assert bad["unweighted"] == 1 and bad["sum_bad"] == 2 and bad["over_influence"] == 1
    assert bad["max_influences"] == 6 and bad["max_influences"] > INF_MAX

    # 3) 包围盒体积：下降比例算对（>5% 判不合格）
    keep, drop = volume_ratio((0, 1, 0, 1, 0, 1), (0, 0.9, 0, 1, 0, 1))
    assert abs(keep - 0.9) < 1e-9 and drop > VOL_DROP

    # 4) 旋转不变代理：刚性旋转比值=1，各向缩小 0.9 比值=0.9
    pts = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)]
    rot = [(0, 0, 0), (-1, 0, 0), (0, 0, 1), (0, -1, 0)]
    assert abs(spread_ratio(pts, rot) - 1.0) < 1e-9
    assert abs(spread_ratio(pts, [(p[0] * 0.9, p[1] * 0.9, p[2] * 0.9) for p in pts]) - 0.9) < 1e-9

    # 5) 骨架体检：断链约束 / 孤儿 DEF / 无对应骨顶点组
    h = health_issues({"DEF-a", "DEF-b", "ORG-x"},
                      [("ORG-x", "R", "DEF-b"), ("ORG-x", "R", "MISSING")],
                      {"DEF-a", "Junk"}, {"DEF-a"})
    assert h["broken_constraints"] and h["orphan_def"] == ["DEF-b"] and h["stray_groups"] == ["Junk"]
    assert h["ok"] is False

    # 6) 剪影占格差异：同图=0，全错=1
    assert mask_diff([1, 0, 1], [1, 0, 1]) == 0.0
    assert mask_diff([1, 1, 0], [0, 0, 1]) == 1.0

    # 7) 剪影网格：同样点集必须得到同样掩码（可复现），且非空
    g1 = silhouette_grid(pts, 8, (0, 2))
    g2 = silhouette_grid(pts, 8, (0, 2))
    assert g1 == g2 and sum(g1) >= 3  # 4 点投到 (x,z) 有 1 点重合

    # 7b) 孤儿 DEF 三分类：手指/面部豁免，脊柱/大腿/hair 属结构性缺失
    c = classify_orphans(["DEF-f_index.01.L", "DEF-palm.02.R", "DEF-forehead.R.001",
                          "DEF-spine", "DEF-thigh.L.001", "DEF-hair_long_01.01.L"])
    assert c["capability"] == ["DEF-f_index.01.L", "DEF-forehead.R.001", "DEF-palm.02.R"]
    assert c["structural"] == ["DEF-hair_long_01.01.L", "DEF-spine", "DEF-thigh.L.001"]
    assert c["ok"] is False
    assert classify_orphans(["DEF-lip.B.L", "DEF-toe.R"])["ok"] is True
    # 手不属于能力豁免：手腕以下必须有权重（小春两件就栽在这条）
    h = classify_orphans(["DEF-hand.L", "DEF-f_index.01.L"])
    assert h["structural"] == ["DEF-hand.L"] and h["capability"] == ["DEF-f_index.01.L"]

    # 7c) 多网格扫描：骨在 A 网格无权、在 B 网格有权 → 不算孤儿
    class _B:
        name = "DEF-x"
    class _Rig:
        data = type("D", (), {"bones": [_B()]})()
        pose = type("P", (), {"bones": []})()
    class _Mesh:
        data = type("MD", (), {"vertices": []})()
        vertex_groups = []
    # 用真实对象构造：两网格各持一个组，并集里两根骨都有权重
    class V:
        def __init__(self, groups): self.groups = groups
    class G:
        def __init__(self, group, weight): self.group, self.weight = group, weight
    class VG:
        def __init__(self, name): self.name = name
    m1 = _Mesh(); m1.data.vertices = [V([G(0, 1.0)])]; m1.vertex_groups = [VG("DEF-a")]
    m2 = _Mesh(); m2.data.vertices = [V([G(0, 1.0)])]; m2.vertex_groups = [VG("DEF-b")]
    class Rig2:
        data = type("D", (), {"bones": [type("B", (), {"name": "DEF-a"})(),
                                        type("B", (), {"name": "DEF-b"})]})()
        pose = type("P", (), {"bones": []})()
    sc = scan_all(Rig2(), [m1, m2])
    assert sc["orphan_def"] == [], sc

    # 7d) IK/FK 开关识别：只认 IK_FK / FK_IK / IKFK（含 .L/.R 后缀），名字撞车的不算
    assert is_fk_prop("IK_FK") and is_fk_prop("IK_FK.L") and is_fk_prop("ikfk")
    assert not is_fk_prop("rig_id") and not is_fk_prop("IK_FK_thigh") and not is_fk_prop("FK")

    # 8) 真件快照：改后用零跳过重排 → 影响数回到 4；静息剪影 0 差异
    d = json.load(open(SNAP, encoding="utf-8"))
    assert d["after"]["weights"]["max_influences"] == 4, d["after"]["weights"]
    assert d["after"]["weights"]["over_influence"] == 0
    assert d["before"]["weights"]["over_influence"] == 0
    assert d["rest_silhouette_diff"] == 0.0
    # 未归一化是存量问题：两版都 ~23500，不要把它当本轮回归
    assert abs(d["before"]["weights"]["sum_bad"] - d["after"]["weights"]["sum_bad"]) < 100
    assert d["after"]["weights"]["sum_bad"] > 20000

    print("rig_health 9/9 通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
