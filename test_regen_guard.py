# -*- coding: utf-8 -*-
"""重生成守门回归（ADR-009 §二十.66–.68）。

真件数字来自 matsuri_animated.blend 的重生成对照：
51 个自定义属性只 4 个 IK_FK 实质变化，533 条约束只 14 条不同，
快照 `.work/tripo_image_mode_2026-12-09/knee_rebind/knee_warp.json`。
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from regen_guard import diff, gate, plan, snapshot
from rigcheck_util import ensure_utf8_stdio

SNAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".work",
                    "tripo_image_mode_2026-12-09", "knee_rebind", "knee_warp.json")


def snap(ik_fk=1.0, infl=0.0, nla=("idle",), bones=("ORG-shin.L", "DEF-shin.L"), rig_id="a"):
    props = {"bone:thigh_parent.L:IK_FK": ik_fk, "obj:rig_id": 1, "bone:thigh_parent.L:IK_Stretch": 1.0}
    cons = {"ORG-shin.L::Copy Transforms.001": {"influence": infl, "mute": False},
            "ORG-shin.L::Copy Transforms": {"influence": 1.0, "mute": False}}
    return snapshot(bones, props, cons, [{"track": t, "action": t, "start": 1} for t in nla],
                    {"Matsuri_Body": "Matsuri_Rig"})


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

    # 1) 自身比较必须干净（含 rig_id/rig_ui 噪声键）
    a = snap()
    assert diff(a, a)["clean"] is True
    assert diff(a, snap(rig_id="b"))["props"] == {}  # rig_id 是噪声，不算漂移

    # 2) IK_FK 1.0 → 0.0：检出，且 plan 要还原成 1.0（不是把它改成 0）
    b = snap(ik_fk=0.0)
    d = diff(a, b)
    assert d["props"]["bone:thigh_parent.L:IK_FK"] == (1.0, 0.0)
    p = plan(a, b)
    assert p["props_set"]["bone:thigh_parent.L:IK_FK"] == 1.0
    assert p["blocked"] == []

    # 3) 约束 influence 0→1：检出并还原到 0
    c = snap(infl=1.0)
    d = diff(a, c)
    assert d["constraints"]["ORG-shin.L::Copy Transforms.001"][0]["influence"] == 0.0
    assert plan(a, c)["constraints_set"]["ORG-shin.L::Copy Transforms.001"]["influence"] == 0.0

    # 4) NLA 丢失：plan 给重建清单
    e = snap(nla=())
    assert diff(a, e)["nla"] is True
    assert plan(a, e)["nla_rebuild"] == [{"track": "idle", "action": "idle", "start": 1.0, "mute": False}]

    # 5) 骨名不一致：不自动修，直接阻断
    f = snap(bones=("ORG-shin.L",))
    p5 = plan(a, f)
    assert p5["blocked"] and "骨名不一致" in p5["blocked"][0]

    # 6) modifier 绑到别的骨架：给出重绑
    g = snapshot(["ORG-shin.L"], {"obj:rig_id": 1}, {}, [],
                 {"Matsuri_Body": "Matsuri_Rig"})
    h = snapshot(["ORG-shin.L"], {"obj:rig_id": 1}, {}, [],
                 {"Matsuri_Body": "Matsuri_Rig.001"})
    assert plan(g, h)["modifier_rebind"] == {"Matsuri_Body": "Matsuri_Rig"}

    # 7) 闸门：干净 + 活性通过 = ok；活性不过 / 帧恒定 = 失败
    ok = gate(a, a, {"fk_delta_mm": 262.0, "frame_values": [147.3, 291.0, 220.1, 289.6]})
    assert ok["ok"] is True, ok["fails"]
    bad1 = gate(a, a, {"fk_delta_mm": 5.0, "frame_values": [1, 2]})
    assert bad1["ok"] is False and "活性探针" in bad1["fails"][-1]
    bad2 = gate(a, a, {"fk_delta_mm": 262.0, "frame_values": [103.2, 103.2, 103.2]})
    assert bad2["ok"] is False and "恒定" in bad2["fails"][-1]
    # 漂移未修时，闸门必须先挡
    assert gate(b, a, {"fk_delta_mm": 262.0, "frame_values": [1, 2]})["ok"] is False

    # 8) 真件快照：只 4 个 IK_FK 实质变化；修好后活性 Δ262、帧不恒定
    k = json.load(open(SNAP, encoding="utf-8"))
    rc = k["root_cause"]
    assert "4 个 IK_FK" in rc["props_diff"]
    fx = k["variants"]["regen_fixed"]
    assert fx["activity_delta_mm"] == 262.0
    assert len(set(fx["frames_unmuted"].values())) > 1

    print("regen_guard 8/8 通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
