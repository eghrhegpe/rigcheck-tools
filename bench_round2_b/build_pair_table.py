#!/usr/bin/env python3
"""汇总 B0–B3 配对读数：CSV 逐资产表 + 分组汇总 JSON（中位/p10/p90、方向计数、相对 default 增益）。"""
import csv
import json
import math
import os
from numbers import Real

import numpy as np

if __package__:
    from . import common
else:
    import common

DATA = os.path.join(common.ROOT, 'round2', 'B', 'data')
METRICS = ['tilt_mean', 'tilt_gt60_pct', 'ao_mean', 'ao_black_pct',
           'curv_missed_pct', 'curv_std', 'coverage_pct', 'cost_wall']
CONFIGS = ['B0', 'B1', 'B2', 'B3']
# 越低越好的指标
LOWER_BETTER = {'tilt_mean', 'tilt_gt60_pct', 'ao_black_pct', 'curv_missed_pct', 'cost_wall'}
CURV_GAIN_PP = 0.3


def _finite_metric(value):
    return value if isinstance(value, Real) and not isinstance(value, bool) and math.isfinite(value) else None


def _percentage(rec, key):
    value = _finite_metric(rec.get(key))
    return value if value is not None and 0 <= value <= 100 else None


def _ao_target(b0):
    base_ao = _percentage(b0, 'ao_black_pct')
    return None if base_ao is None else max(common.AO_TARGET_FLOOR_PCT, base_ao)


def recommend(b0, b1, b2, b3):
    """仅凭已测证据选择配方。UNVERIFIED 表示缺证据或未找到达标配方。"""
    target = _ao_target(b0)
    if target is None:
        return 'UNVERIFIED'
    a1, a2, a3 = (_percentage(rec, 'ao_black_pct') for rec in (b1, b2, b3))
    c1, c2, c3 = (_percentage(rec, 'curv_missed_pct') for rec in (b1, b2, b3))
    if a1 is not None and a1 <= 5.0 and c1 is not None and c1 <= 2.0:
        return 'B1'
    if (a3 is not None and a3 <= target and c2 is not None and c3 is not None
            and c2 - c3 >= CURV_GAIN_PP):
        return 'B3'
    if a2 is not None and a2 <= target and c2 is not None:
        return 'B2'
    return 'UNVERIFIED'



def med_pct(xs):
    xs = [float(x) for x in xs if _finite_metric(x) is not None]
    if not xs:
        return {}
    return {'n': len(xs), 'med': round(float(np.median(xs)), 3),
            'p10': round(float(np.percentile(xs, 10)), 3),
            'p90': round(float(np.percentile(xs, 90)), 3)}


def main():
    with open(os.path.join(DATA, 'pair_readings.json'), encoding='utf-8') as stream:
        readings = json.load(stream)
    with open(os.path.join(common.FULL, 'bake_full_runs.json'), encoding='utf-8') as stream:
        runs_d = json.load(stream)
    with open(os.path.join(common.FULL, 'bake_full_tight_runs.json'), encoding='utf-8') as stream:
        runs_t = json.load(stream)
    for aid, cfgs in readings.items():
        for cfg in CONFIGS:
            rec = cfgs[cfg] = cfgs.get(cfg) or {}
            for metric in METRICS:
                if metric in rec:
                    rec[metric] = (_percentage(rec, metric) if metric.endswith('_pct')
                                   else _finite_metric(rec[metric]))
        for cfg, history in (('B0', runs_d), ('B1', runs_t)):
            if cfgs[cfg].get('cost_wall') is None:
                cfgs[cfg]['cost_wall'] = _finite_metric((history.get(aid) or {}).get('wall'))
    assets = common.load_assets()
    aids = sorted(set(common.black_assets()) & set(readings))

    rows = []
    for aid in aids:
        asset = assets.get(aid) or {}
        row = {'asset': aid, 'char': asset.get('char', ''),
               'outfit': asset.get('outfit', '')}
        for cfg in CONFIGS:
            rec = readings[aid].get(cfg, {})
            for m in METRICS:
                row[f'{cfg}_{m}'] = rec.get(m)
        rows.append(row)

    csv_path = os.path.join(DATA, 'pair_b0_b3.csv')
    with open(csv_path, 'w', newline='') as f:
        columns = ['asset', 'char', 'outfit'] + [f'{cfg}_{m}' for cfg in CONFIGS for m in METRICS]
        w = csv.DictWriter(f, fieldnames=columns)
        w.writeheader(); w.writerows(rows)

    summary = {'n': len(aids), 'per_config': {}, 'paired_vs_B0': {}, 'per_asset': {}}
    for cfg in CONFIGS:
        summary['per_config'][cfg] = {m: med_pct([readings[a].get(cfg, {}).get(m) for a in aids])
                                      for m in METRICS}

    # 逐配置相对 B0 的方向计数（lower-better 指标）
    for m in LOWER_BETTER:
        dirs = {}
        for cfg in CONFIGS[1:]:
            imp = eq = wor = 0
            for a in aids:
                b0 = readings[a].get('B0', {}).get(m); x = readings[a].get(cfg, {}).get(m)
                if b0 is None or x is None:
                    continue
                if x < b0 - 1e-9: imp += 1
                elif x == b0: eq += 1
                else: wor += 1
            dirs[cfg] = {'better': imp, 'equal': eq, 'worse': wor, 'n': imp + eq + wor}
        summary['paired_vs_B0'][m] = dirs

    for a in aids:
        b0, b1, b2, b3 = (readings[a][cfg] for cfg in CONFIGS)
        target = _ao_target(b0)
        curv = {k: _finite_metric(v) for k, v in (b3.get('curv_selected') or {}).items()}
        ao_dist = (b3.get('ao_selected') or {}).get('dist')
        if not isinstance(ao_dist, str):
            ao_dist = _finite_metric(ao_dist)
        summary['per_asset'][a] = dict(
            recommend=recommend(b0, b1, b2, b3),
            ao_target=None if target is None else round(target, 2),
            B1_ao_black=b1.get('ao_black_pct'), B2_ao_black=b2.get('ao_black_pct'),
            B3_ao_black=b3.get('ao_black_pct'),
            B2_curv_miss=b2.get('curv_missed_pct'), B3_curv_miss=b3.get('curv_missed_pct'),
            B2_tilt=b2.get('tilt_mean'), B3_tilt=b3.get('tilt_mean'),
            B3_ao_dist=ao_dist, B3_curv=curv)

    common.write_json(os.path.join(DATA, 'pair_summary.json'), summary, indent=1)
    print('rows', len(rows), 'csv', csv_path)
    for cfg in CONFIGS:
        s = summary['per_config'][cfg]
        print(cfg, 'tilt_med', s['tilt_mean'].get('med'), 'ao_black_med',
              s['ao_black_pct'].get('med'), 'curv_miss_med', s['curv_missed_pct'].get('med'),
              'wall_med', s['cost_wall'].get('med'))


if __name__ == '__main__':
    main()
