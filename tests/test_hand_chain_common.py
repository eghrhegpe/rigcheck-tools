# -*- coding: utf-8 -*-
"""hand_chain_common 纯函数单测：指链归属、边统计与权重平滑。"""
import os
import sys
from types import SimpleNamespace

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from hand import hand_chain_common as hc  # noqa: E402


def _g(group, weight):
    return SimpleNamespace(group=group, weight=weight)


def t_chain_of_groups_picks_max_above_threshold():
    gname = {0: "DEF-f1.01.R", 1: "DEF-f2.01.R"}
    assert hc.chain_of_groups([_g(0, 0.2), _g(1, 0.7)], gname) == "DEF-f2"
    assert hc.chain_of_groups([_g(0, 0.02)], gname) is None
    assert hc.chain_of_groups([], gname) is None


def t_mesh_chains_maps_all_vertices():
    m = SimpleNamespace(data=SimpleNamespace(vertices=[
        SimpleNamespace(groups=[_g(0, 0.4)]),
        SimpleNamespace(groups=[]),
        SimpleNamespace(groups=[_g(1, 0.8)]),
    ]))
    out = hc.mesh_chains(m, {0: "DEF-f1.01.R", 1: "DEF-thumb.02.R"})
    assert out == ["DEF-f1", None, "DEF-thumb"]


def t_edge_neighbors_and_lengths():
    E = np.array([[0, 1], [1, 2]], int)
    assert hc.edge_neighbors(E) == {0: {1}, 1: {0, 2}, 2: {1}}
    V = np.array([[0, 0, 0], [3, 0, 0], [3, 4, 0]], float)
    assert np.allclose(hc.edge_lengths(V, E), [3.0, 4.0])


def t_edge_ratios_symmetric():
    r = hc.edge_ratios(np.array([1.0, 2.0]), np.array([2.0, 1.0]))
    assert np.allclose(r, [2.0, 2.0])


def t_edge_kind_stats():
    E = np.array([[0, 1], [1, 2], [2, 3], [3, 4]], int)
    r = np.array([1.0, 2.0, 3.0, 4.0])
    chains = ["f1", "f1", "f2", None, None]
    out = hc.edge_kind_stats(r, E, chains)
    assert out["same"]["n"] == 1 and out["same"]["p95"] == 1.0
    assert out["web"]["n"] == 1 and out["web"]["p95"] == 2.0
    assert out["palm"]["n"] == 1 and out["palm"]["p95"] == 3.0
    assert "other" not in out


def t_smooth_weights_once_normalizes_and_keeps_old_keys():
    cur = {0: {"a": 1.0, "b": 0.0}, 1: {"a": 1.0, "b": 1.0}}
    nb = {0: {1}, 1: {0}}
    nxt = hc.smooth_weights_once(cur, nb)
    assert set(nxt) == {0, 1}
    assert abs(sum(nxt[0].values()) - 1.0) < 1e-9
    assert set(nxt[0]) == {"a", "b"}
    assert abs(nxt[0]["a"] - (1.0 + 1.0) / 3.0) < 1e-9
    assert abs(nxt[0]["b"] - 1.0 / 3.0) < 1e-9


from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402


def main():
    return testkit.sweep(globals())


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))