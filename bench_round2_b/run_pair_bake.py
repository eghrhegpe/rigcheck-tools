#!/usr/bin/env python3
"""B2 / B3 配对烘焙（29 个 AO 黑洞资产）。

B2 = Normal tight / AO default / Curvature tight
    - tight 距离烘 normal+curvature（--no-ao）
    - default 距离烘 AO（--no-normal --no-curvature）
B3 = Normal tight / AO 独立自适应 / Curvature 独立自适应
    - normal：tight 距离，仅烘 normal
    - AO：候选距离集逐资产扫描，通用规则选第一个满足 black% 阈值的最保守距离
    - 曲率：距离 × 半径分数网格扫描，选漏投最低且 std 不塌缩的组合

输出：data/pair_readings.json（逐资产 × 配置指标、所选参数、成本）。
已有 B0/B1 直接复用 full/bake_full_analysis.json，不重算。
"""
import os, json, sys
sys.path.insert(0, os.path.dirname(__file__))
import common

DATA = os.path.join(common.ROOT, 'round2', 'B', 'data')
os.makedirs(DATA, exist_ok=True)


def b2_dirs(aid):
    nc = os.path.join(common.BAKE, f'r2_b2_{aid}')
    ao = os.path.join(common.BAKE, f'r2_b2_{aid}_ao')
    return nc, ao


def bake_b2(aid):
    low, high = common.low_uv(aid), common.high_mesh(aid)
    nc, ao = b2_dirs(aid)
    r1 = common.bake(low, high, nc, flags=common.tight_flags(), keep=('normal', 'curvature'))
    r2 = common.bake(low, high, ao, flags=[], keep=('ao',))
    rec = common.analyze_mixed(nc, ao, nc)
    rec['cost_wall'] = round((r1['wall'] or 0) + (r2['wall'] or 0), 2)
    rec['bakes'] = {'nc': r1, 'ao': r2}
    return rec


def b3_normal_dir(aid):
    return os.path.join(common.BAKE, f'r2_b3_{aid}_normal')


def b3_ao_dir(aid, dist):
    return common.b3_ao_dir(aid, dist)


def b3_curv_dir(aid, dist, rad):
    return common.b3_curv_dir(aid, dist, rad)


def select_ao(aid, default_black):
    """自适应 AO 距离：升序扫描，第一个满足 black% ≤ max(1%, default black%) 的距离。

    都不满足时回退 default（无相对距离约束），记录为 fallback。
    返回 (chosen_dir, chosen_dist, readings, fallback)。
    """
    low, high = common.low_uv(aid), common.high_mesh(aid)
    target = max(common.AO_TARGET_FLOOR_PCT, default_black)
    readings = []
    for d in common.AO_DIST_CANDIDATES:
        od = b3_ao_dir(aid, d)
        flags = ['--relative-to-bounding-box', '--frontal-distance', f'{d:g}',
                 '--rear-distance', f'{d:g}']
        r = common.bake(low, high, od, flags=flags, keep=('ao',))
        m = common.analyze_mixed(_normal_stub(aid), od, od)
        readings.append(dict(dist=d, wall=r['wall'], ao_black_pct=m.get('ao_black_pct'),
                            ao_mean=m.get('ao_mean'), dir=os.path.basename(od)))
    # 回退 default（无相对距离约束）
    od = os.path.join(common.BAKE, f'r2_b3_{aid}_ao_default')
    r = common.bake(low, high, od, flags=[], keep=('ao',))
    m = common.analyze_mixed(_normal_stub(aid), od, od)
    readings.append(dict(dist='default', wall=r['wall'], ao_black_pct=m.get('ao_black_pct'),
                        ao_mean=m.get('ao_mean'), dir=os.path.basename(od)))
    chosen, feasible = common.select_ao(readings, target)
    return os.path.join(common.BAKE, chosen['dir']), chosen['dist'], readings, not feasible


def _normal_stub(aid):
    """AO-only 烘焙没有 normal 图，分析时用 B0 目录的 normal 仅作前景遮罩。"""
    return os.path.join(common.BAKE, f'tb_{aid}')


def select_curv(aid, tight_std):
    """自适应曲率：距离 × 半径网格；过滤 std 塌缩后选漏投最低，平局取 std 高、半径小。"""
    low, high = common.low_uv(aid), common.high_mesh(aid)
    floor = tight_std * common.CURV_STD_FLOOR_RATIO if tight_std else None
    readings = []
    for dist in common.CURV_DIST_CANDIDATES:
        for rad in common.CURV_RADIUS_CANDIDATES:
            cd = b3_curv_dir(aid, dist, rad)
            flags = ['--relative-to-bounding-box', '--frontal-distance', f'{dist:g}',
                     '--rear-distance', f'{dist:g}',
                     '--curvature-radius-fraction', f'{rad:g}']
            r = common.bake(low, high, cd, flags=flags, keep=('curvature',))
            m = common.analyze_mixed(_normal_stub(aid), cd, cd)
            readings.append(dict(dist=dist, radius=rad, wall=r['wall'],
                                 curv_missed_pct=m.get('curv_missed_pct'),
                                 curv_std=m.get('curv_std'), dir=os.path.basename(cd)))
    best = common.select_curv(readings, floor)
    return best, readings, floor


def bake_b3(aid, analysis):
    low, high = common.low_uv(aid), common.high_mesh(aid)
    nd = b3_normal_dir(aid)
    rn = common.bake(low, high, nd, flags=common.tight_flags(), keep=('normal',))
    default_black = analysis['default'][aid].get('ao_black_pct', 0)
    tight_std = analysis['tight'][aid].get('curv_std')
    ao_dir, ao_dist, ao_read, ao_fallback = select_ao(aid, default_black)
    curv_best, curv_read, std_floor = select_curv(aid, tight_std)
    rec = common.analyze_mixed(nd, ao_dir, os.path.join(common.BAKE, curv_best['dir']))
    ao_wall = next(x['wall'] or 0 for x in ao_read if str(x['dist']) == str(ao_dist))
    rec['cost_wall'] = round((rn['wall'] or 0) + ao_wall + (curv_best['wall'] or 0), 2)
    rec['ao_selected'] = dict(dist=ao_dist, fallback=ao_fallback, target=default_black)
    rec['curv_selected'] = dict(dist=curv_best['dist'], radius=curv_best['radius'],
                                missed=curv_best['curv_missed_pct'], std=curv_best['curv_std'],
                                std_floor=std_floor)
    rec['ao_scan'] = ao_read
    rec['curv_scan'] = curv_read
    rec['bakes'] = {'normal': rn}
    return rec


def main():
    analysis = common.load_analysis()
    aids = common.black_assets(analysis)
    out_path = os.path.join(DATA, 'pair_readings.json')
    out = json.load(open(out_path)) if os.path.exists(out_path) else {}
    # B0 / B1 复用基线读数
    for aid in aids:
        out.setdefault(aid, {})
        out[aid]['B0'] = dict(analysis['default'][aid])
        out[aid]['B1'] = dict(analysis['tight'][aid])
    for i, aid in enumerate(aids):
        if 'B2' not in out[aid]:
            print(f'[{i+1}/{len(aids)}] B2 {aid}', flush=True)
            out[aid]['B2'] = bake_b2(aid)
        if 'B3' not in out[aid]:
            print(f'[{i+1}/{len(aids)}] B3 {aid}', flush=True)
            out[aid]['B3'] = bake_b3(aid, analysis)
        json.dump(out, open(out_path, 'w'), ensure_ascii=False, indent=1)
    print('pair bake done', len(out), flush=True)


if __name__ == '__main__':
    main()
