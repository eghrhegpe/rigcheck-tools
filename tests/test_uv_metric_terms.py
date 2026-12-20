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

from core import uv_terms as T  # 2026-12-20 下沉 core（原 tools/uv/uv_terms.py）
from tools.uv import uv_injectivity as INJ
from tools.uv import uv_legalize as LG
from tools.uv import uv_global_pack as GP
from tools.uv import uv_texel_metrics as TM
from tools.uv import uv_semantic_check as SC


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


def test_roundtrip_audit_keys_match_registry():
    V, VT, F, FT, groups = _two_squares()
    r = LG.roundtrip_audit(V, VT, F, FT)
    assert sorted(r.keys()) == sorted(T.API_KEYS['roundtrip_audit'])
    assert T.undocumented('roundtrip_audit', r.keys()) == []
    assert r['in_memory_legal'] is True and r['reload_legal'] is True and r['legal_stable'] is True
    assert r['critical_triangles'] == 0


def test_subthreshold_overlap_audit_keys_match_registry():
    V = np.zeros((6, 3)); VT = np.array([(0, 0), (1, 0), (0, 1), (3, 0), (4, 0), (3, 1)], float)
    F = np.array([[0, 1, 2], [3, 4, 5]], dtype=object); FT = np.array([[0, 1, 2], [3, 4, 5]], dtype=object)
    r = LG.subthreshold_overlap_audit(VT, F, FT)
    assert sorted(r.keys()) == sorted(T.API_KEYS['subthreshold_overlap_audit'])
    assert T.undocumented('subthreshold_overlap_audit', r.keys()) == []
    assert r['dormant_pairs'] == 0 and r['truncated'] is False


def test_semantic_audit_keys_match_registry():
    V, VT, F, FT, groups = _two_squares()
    r = SC.semantic_audit(V, VT, F, FT, res=1024)
    assert sorted(r.keys()) == sorted(T.API_KEYS['semantic_audit']), \
        T.undocumented('semantic_audit', r.keys())
    assert T.undocumented('semantic_audit', r.keys()) == []
    assert r['semantic_verdict'] == 'PASS' and r['audit_legal'] is True


def test_needle_stats_keys_match_registry():
    V, VT, F, FT, groups = _two_squares()
    r = SC.needle_stats(VT, F, FT, res=1024)
    assert sorted(r.keys()) == sorted(T.API_KEYS['needle_stats']), \
        T.undocumented('needle_stats', r.keys())
    assert T.undocumented('needle_stats', r.keys()) == []


def test_texel_stats_keys_match_registry():
    V, VT, F, FT, groups = _two_squares()
    r = TM.atlas_texel_stats(V, VT, F, FT, groups, res=1024)
    assert sorted(r.keys()) == sorted(T.API_KEYS['atlas_texel_stats'])
    assert T.undocumented('atlas_texel_stats', r.keys()) == []


def test_single_coverage_implementation():
    """覆盖率只许有 uv_raster_coverage 一个实现；其它模块出现 def _coverage/def coverage 即失败。"""
    uvdir = os.path.join(HERE, 'tools', 'uv')
    hits = []
    for fn in sorted(os.listdir(uvdir)):
        if not fn.endswith('.py') or fn == 'uv_raster_coverage.py':
            continue
        src = open(os.path.join(uvdir, fn), encoding='utf-8').read()
        if re.search(r'^def (_?coverage)\s*\(', src, re.M):
            hits.append(fn)
    assert hits == [], f'重复的覆盖率实现: {hits}'


