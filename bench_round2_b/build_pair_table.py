#!/usr/bin/env python3
"""汇总 B0–B3 配对读数：CSV 逐资产表 + 分组汇总 JSON（中位/p10/p90、方向计数、相对 default 增益）。"""
import os, json, csv, sys
sys.path.insert(0, os.path.dirname(__file__))
import common
import numpy as np

DATA = os.path.join(common.ROOT, 'round2', 'B', 'data')
METRICS = ['tilt_mean', 'tilt_gt60_pct', 'ao_mean', 'ao_black_pct',
           'curv_missed_pct', 'curv_std', 'coverage_pct', 'cost_wall']
CONFIGS = ['B0', 'B1', 'B2', 'B3']
# 越低越好的指标
LOWER_BETTER = {'tilt_mean', 'tilt_gt60_pct', 'ao_black_pct', 'curv_missed_pct', 'cost_wall'}


def med_pct(xs):
    xs = [float(x) for x in xs if x is not None and x == x]
    if not xs:
        return {}
    return {'n': len(xs), 'med': round(float(np.median(xs)), 3),
            'p10': round(float(np.percentile(xs, 10)), 3),
            'p90': round(float(np.percentile(xs, 90)), 3)}


def main():
    readings = json.load(open(os.path.join(DATA, 'pair_readings.json')))
    runs_d = json.load(open(os.path.join(common.FULL, 'bake_full_runs.json')))
    runs_t = json.load(open(os.path.join(common.FULL, 'bake_full_tight_runs.json')))
    for aid, cfgs in readings.items():
        if cfgs['B0'].get('cost_wall') is None:
            cfgs['B0']['cost_wall'] = runs_d.get(aid, {}).get('wall')
        if cfgs['B1'].get('cost_wall') is None:
            cfgs['B1']['cost_wall'] = runs_t.get(aid, {}).get('wall')
    assets = common.load_assets()
    aids = sorted(set(common.black_assets()) & set(readings))

    rows = []
    for aid in aids:
        row = {'asset': aid, 'char': assets.get(aid, {}).get('char', ''),
               'outfit': assets.get(aid, {}).get('outfit', '')}
        for cfg in CONFIGS:
            rec = readings[aid].get(cfg, {})
            for m in METRICS:
                row[f'{cfg}_{m}'] = rec.get(m)
        rows.append(row)

    csv_path = os.path.join(DATA, 'pair_b0_b3.csv')
    with open(csv_path, 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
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

    # 逐资产推荐分流：
    #  - B1（全 tight）：仅当 tight AO 黑 ≤5% 且曲率漏投 ≤2%（本批 29 个默认均不满足）
    #  - B2（tight 法线/曲率 + default AO）：基线混合
    #  - B3（自适应）：AO 达标且曲率漏投相对 B2 再降 ≥0.3pp 时选用
    CURV_GAIN_PP = 0.3
    for a in aids:
        r = readings[a]
        b0, b1, b2, b3 = (r.get(c, {}) for c in CONFIGS)
        target = max(common.AO_TARGET_FLOOR_PCT, b0.get('ao_black_pct', 0) or 0)
        def ok_ao(rec):
            return rec.get('ao_black_pct') is not None and rec['ao_black_pct'] <= target
        if (b1.get('ao_black_pct') is not None and b1['ao_black_pct'] <= 5.0 and
                (b1.get('curv_missed_pct') or 0) <= 2.0):
            rec_name = 'B1'
        elif ok_ao(b3) and (b2.get('curv_missed_pct') or 0) - (b3.get('curv_missed_pct') or 0) >= CURV_GAIN_PP:
            rec_name = 'B3'
        else:
            rec_name = 'B2'
        summary['per_asset'][a] = dict(
            recommend=rec_name, ao_target=round(target, 2),
            B1_ao_black=b1.get('ao_black_pct'), B2_ao_black=b2.get('ao_black_pct'),
            B3_ao_black=b3.get('ao_black_pct'),
            B2_curv_miss=b2.get('curv_missed_pct'), B3_curv_miss=b3.get('curv_missed_pct'),
            B2_tilt=b2.get('tilt_mean'), B3_tilt=b3.get('tilt_mean'),
            B3_ao_dist=(r['B3'].get('ao_selected') or {}).get('dist'),
            B3_curv=(r['B3'].get('curv_selected') or {}))

    json.dump(summary, open(os.path.join(DATA, 'pair_summary.json'), 'w'), ensure_ascii=False, indent=1)
    print('rows', len(rows), 'csv', csv_path)
    for cfg in CONFIGS:
        s = summary['per_config'][cfg]
        print(cfg, 'tilt_med', s['tilt_mean'].get('med'), 'ao_black_med',
              s['ao_black_pct'].get('med'), 'curv_miss_med', s['curv_missed_pct'].get('med'),
              'wall_med', s['cost_wall'].get('med'))


if __name__ == '__main__':
    main()
