# -*- coding: utf-8 -*-
"""保权改骨位回归（ADR-009 §二十.63）：挪关节必须连权重过渡带一起挪，权重总量不变。

快照来源：matsuri_animated.blend（706 骨，膝 0.257）四版对照，Blender 5.2.5 无头，
落 `.work/tripo_image_mode_2026-12-09/knee_rebind/knee_warp.json`。
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from joint_warp import alpha_at, alpha_profile, remap_alpha, remap_param, split
from rigcheck_util import ensure_utf8_stdio

SNAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".work",
                    "tripo_image_mode_2026-12-09", "knee_rebind", "knee_warp.json")
OLD = (530.0, 100.0, 420.0)
NEW = (530.0, 100.0, 315.4)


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

    # 1) 映射是恒等：链没变就一点不动
    for z in (100.0, 200.0, 315.4, 420.0, 530.0):
        assert abs(remap_param(z, OLD, OLD) - z) < 1e-9, z
        assert abs(remap_param(z, NEW, NEW) - z) < 1e-9, z

    # 2) 端点对齐：髋→髋、踝→踝，膝→旧膝
    assert abs(remap_param(530.0, OLD, NEW) - 530.0) < 1e-9
    assert abs(remap_param(100.0, OLD, NEW) - 100.0) < 1e-9
    assert abs(remap_param(315.4, OLD, NEW) - 420.0) < 1e-9

    # 3) 单调：z 越小，映回的旧坐标也越小
    zs = [530.0, 460.0, 380.0, 315.4, 240.0, 150.0, 100.0]
    mapped = [remap_param(z, OLD, NEW) for z in zs]
    assert all(mapped[i] > mapped[i + 1] for i in range(len(mapped) - 1)), mapped

    # 4) 剖面：分箱 + 截断，不累积（源件沿腿向下 α 升）
    rows = [(100.0, 1.0), (101.0, 0.98), (105.0, 0.9), (420.0, 0.5), (500.0, 0.02), (500.5, -0.2)]
    prof = alpha_profile(rows, step=5)
    assert prof[0][0] == 100 and abs(prof[0][1] - 0.99) < 1e-9   # 100/101 同箱
    assert prof[-1][1] == 0.0, prof[-1]        # 负值截断
    assert all(abs(a) <= 1.0 for _, a in prof)

    # 5) 插值 + 端点夹紧
    prof = [(100.0, 1.0), (300.0, 0.6), (500.0, 0.0)]
    assert abs(alpha_at(prof, 200.0) - 0.8) < 1e-9
    assert alpha_at(prof, 50.0) == 1.0 and alpha_at(prof, 600.0) == 0.0

    # 6) split 保总量、保组内比例
    out = split(0.8, 0.25, {"DEF-thigh.L": 0.6, "DEF-thigh.L.001": 0.4})
    assert abs(sum(out.values()) - 0.8) < 1e-12
    assert abs(out["DEF-thigh.L"] / out["DEF-thigh.L.001"] - 1.5) < 1e-12

    # 7) 新膝位置取到旧膝的 α（过渡带跟着关节走，形状不变）
    prof = alpha_profile([(420.0, 0.5), (415.0, 0.55), (425.0, 0.45)], step=5)
    assert abs(remap_alpha(315.4, prof, OLD, NEW) - 0.5) < 1e-9

    # 8) 真件快照：只有「重生成 + 保权重排」同时对齐了过渡带且没把形变打炸
    d = json.load(open(SNAP, encoding="utf-8"))
    v = d["variants"]
    assert abs(v["src"]["transition_z"] - 415.3) < 0.5
    assert abs(v["handmove_warp"]["transition_z"] - 315.4) < 1.0, v["handmove_warp"]["transition_z"]
    # 手挪骨留下约束不一致：同一权重最坏边拉伸 11.5×
    assert v["handmove_warp"]["pose60_max"] > 8.0, v["handmove_warp"]["pose60_max"]
    # 重生成那一行已撤回（形变冻结，测的是死姿态），不再当证据用
    assert "INVALID" in v["regen_warp"]
    # 修好 IK_FK 之后的真数据：过渡带对齐、活性恢复、膝弯比源件更轻
    fx = v["regen_fixed"]
    assert abs(fx["transition_z"] - 315.4) < 1.0, fx["transition_z"]
    assert fx["activity_delta_mm"] > 200, fx["activity_delta_mm"]
    assert len(set(fx["frames_unmuted"].values())) > 1
    assert fx["pose60_max"] <= v["src"]["pose60_max"]
    assert abs(fx["alpha_step_mean"] - v["src"]["alpha_step_mean"]) < 1e-4
    # heat 重算丢了源件的平滑度（台阶差 4 倍）
    assert v["handmove_heat"]["alpha_step_mean"] > 4 * v["src"]["alpha_step_mean"]
    # 过渡带对齐了，但手挪骨没解决问题
    assert v["handmove_heat"]["transition_z"] > 340.0

    print("joint_warp 8/8 OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