def test_new_structured_diagnostics_match_registry():
    """本轮新增的结构化诊断/漏斗/往返比较键必须与 uv_terms.DIAGNOSTIC_KEYS 一致。"""
    from tools.uv import uv_chart_merge as CM, uv_merge_engine as ME
    from tools.uv import uv_micro_absorb as MA, uv_minimal_repair as MR, uv_winding as W
    # 1) stitch_pair_diag
    V, VT, F, FT, groups = _two_squares()
    cand, d = CM.stitch_pair_diag(V, VT, F, FT, groups[0], groups[1])
    assert sorted(d.keys()) == sorted(T.DIAGNOSTIC_KEYS['stitch_pair_diag.diag']), d
    assert d['reason'] == 'no_shared_edges' and cand is None
    # 2) evaluate_pair 失败结构（无共享边）
    r = ME.evaluate_pair(V, VT, F, FT, groups[0], groups[1], groups=groups,
                         pair_indices=(0, 1), check_cross_overlap=False)
    assert r['ok'] is False and r['reason'] == 'stitch_failed'
    assert r['stitch_failure']['stage'] == 'candidate_generation'
    assert set(T.DIAGNOSTIC_KEYS['evaluate_pair.new_structured']) <= set(r.keys()), sorted(r.keys())
    assert T.undocumented('evaluate_pair', T.DIAGNOSTIC_KEYS['evaluate_pair.new_structured']) == []
    # 3) 微岛吸收日志 / 漏斗形状（无微岛时为 0 计数）
    _, _, _, log = MA.absorb_micro_charts(V, VT, F, FT, max_faces=1)
    assert sorted(log.keys()) == sorted(T.DIAGNOSTIC_KEYS['absorb_micro_charts.log']), sorted(log.keys())
    assert sorted(log['funnel'].keys()) == sorted(T.DIAGNOSTIC_KEYS['absorb_micro_charts.funnel']), log['funnel']
    assert log['funnel']['population'] == 'initial_micro_charts'
    # 4) 局部松弛日志 + chart 条目形状（两面自交一个 chart）
    V2 = [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0.2, 0.2, 0]]
    VT2 = [[0.0, 0.0], [0.8, 0.0], [0.0, 0.8], [0.2, 0.2]]
    F2 = [[0, 1, 2], [0, 3, 2]]; FT2 = [[0, 1, 2], [0, 3, 2]]
    VT3, rl = MR.relax_self_overlaps(V2, VT2, F2, FT2, res=1024, ring=0, max_sweeps=2)
    assert sorted(rl.keys()) == sorted(T.DIAGNOSTIC_KEYS['relax_self_overlaps.log']), sorted(rl.keys())
    if rl['charts']:
        extra = set(T.DIAGNOSTIC_KEYS['relax_self_overlaps.chart_entry']) - set(rl['charts'][0].keys())
        assert not extra, (extra, sorted(rl['charts'][0].keys()))
    # 5) 往返比较形状
    cmp = W.roundtrip_compare_meshes(V, VT, F, FT, V, VT, F, FT)
    assert sorted(cmp.keys()) == sorted(T.DIAGNOSTIC_KEYS['roundtrip_compare_meshes']), sorted(cmp.keys())
    assert cmp['faces_identical'] and cmp['corner_uv_identical']
    print("OK new_structured_diagnostics_match_registry")

# ── 文档生成块：docs/017 §十二 的 auto:uv-terms 与词表同源 ──────────────────

def _split_row(line):
    """按未转义的 `|` 切表格行（`\\|area2\\|` 这种单元格内的竖线不算分隔）。"""
    cells = re.split(r'(?<!\\)\|', line.strip().strip('|'))
    return [c.strip() for c in cells]


def test_markdown_tables_well_formed():
    """每张表的列数必须与表头一致（`|area2|` 这种未转义竖线会把 7 列切成 8 列）。"""
    runs, cur = [], []
    for l in T.to_markdown().splitlines():
        if l.startswith('|'):
            cur.append(l)
        elif cur:
            runs.append(cur)
            cur = []
    if cur:
        runs.append(cur)
    assert len(runs) == 2, f'期望 2 张表，实际 {len(runs)}'
    for tbl in runs:
        ncol = len(_split_row(tbl[0]))
        assert ncol in (7, 3), ncol
        for i, row in enumerate(tbl[2:], 2):          # tbl[1] 是 |---|---| 分隔行
            assert len(_split_row(row)) == ncol, \
                f'表格第 {i} 行列数 {len(_split_row(row))} != {ncol}: {row[:60]}'
    assert '\\|area2\\|' in T.to_markdown(), '绝对值竖线未转义'


