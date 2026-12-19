# -*- coding: utf-8 -*-
"""geom_contract 的单元测试 + 夹具负控（2026-12-15，docs/909 第二轮 level 1）。

两层：
  1. 读数对不对：面积 / 退化面 / 非流形 / 二面角 / 拉伸 p95 / 包围盒。
  2. 判据抓不抓得住：内置夹具每个都是「已知缺陷」，判词必须点出来。
"""
import sys
from pathlib import Path

import numpy as np

R = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(R))

from tools.gate import geom_contract as G  # noqa: E402

CFG = G.load_config()


def test_bbox_and_area():
    V = [[0, 0, 0], [10, 0, 0], [10, 10, 0], [0, 10, 0]]
    b = G.bbox_mm(V)
    assert b["size"] == [10.0, 10.0, 0.0]
    a = G.face_areas(V, [[0, 1, 2, 3]])[0]
    assert abs(a - 100.0) < 1e-9, a


def test_degenerate_only_when_collinear():
    # 重复顶点会把四边形退化成三角形（面积不为 0），共线才真的为 0
    dup = G.degenerate_faces([[0, 0, 0], [0, 0, 0], [10, 0, 0], [0, 10, 0]],
                             [[0, 1, 2, 3]], CFG["degenerate_area_eps"])
    col = G.degenerate_faces([[0, 0, 0], [10, 0, 0], [20, 0, 0], [30, 0, 0]],
                             [[0, 1, 2, 3]], CFG["degenerate_area_eps"])
    assert dup == [] and col == [0], (dup, col)


def test_nonmanifold_threshold_is_three_faces():
    # 一条边被 2 个面共用 = 正常；3 个面才是非流形
    two = G.edge_stats([[[0, 1, 2], [1, 0, 3]]])
    three = G.edge_stats([[[0, 1, 2], [1, 0, 3], [0, 1, 4]]])
    assert two["nonmanifold"] == 0 and three["nonmanifold"] == 1, (two, three)


def test_dihedral_matches_construction():
    th = 60.0
    V = [[0, 0, 0], [10, 0, 0], [0, 10, 0], [0, 10 * np.cos(np.radians(th)), 10 * np.sin(np.radians(th))]]
    d = G.dihedral_deg(V, [[0, 1, 2], [0, 1, 3]])
    got = d[(0, 1)]
    assert abs(got - th) < 0.5, got


def test_stretch_p95_matches_known_ratio():
    v0, f = G._grid()
    v1 = [[x * 1.97, y, z] for x, y, z in v0]
    r = G.stretch_ratio_p95(v0, v1, f)
    assert abs(r - 1.97) < 0.01, r


def test_bbox_contract_catches_scale_bake():
    v, f = G._grid()
    diag = G.bbox_mm(v)["diag"]
    scaled = [[x * 1.97, y * 1.97, z] for x, y, z in v]
    bad = G.check_bbox(scaled, {"diag": diag}, CFG["bbox_tol_frac"])
    ok = G.check_bbox(v, {"diag": diag}, CFG["bbox_tol_frac"])
    assert bad and not ok, (bad, ok)


def test_fixture_suite_all_green():
    res = G.run_fixtures(CFG)
    assert res["ok"], [r for r in res["rows"] if not r["ok"]]


def test_config_missing_key_raises():
    import tempfile, json
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "c.json"
        p.write_text(json.dumps({"stretch_ratio_max": 1.5}), encoding="utf-8")
        try:
            G.load_config(p)
        except G.ConfigError:
            pass
        else:
            raise AssertionError("缺键必须抛 ConfigError，不许用默认值")


def test_threshold_comes_from_config_not_code():
    """把上限调到 2.0×，1.9× 的夹具就该从「违规」变成「PASS」——证明确实读配置。"""
    v0, f = G._grid()
    v1 = [[x * 1.9, y, z] for x, y, z in v0]
    loose = dict(CFG, stretch_ratio_max=2.0)
    assert not G.judge(v1, f, loose, V_rest=v0)["violations"]
    assert G.judge(v1, f, CFG, V_rest=v0)["violations"]


if __name__ == "__main__":
    fns = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    bad = 0
    for n, f in fns:
        try:
            f()
        except Exception as e:  # noqa: BLE001
            bad += 1
            print("FAIL %s: %s" % (n, e))
    print("GEOM_CONTRACT %d/%d" % (len(fns) - bad, len(fns)))
    sys.exit(1 if bad else 0)