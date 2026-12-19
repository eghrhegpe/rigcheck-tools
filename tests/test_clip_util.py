# -*- coding: utf-8 -*-
"""test_clip_util.py — 「动作存在性」判词的负向钉住（docs/1067 §六点十五）

钉的不是"能不能跑通"，而是**三种必须落的判**：
  NO_MOTION 不许返回 OK（分子分母同时归零 = 静默通过，第一次写这条就栽在这）；
  DEAD 必须 FAIL；
  边界 0.19×/0.21× 不许反过来。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools.animation import clip_util as cu  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


def mk(part, move, bone, dom="DEF-spine", n=400):
    return {"part": part, "move_mm": move, "bone_mm": bone, "dom": dom, "n": n}


def test_no_motion_is_skip_not_ok():
    """整段没动作：件和骨都是 0 → 必须 SKIP，绝不能 OK（这就是 manifest 里 11 次假绿的形状）。"""
    v, info = cu.clip_verdict([mk("a", 0.0, 0.0), mk("b", 0.0, 0.0)])
    assert v == "SKIP", v
    assert "NO_MOTION" in info["reason"]


def test_part_not_following_its_bone_fails():
    v, info = cu.clip_verdict([mk("coat", 5.0, 300.0), mk("leg", 280.0, 300.0)])
    assert v == "FAIL"
    assert [r["part"] for r in info["dead"]] == ["coat"]


def test_boundary_019_vs_021():
    assert cu.clip_verdict([mk("a", 57.0, 300.0)])[0] == "FAIL"      # 0.19
    assert cu.clip_verdict([mk("a", 63.0, 300.0)])[0] == "OK"        # 0.21


def test_small_bone_travel_does_not_vote():
    """骨只走 10mm 的小件不参与投票：否则静止件会把分母做大，DEAD 永远抓不到。

    件必须**小**（20/1020 顶点 ≈ 2%，低于 big_share=5%）：SUSPECT 规则上线后，
    占半张网格又不动的件会被判 big_suspect（那是另一条必须红的判据，
    `test_welded_to_static_bone_fails` 钉的就是它）。这里只测「不投票」。
    """
    v, info = cu.clip_verdict([mk("a", 1.0, 10.0, n=20), mk("b", 400.0, 300.0, n=1000)])
    assert v == "OK" and info["alive"] == 1


def test_welded_to_static_bone_fails():
    """负样本：外套 100% 焊到走路时不动的手指骨 → 老判据把它排除在投票外、闸门 OK。
    现在必须 FAIL（它占总顶点 17%，远超 big_share）。"""
    rows = [mk("coat", 0.0, 0.0, n=4625)] + [mk("leg%d" % i, 200.0, 220.0, n=1000)
                                             for i in range(8)]
    v, info = cu.clip_verdict(rows)
    assert v == "FAIL", v
    assert [r["part"] for r in info["big_suspect"]] == ["coat"]


def test_small_static_piece_is_not_big_suspect():
    rows = [mk("trim", 0.5, 0.0, n=70)] + [mk("leg%d" % i, 200.0, 220.0, n=1000)
                                          for i in range(8)]
    v, info = cu.clip_verdict(rows)
    assert v == "OK" and info["suspect"] and not info["big_suspect"]


def test_runaway_is_warn_not_fail():
    v, info = cu.clip_verdict([mk("a", 700.0, 300.0)])
    assert v == "OK" and [r["part"] for r in info["wild"]] == ["a"]


if __name__ == "__main__":
    import traceback
    ok = 0
    bad = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            try:
                fn()
                print("ok  ", name)
                ok += 1
            except Exception:
                traceback.print_exc()
                print("FAIL", name)
                bad += 1
    print("\nclip_util 判据 %d 项，失败 %d 项" % (ok + bad, bad))
    raise SystemExit(emit_rc(1 if bad else 0))