def test_docgen_generator_registered_and_same_source():
    from infrastructure.docs import docgen
    g = docgen.GENERATORS.get('uv-terms')
    assert g is not None, 'GENERATORS 缺 uv-terms'
    renderer, docglobs = g
    assert any('017' in x for x in docglobs), docglobs
    assert docgen.SOURCES.get('uv-terms') == ('_rigcheck/core/uv_terms.py',)
    assert renderer(None, None) == T.to_markdown()


def test_docgen_check_and_write_roundtrip():
    """017 里块被手改 → check 报「已过期」；write 写回后 check 通过。"""
    import tempfile
    from pathlib import Path
    from infrastructure.docs import docgen
    td = tempfile.mkdtemp()
    root = Path(td)
    (root / 'docs').mkdir(parents=True)
    (root / '_rigcheck' / 'core').mkdir(parents=True)
    import shutil
    shutil.copy(os.path.join(HERE, 'core', 'uv_terms.py'),
                root / '_rigcheck' / 'core' / 'uv_terms.py')
    doc = root / 'docs' / '017-GLOSSARY.md'
    body = T.to_markdown().replace('| `uv_area_frac` |', '| `uv_area_frak` |', 1)
    doc.write_text(f'# 017\n\n<!-- auto:uv-terms -->\n{body}\n<!-- /auto -->\n', encoding='utf-8')
    probs, _ = docgen.check(root, only=['uv-terms'])
    assert any('auto:uv-terms 已过期' in p for p in probs), probs
    n, skipped = docgen.write(root, only=['uv-terms'])
    assert n == 1 and not skipped, (n, skipped)
    probs, _ = docgen.check(root, only=['uv-terms'])
    assert probs == [], probs


# ── 词表语义锁定：防「按词面自动补中文名」把同名异义写进文档 ──────────────────

def test_canonical_flipped_is_winding_normalized_not_facing():
    """canonical_flipped_faces 的 canonical = 3D 绕序归一，不是 017 §七 的朝向轴/左右。

    两格四边形条带，第二格 3D 绕序反置但 UV 按平面贴图：原始 flipped_faces=1，
    绕序归一后 canonical_flipped_faces 必须归 0（它不是翻面，只是 3D 绕序局部反了）。
    """
    V = np.array([(0, 0, 0), (1, 0, 0), (2, 0, 0), (2, 1, 0), (1, 1, 0), (0, 1, 0)], float)
    VT = np.array([(0, 0), (0.5, 0), (1, 0), (1, 0.5), (0.5, 0.5), (0, 0.5)], float)
    F = np.array([[0, 1, 4, 5], [1, 4, 3, 2]], dtype=object)   # 第二面绕序与第一面相反
    FT = np.array([[0, 1, 4, 5], [1, 4, 3, 2]], dtype=object)
    r = INJ.audit_faces(V, VT, F, FT, [0, 1], include_pairs=False)
    assert r['flipped_faces'] == 1 and r['canonical_flipped_faces'] == 0, \
        (r['flipped_faces'], r['canonical_flipped_faces'])
    assert r['winding_reversed_faces'] == 1 and r['winding_bad_edges'] == 1


def test_glossary_entries_do_not_mislabel_semantics():
    """三处按字段名容易写错的语义：锁定中文名/公式/坑列，避免再被自动补成错名。"""
    can = T.METRICS['canonical_flipped_faces']
    assert '绕序' in can['zh'] and '朝向轴' not in can['zh'], can['zh']
    assert 'winding_reversed' in can['formula'] and '同名异义' in can['note']
    frac = T.METRICS['fraction_rho_min_below']
    assert '未加权' in frac['zh'] and '未加权' in frac['formula'], frac
    alt = T.METRICS['min_altitude_px_per_face_p95']
    assert 'p95' in alt['note'] and '5 分位' in alt['formula'], alt
    # 同一键不得既登记为指标又登记为结构键
    assert sorted(set(T.METRICS) & set(T.STRUCTURAL_KEYS)) == []
