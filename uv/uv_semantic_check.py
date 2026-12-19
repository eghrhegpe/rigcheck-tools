# -*- coding: utf-8 -*-
"""uv_semantic_check.py — UV 语义质量检测器：把「合法」拆成可执行的语义档位与原因。

为什么存在（汇总踩过的坑）：
  · `audit_legal=True` 只是「面积 > area_tol 的硬重叠为 0」的精确判据，不是「可直接放行」：
      - 内存合法但写 12 位小数落盘后个别刀锋三角退化成非法（roundtrip_audit）；
      - (0, area_tol] 的正重叠被容差放行（休眠/灰区重叠），一放大或重摊就翻（subthreshold_overlap_audit）；
      - 针状退化三角（aspect = 最长边²/面积 极大，常见 1e6+，宽 ~1e-4 px）是上游 xatlas repack 输入债，
        它把 dormant 重叠和视觉采样垃圾一起带进来（蛋糕 48/49 对休眠重叠涉及 aspect>100 的面）；
      - UV 超出 [0,1] 画布不是合法性问题，但贴图/采样直接不成立。
  本模块把这些检查收成一条命令，给出 PASS / WARN / FAIL 档位与中文原因，不再让人自己拼五个审计。

档位规则：
  FAIL  硬非法（whole_atlas_audit.audit_legal=False）｜落盘回读不稳定（legal_stable=False）｜UV 越界
  WARN  合法但带风险：休眠重叠 >0（不可再变换，rescalable_max_scale 给翻线倍率）｜休眠枚举截断｜aspect>1000 针状面 >0
  PASS  以上都不触

用法：
  python3 _rigcheck/uv/uv_semantic_check.py <asset.obj> [--res 2048] [--json out.json]
退出码：0 PASS / 1 FAIL / 2 WARN。函数接口见 semantic_audit / needle_stats；返回键由 uv_terms 登记。
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

import argparse
import json
import math
import numpy as np

from uv import uv_legalize as LG
from uv import uv_semantic_core as core


def _aspect_key(level):
    """100.0 → 'needle_faces_aspect_gt_100'（整数值不带小数点）。"""
    lv = float(level)
    return "needle_faces_aspect_gt_%s" % (str(int(round(lv))) if abs(lv - round(lv)) < 1e-9 else ("%g" % lv))


def needle_stats(VT, F, FT, res=2048, aspect_levels=(100.0, 1000.0, 10000.0)):
    """针状/退化三角统计（逐面，UV 单位下算 aspect 再换算 px）。

    aspect = 最长 UV 边² / |UV 面积²|（对三角即 最长边/最小高；对多边形是统一代理），
    面积² = 3 与多边形面积的 2 倍（鞋带公式绝对值）。退化（面积²<=0）面记 collapsed_faces，
    不计入 aspect 分级。needle_uv_area_frac = aspect > 最小阈值 的面的 UV 面积 / 总 UV 面积。
    返回键：faces / collapsed_faces / needle_max_aspect / needle_max_edge_px / needle_faces_aspect_gt_<L>... /
    needle_uv_area_frac（默认阈值 100/1000/10000）。
    """
    VT = np.asarray(VT, float)
    levels = [float(x) for x in aspect_levels]
    counts = {lv: 0 for lv in levels}
    faces = len(F)
    collapsed = 0
    max_aspect = None
    max_edge_px = 0.0
    uv_area_total = 0.0
    uv_area_needle = 0.0
    amin_lv = min(levels) if levels else None
    for fi in range(faces):
        ft = [int(x) for x in FT[fi]]
        if len(ft) < 3:
            continue
        pts = VT[ft]
        # 鞋带公式（绝对值 *2 面积）
        x = pts[:, 0]; y = pts[:, 1]
        area2 = abs(float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y)))
        if area2 <= 0.0:
            collapsed += 1
            continue
        d = np.diff(np.vstack([pts, pts[0]]), axis=0)
        L = float(np.max(np.hypot(d[:, 0], d[:, 1])))
        max_edge_px = max(max_edge_px, L * res)
        asp = (L * L) / area2
        if max_aspect is None or asp > max_aspect:
            max_aspect = asp
        uv_area_total += area2
        for lv in levels:
            if asp > lv:
                counts[lv] += 1
        if amin_lv is not None and asp > amin_lv:
            uv_area_needle += area2
    out = dict(faces=faces, collapsed_faces=collapsed,
               needle_max_aspect=(float(max_aspect) if max_aspect is not None else None),
               needle_max_edge_px=float(max_edge_px),
               needle_uv_area_frac=float(uv_area_needle / uv_area_total if uv_area_total > 0 else 0.0))
    for lv in levels:
        out[_aspect_key(lv)] = int(counts[lv])
    return out


def _out_of_canvas_faces(VT, F, FT, eps=1e-12):
    VT = np.asarray(VT, float)
    n = 0
    for fi in range(len(F)):
        ft = [int(x) for x in FT[fi]]
        if not ft:
            continue
        p = VT[ft]
        if np.any(p < -eps) or np.any(p > 1.0 + eps):
            n += 1
    return n


def semantic_audit(V, VT, F, FT, res=2048, area_tol=1e-12, zero_tol=1e-12, eps=1e-12,
                   flag_frac=0.25, aspect_levels=(100.0, 1000.0, 10000.0),
                   roundtrip=True, canvas=True, max_pairs=200000, risky_charts_limit=20):
    """一条命令给 UV 图集的语义档位（PASS/WARN/FAIL）与中文原因。

    汇总五道检查（全部复用既有共享实现，不另立判据）：
      whole_atlas_audit（硬非法）/ roundtrip_audit（落盘回读稳定）/ subthreshold_overlap_audit（休眠重叠）/
      needle_stats（针状面）/ [0,1] 越界。roundtrip=False 或 canvas=False 可关闭对应检查（legal_stable=None）。
    返回键由 uv_terms.API_KEYS['semantic_audit'] 登记：
      semantic_verdict, reasons, audit_legal, legal_stable, charts, faces, bad_charts,
      whole_pairs, cross_chart_pairs, degenerate_triangles, flipped_faces, canonical_flipped_faces,
      dormant_pairs, dormant_cross_chart, dormant_flagged, dormant_max_frac, dormant_truncated,
      rescalable_max_scale, needle_faces_aspect_gt_100/1000/10000, needle_uv_area_frac,
      needle_max_edge_px, collapsed_faces, out_of_canvas_faces, risky_charts, res, area_tol, flag_frac。
    """
    V = np.asarray(V, float); VT = np.asarray(VT, float)
    F = np.asarray(F, dtype=object); FT = np.asarray(FT, dtype=object)
    wa = LG.whole_atlas_audit(V, VT, F, FT, zero_tol=zero_tol, area_tol=area_tol, eps=eps,
                              include_pairs=True, max_pairs=max_pairs)
    within = wa.get('within', {})
    legal_stable = None
    if roundtrip:
        rt = LG.roundtrip_audit(V, VT, F, FT, zero_tol=zero_tol, area_tol=area_tol, eps=eps,
                                max_pairs=max_pairs, mem=wa)
        legal_stable = bool(rt['legal_stable'])
    dor = LG.subthreshold_overlap_audit(VT, F, FT, area_tol=area_tol, eps=eps,
                                        flag_frac=flag_frac, max_pairs=max_pairs)
    # 输出契约固定给 100/1000/10000 三档；自定义 aspect_levels 不能把这几个键抹掉
    # （否则 n1k 恒 0、WARN 永不触发，risky_charts 也跟着空）。
    _levels = tuple(sorted(set(float(x) for x in aspect_levels) | {100.0, 1000.0, 10000.0}))
    nd = needle_stats(VT, F, FT, res=res, aspect_levels=_levels)
    out_faces = _out_of_canvas_faces(VT, F, FT, eps=eps) if canvas else 0
    max_frac = float(dor['dormant_max_frac'])
    # 枚举被截断时样本 max_frac 只是下界，给出的倍率会系统性偏大（误导为可放大），宁可不给。
    rescale = (math.sqrt(1.0 / max_frac) if (max_frac > 0 and not dor['truncated']) else None)

    # 风险 chart 排行：flagged dormant 或 aspect>1000 针状面
    risky = []
    if dor['dormant_flagged'] or nd.get('needle_faces_aspect_gt_1000', 0) > 0:
        from uv import uv_injectivity as _inj
        groups = _inj.chart_groups_from_corners(F, FT, list(range(len(F))))
        f2c = {}
        for gi, fs in enumerate(groups):
            for fi in fs:
                f2c[int(fi)] = gi
        per = {}
        for d in dor['dormant_flagged_detail']:
            gi = int(d['chart_a'])
            e = per.setdefault(gi, dict(dormant_flagged=0, max_frac=0.0))
            e['dormant_flagged'] += 1
            if d['frac_of_tol'] > e['max_frac']:
                e['max_frac'] = float(d['frac_of_tol'])
        needle_by_chart = {}
        thr = 1000.0   # 与 canonical needle_faces_aspect_gt_1000 / WARN 阈值同口径
        for fi in range(len(F)):
            ft = [int(x) for x in FT[fi]]
            if len(ft) < 3:
                continue
            pts = VT[ft]
            x = pts[:, 0]; y = pts[:, 1]
            a2 = abs(float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y)))
            if a2 <= 0:
                continue
            dd = np.diff(np.vstack([pts, pts[0]]), axis=0)
            L = float(np.max(np.hypot(dd[:, 0], dd[:, 1])))
            if (L * L) / a2 > thr:
                gi = f2c.get(fi)
                if gi is not None:
                    needle_by_chart[gi] = needle_by_chart.get(gi, 0) + 1
        nkey = 'needle_faces_aspect_gt_1000'
        for gi in set(per) | set(needle_by_chart):
            e = per.get(gi, dict(dormant_flagged=0, max_frac=0.0))
            nf = needle_by_chart.get(gi, 0)
            if e['dormant_flagged'] or nf:
                risky.append(dict(chart=int(gi), dormant_flagged=int(e['dormant_flagged']),
                                  max_frac=round(e['max_frac'], 6),
                                  flip_scale=(round(math.sqrt(1.0 / e['max_frac']), 4) if e['max_frac'] > 0 else None),
                                  **{nkey: int(nf)}))
        risky.sort(key=lambda z: (-z['max_frac'], z['flip_scale'] or 0.0, -z.get(nkey, 0), z['chart']))
        risky = risky[:int(risky_charts_limit)]

    reasons = []
    if not wa['audit_legal']:
        reasons.append('硬非法：bad_charts=%d whole_pairs=%d cross_chart_pairs=%d（精确审计 audit_legal=False）'
                       % (wa['bad_charts'], wa['whole_pairs'], wa['cross_chart_pairs']))
    if roundtrip and not legal_stable:
        reasons.append('落盘回读不稳定：内存合法=%s 回读合法=%s（12 位小数舍入后翻成非法）'
                       % (wa['audit_legal'], rt['reload_legal']))
    if out_faces > 0:
        reasons.append('UV 越界：%d 个面角点超出 [0,1]（eps=%g）' % (out_faces, eps))
    if dor['truncated']:
        reasons.append('休眠重叠枚举截断（truncated）：休眠对只是下界（>=%d）' % dor['dormant_pairs'])
    if dor['dormant_pairs'] > 0:
        risk = (('不可再变换：均匀放大 %.3f× 就越过 area_tol' % rescale) if rescale else
                ('枚举截断：样本仅下界，无法给出安全倍率' if dor['truncated'] else ''))
        reasons.append('灰区/休眠重叠：%d 对（高危 %d 对 >%g×tol，跨 chart %d；最大 %.3f×tol）；%s'
                       % (dor['dormant_pairs'], dor['dormant_flagged'], flag_frac,
                          dor['dormant_cross_chart'], max_frac, risk))
    n100 = nd.get('needle_faces_aspect_gt_100', 0)
    n1k = nd.get('needle_faces_aspect_gt_1000', 0)
    n10k = nd.get('needle_faces_aspect_gt_10000', 0)
    if n1k > 0:
        reasons.append('针状面：aspect>1000 共 %d 个（>100 共 %d，>10000 共 %d；最长边 %.1f px；'
                       'aspect>100 的 UV 面积占比 %.3g）——上游退化三角'
                       % (n1k, n100, n10k, nd['needle_max_edge_px'], nd['needle_uv_area_frac']))

    fail = (not wa['audit_legal']) or (roundtrip and not legal_stable) or (out_faces > 0)
    warn = (dor['dormant_pairs'] > 0) or dor['truncated'] or (n1k > 0)
    verdict = 'FAIL' if fail else ('WARN' if warn else 'PASS')

    out = dict(
        semantic_verdict=verdict, reasons=reasons,
        audit_legal=bool(wa['audit_legal']), legal_stable=legal_stable,
        charts=int(wa['charts']), faces=int(wa['faces']),
        bad_charts=int(wa['bad_charts']), whole_pairs=int(wa['whole_pairs']),
        cross_chart_pairs=int(wa['cross_chart_pairs']),
        degenerate_triangles=int(within.get('degenerate_triangles', 0)),
        flipped_faces=int(within.get('flipped_faces', 0)),
        canonical_flipped_faces=int(within.get('canonical_flipped_faces', 0)),
        dormant_pairs=int(dor['dormant_pairs']),
        dormant_cross_chart=int(dor['dormant_cross_chart']),
        dormant_flagged=int(dor['dormant_flagged']),
        dormant_max_frac=max_frac, dormant_truncated=bool(dor['truncated']),
        rescalable_max_scale=(float(rescale) if rescale is not None else None),
        needle_faces_aspect_gt_100=int(nd.get('needle_faces_aspect_gt_100', 0)),
        needle_faces_aspect_gt_1000=int(nd.get('needle_faces_aspect_gt_1000', 0)),
        needle_faces_aspect_gt_10000=int(nd.get('needle_faces_aspect_gt_10000', 0)),
        needle_uv_area_frac=float(nd['needle_uv_area_frac']),
        needle_max_edge_px=float(nd['needle_max_edge_px']),
        collapsed_faces=int(nd['collapsed_faces']),
        out_of_canvas_faces=int(out_faces),
        risky_charts=risky, res=res, area_tol=float(area_tol), flag_frac=float(flag_frac),
    )
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description='UV 语义质量检测（PASS/WARN/FAIL + 原因）')
    ap.add_argument('obj')
    ap.add_argument('--res', type=int, default=2048, help='图集边长（只影响 px 读数，不影响合法性）')
    ap.add_argument('--json', default=None, help='写完整结果 JSON')
    ap.add_argument('--flag-frac', type=float, default=0.25)
    ap.add_argument('--area-tol', type=float, default=1e-12)
    ap.add_argument('--no-roundtrip', action='store_true', help='跳过落盘回读（快，但 legal_stable=None）')
    ap.add_argument('--no-canvas', action='store_true', help='跳过 [0,1] 越界检查')
    a = ap.parse_args(argv)
    V, VT, F, FT = core.load_obj(a.obj)
    r = semantic_audit(V, VT, F, FT, res=a.res, flag_frac=a.flag_frac, area_tol=a.area_tol,
                       roundtrip=not a.no_roundtrip, canvas=not a.no_canvas)
    print('UVSEM %-34s %-4s charts=%-4d faces=%-5d bad=%-2d whole=%-3d dormant=%-4d flagged=%-3d '
          'needles>1k=%-3d out=%-3d'
          % (_os.path.basename(a.obj), r['semantic_verdict'], r['charts'], r['faces'],
             r['bad_charts'], r['whole_pairs'], r['dormant_pairs'], r['dormant_flagged'],
             r['needle_faces_aspect_gt_1000'], r['out_of_canvas_faces']))
    for s in r['reasons']:
        print('  - ' + s)
    if a.json:
        with open(a.json, 'w', encoding='utf-8') as fh:
            json.dump(r, fh, ensure_ascii=False, indent=1)
        print('UVSEM json=%s' % a.json)
    return {'PASS': 0, 'FAIL': 1, 'WARN': 2}[r['semantic_verdict']]


if __name__ == '__main__':
    raise SystemExit(main())