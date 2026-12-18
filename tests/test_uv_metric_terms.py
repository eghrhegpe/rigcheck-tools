# -*- coding: utf-8 -*-
"""test_uv_metric_terms.py — 指标术语单源（uv_terms）与真实接口返回键对账。

钉三件事：
  1. 注册表自检（别名指向、必填字段、同名异义）必须 0 问题；
  2. 各公开函数**运行时真实返回键**必须与 `uv_terms.API_KEYS` 登记一致——
     新增/改名一个指标而没进词表，这里会红，避免「同一个词又算出一个新量」；
  3. 覆盖率只允许 `uv_raster_coverage` 一处实现（禁止再写第二套 `_coverage`）。
"""
import os
import re
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from uv import uv_terms as T
from uv import uv_injectivity as INJ
from uv import uv_legalize as LG
from uv import uv_global_pack as GP
from uv import uv_texel_metrics as TM


def _two_squares():
    """两个互不重叠的单位方块（各 2 三角），UV 分别落在左下与右上象限。"""
    V = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
         (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)]
    UV = [(0.05, 0.05), (0.45, 0.05), (0.45, 0.45), (0.05, 0.45),
          (0.55, 0.55), (0.95, 0.55), (0.95, 0.95), (0.55, 0.95)]
    F = [[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7]]
    FT = [[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7]]
    return (np.asarray(V, float), np.asarray(UV, float),
            np.asarray(F, dtype=object), np.asarray(FT, dtype=object),
            [[0, 1], [2, 3]])


def _small_squares():
    """两个 0.2 见方 chart（各 2 三角），给排料用。"""
    V, _, F, FT, groups = _two_squares()
    UV = [(0.05, 0.05), (0.25, 0.05), (0.25, 0.25), (0.05, 0.25),
          (0.60, 0.60), (0.80, 0.60), (0.80, 0.80), (0.60, 0.80)]
    return V, np.asarray(UV, float), F, FT, groups


def test_registry_selfcheck():
    assert T.check() == []


def test_audit_faces_keys_match_registry():
    V, VT, F, FT, groups = _two_squares()
    r = INJ.audit_faces(V, VT, F, FT, groups[0], include_pairs=False)
    assert sorted(r.keys()) == sorted(T.API_KEYS['audit_faces']), \
        T.undocumented('audit_faces', r.keys())
    assert T.undocumented('audit_faces', r.keys()) == []


def test_whole_atlas_audit_keys_match_registry():
    V, VT, F, FT, groups = _two_squares()
    r = LG.whole_atlas_audit(V, VT, F, FT, include_pairs=True)
    assert sorted(r.keys()) == sorted(T.API_KEYS['whole_atlas_audit'])
    assert T.undocumented('whole_atlas_audit', r.keys()) == []
    # 两个不相交方块必须是合法的；合法只有在对的阈值口径下才成立
    assert r['audit_legal'] is True and r['bad_charts'] == 0 and r['whole_pairs'] == 0


def test_calibrate_keys_match_registry():
    V, VT, F, FT, groups = _two_squares()
    r = GP.calibrate_chart_density(V, VT, F, FT, groups=groups,
                                   target_uvarea=0.40, guard_legal=True, guard_canvas=True)
    assert sorted(r.keys()) == sorted(T.API_KEYS['calibrate_chart_density'])
    assert T.undocumented('calibrate_chart_density', r.keys()) == []


def test_pack_stats_keys_match_registry():
    # 用 0.2 见方的 chart：0.4 见方的两个 chart 在 targets=None（全部朝中心）下会把中心
    # 占死、剩余边带只有 38px < 52px，排料必然失败——那是贪心落位的已知边界，不是键名问题。
    V, VT, F, FT, groups = _small_squares()
    r = GP.pack_charts_global(VT, F, FT, groups=groups, resolution=128, padding=1, margin=1)
    assert sorted(r['stats'].keys()) == sorted(T.API_KEYS['pack_charts_global.stats'])
    assert T.undocumented('pack_charts_global.stats', r['stats'].keys()) == []


def test_repair_stats_keys_match_registry():
    V, VT, F, FT, groups = _two_squares()
    VTn, FTn, stats = LG.repair_illegal_charts(V, VT, F, FT, greedy_max_faces=16)
    assert sorted(stats.keys()) == sorted(T.API_KEYS['repair_illegal_charts.stats'])
    assert T.undocumented('repair_illegal_charts.stats', stats.keys()) == []


def test_texel_stats_keys_match_registry():
    V, VT, F, FT, groups = _two_squares()
    r = TM.atlas_texel_stats(V, VT, F, FT, groups, res=1024)
    assert sorted(r.keys()) == sorted(T.API_KEYS['atlas_texel_stats'])
    assert T.undocumented('atlas_texel_stats', r.keys()) == []


def test_single_coverage_implementation():
    """覆盖率只许有 uv_raster_coverage 一个实现；其它模块出现 def _coverage/def coverage 即失败。"""
    uvdir = os.path.join(HERE, 'uv')
    hits = []
    for fn in sorted(os.listdir(uvdir)):
        if not fn.endswith('.py') or fn == 'uv_raster_coverage.py':
            continue
        src = open(os.path.join(uvdir, fn), encoding='utf-8').read()
        if re.search(r'^def (_?coverage)\s*\(', src, re.M):
            hits.append(fn)
    assert hits == [], f'重复的覆盖率实现: {hits}'