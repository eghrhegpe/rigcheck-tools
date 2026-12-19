#!/usr/bin/env python3
"""面数梯度归因：5k/10k/20k × default/tight/b2 指标趋势与三因归因。

归因口径（全部基于实测读数，不做主观推断）：
- 面数预算：指标随面数单调改善且 5k→20k 降幅 ≥ 阈值（倾角 ≥3°、漏投 ≥1.5pp、AO 黑 ≥2pp）。
- 投射对应关系：漏投/倾角在三档间基本持平（变化 < 阈值），与面数无关，指向拓扑/光线 cage 对应。
- 遮蔽/UV：default 距离下 AO 黑占比在三档都 >5%，且对距离收紧（default→tight）和面数都不敏感。
输出 data/gradient_summary.json + data/gradient_table.csv。
"""
import os, json, csv, sys
sys.path.insert(0, os.path.dirname(__file__))
import common

DATA = os.path.join(common.ROOT, 'round2', 'B', 'data')
LEVELS = ['5k', '10k', '20k']
METRICS = ['tilt_mean', 'tilt_gt60_pct', 'ao_black_pct', 'ao_mean', 'curv_missed_pct', 'curv_std', 'coverage_pct']

TILT_GAIN_DEG = 3.0
MISS_GAIN_PP = 1.5
AO_GAIN_PP = 2.0


def trend(vals):
    """vals: [5k,10k,20k]；返回 (5k→20k 净变化, 5k→10k 变化, 10k→20k 变化)。"""
    if any(v is None for v in vals):
        return None, None, None
    return (round(vals[-1] - vals[0], 3),
            round(vals[1] - vals[0], 3),
            round(vals[-1] - vals[1], 3))


def main():
    g = json.load(open(os.path.join(DATA, 'gradient_readings.json')))
    rows = []
    summary = {}
    for aid, levels in g.items():
        summary[aid] = {}
        for cfg in ['default', 'tight', 'b2']:
            series = {m: [levels[l].get(cfg, {}).get(m) for l in LEVELS] for m in METRICS}
            summary[aid][cfg] = {m: dict(zip(LEVELS, v)) for m, v in series.items()}
            for l in LEVELS:
                rec = levels[l].get(cfg, {})
                row = {'asset': aid, 'level': l, 'config': cfg, 'nfaces': rec.get('nfaces')}
                row.update({m: rec.get(m) for m in METRICS})
                rows.append(row)
        # 归因（tight 口径为主，default 对照）
        t = {l: levels[l].get('tight', {}) for l in LEVELS}
        d = {l: levels[l].get('default', {}) for l in LEVELS}
        attribution = {}
        # 法线倾角：5k→20k 净降 ≥3° 记面数预算；改善主要落在 5k→10k 记 10k 饱和
        tv = [t.get(c, {}).get('tilt_mean') for c in LEVELS]
        d50, d51, d12 = trend(tv)
        if d50 is not None and d50 <= -TILT_GAIN_DEG:
            attribution['tilt'] = '面数预算' if (d51 is not None and d12 is not None and abs(d12) < abs(d51)) else '面数预算（20k 仍在改善）'
        else:
            attribution['tilt'] = '投射对应/高模细节（面数不敏感）'
        # 曲率漏投：5k→20k 净降 ≥1.5pp 记面数预算
        mv = [t.get(c, {}).get('curv_missed_pct') for c in LEVELS]
        dm50, dm51, dm12 = trend(mv)
        attribution['curv_miss'] = '面数预算' if (dm50 is not None and dm50 <= -MISS_GAIN_PP) else '投射对应关系（面数不敏感）'
        # AO 黑占：default 三档都 >5% → 遮蔽/UV 岛；随面数明显下降 → 面数相关
        ao = [d.get(c, {}).get('ao_black_pct') for c in LEVELS]
        dao50, _, _ = trend(ao)
        if all(v is not None and v > 5.0 for v in ao):
            attribution['ao'] = '遮蔽/UV 岛（面数与距离均不敏感）'
        elif dao50 is not None and dao50 <= -AO_GAIN_PP:
            attribution['ao'] = '面数预算（部分）'
        else:
            attribution['ao'] = '距离/遮蔽混合'
        summary[aid]['attribution'] = attribution
        summary[aid]['gradient_delta'] = dict(
            tilt_tight=dict(d5k_20k=d50, d5k_10k=d51, d10k_20k=d12),
            curv_tight=dict(d5k_20k=dm50, d5k_10k=dm51, d10k_20k=dm12),
            ao_default=dict(d5k_20k=dao50))

    with open(os.path.join(DATA, 'gradient_table.csv'), 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader(); w.writerows(rows)
    json.dump(summary, open(os.path.join(DATA, 'gradient_summary.json'), 'w'), ensure_ascii=False, indent=1)
    for aid, s in summary.items():
        print(aid, s['attribution'])


if __name__ == '__main__':
    main()
