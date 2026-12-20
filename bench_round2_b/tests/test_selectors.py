"""自适应选择规则的纯函数测试（TDD）。"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import common


def test_ao_picks_first_feasible_smallest_distance():
    readings = [
        dict(dist=0.05, ao_black_pct=18.0),
        dict(dist=0.08, ao_black_pct=16.0),
        dict(dist=0.12, ao_black_pct=9.0),
        dict(dist=0.2, ao_black_pct=6.0),
        dict(dist=0.35, ao_black_pct=4.0),
    ]
    chosen, feasible = common.select_ao(readings, target=10.0)
    assert chosen['dist'] == 0.12
    assert [r['dist'] for r in feasible] == [0.12, 0.2, 0.35]


def test_ao_falls_back_to_default_when_none_feasible():
    readings = [
        dict(dist=0.05, ao_black_pct=18.0),
        dict(dist='default', ao_black_pct=14.0),
    ]
    chosen, feasible = common.select_ao(readings, target=10.0)
    assert chosen['dist'] == 'default'
    assert feasible == []


def test_ao_none_black_takes_tightest():
    readings = [dict(dist=0.05, ao_black_pct=None), dict(dist=0.08, ao_black_pct=2.0)]
    chosen, _ = common.select_ao(readings, target=1.0)
    assert chosen['dist'] == 0.08


def test_curv_picks_lowest_miss_with_std_floor():
    readings = [
        dict(dist=0.05, radius=0.001, curv_missed_pct=0.5, curv_std=0.079),
        dict(dist=0.05, radius=0.004, curv_missed_pct=0.5, curv_std=0.02),   # std 塌缩，剔除
        dict(dist=0.12, radius=0.001, curv_missed_pct=0.2, curv_std=0.076),
    ]
    chosen = common.select_curv(readings, std_floor=0.04)
    assert (chosen['dist'], chosen['radius']) == (0.12, 0.001)


def test_curv_tie_break_higher_std_then_smaller_radius():
    readings = [
        dict(dist=0.12, radius=0.004, curv_missed_pct=0.2, curv_std=0.14),
        dict(dist=0.12, radius=0.001, curv_missed_pct=0.2, curv_std=0.076),
    ]
    chosen = common.select_curv(readings, std_floor=0.04)
    assert chosen['radius'] == 0.004  # 同漏投取 std 高
    readings2 = [dict(dist=0.12, radius=0.002, curv_missed_pct=0.2, curv_std=0.076),
                 dict(dist=0.12, radius=0.001, curv_missed_pct=0.2, curv_std=0.076)]
    chosen2 = common.select_curv(readings2, std_floor=0.04)
    assert chosen2['radius'] == 0.001  # std 相同取半径小


def test_curv_all_collapsed_falls_back_to_pool():
    readings = [dict(dist=0.05, radius=0.004, curv_missed_pct=0.5, curv_std=0.01)]
    chosen = common.select_curv(readings, std_floor=0.04)
    assert chosen['curv_missed_pct'] == 0.5
