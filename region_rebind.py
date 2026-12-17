# -*- coding: utf-8 -*-
"""region_rebind.py — 按肢体分区重绑整模权重（不依赖「件名白名单」）

    blender -b asset.blend --python region_rebind.py -- --out out.blend [--json r.json]
                                                         [--power 4] [--smooth 3] [--max-inf 4]

为什么：
  `weight_rebind --rebuild` 的 zone 白名单按**件名**给；单件全身网格落到 skin_shell/no_zone，
  再加 `arm_reach`（xspan < 0.40 × 身高即判“无臂”）会把臂骨整段剪掉（docs/1198 §八）。
  本脚本改用**原始主导骨**当区域标签：每个顶点只在自己肢体链内挑骨，跨肢体（手指→小腿）不可能串。

区域划分（按骨名 base）：
  shoulder/upper_arm/forearm/hand → arm.<side>；thigh/shin/foot/toe → leg.<side>；
  spine.000–.004、breast、hips/pelvis → spine；spine.005/.006、neck → head；其余 other（全骨兜底）
  每个区域额外放 1 根「桥骨」（arm→spine.003，leg→spine/hips，head→spine.004）保证接缝连续。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import bpy
from mathutils import Vector

ARM = {'shoulder', 'upper_arm', 'forearm', 'hand', 'thumb', 'f_index', 'f_middle', 'f_pinky', 'f_ring'}
LEG = {'thigh', 'shin', 'foot', 'toe'}
SPINE = {'spine', 'hips', 'pelvis', 'breast', 'chest'}
HEAD = {'neck', 'head'}


def base_side(name: str):
    core = name[4:] if name.startswith('DEF-') else name
    if '.' in core:
        b, s = core.rsplit('.', 1)
        if s in ('L', 'R'):
            return b, s
    return core, ''


def group_of(name: str) -> str:
    b, s = base_side(name)
    if b in ARM:
        return f'arm.{s}'
    if b in LEG:
        return f'leg.{s}'
    if b in HEAD:
        return 'head'
    if b.startswith('spine'):
        num = b.split('.')[-1] if b.startswith('spine.') else ''
        if num in ('005', '006'):
            return 'head'
        return 'spine'
    if b in SPINE:
        return 'spine'
    return 'other'


__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from core.weight import group_name_map  # noqa: E402
from core.geom import seg_dist  # noqa: E402  （唯一实现在 core/geom.py；原本地副本已删）


def dom_bone(ob, groups_by_index):
    out = []
    for v in ob.data.vertices:
        best, bestw = '', 0.0
        for g in v.groups:
            if g.weight > bestw:
                best, bestw = groups_by_index.get(g.group, ''), g.weight
        out.append(best)
    return out


def bridge_for(grp: str, bones):
    cand = []
    if grp.startswith('arm'):
        cand = ['DEF-spine.003', 'DEF-spine.002']
    elif grp.startswith('leg'):
        cand = ['DEF-spine', 'DEF-hips', 'DEF-pelvis']
    elif grp == 'head':
        cand = ['DEF-spine.004', 'DEF-spine.003']
    for c in cand:
        if c in bones:
            return c
    return None


def main() -> int:
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    kw = {}
    i = 0
    while i < len(argv):
        if argv[i].startswith('--'):
            kw[argv[i][2:].replace('-', '_')] = argv[i + 1] if i + 1 < len(argv) and not argv[i + 1].startswith('--') else True
            i += 2
        else:
            i += 1
    out = kw['out']
    power = float(kw.get('power', 4.0))
    smooth = int(kw.get('smooth', 3))
    max_inf = int(kw.get('max_inf', 4))
    seam_rings = int(kw.get('seam_rings', 0))
    seam_iters = int(kw.get('seam_iters', 0))
    max_dom = float(kw.get('max_dom_mm', 0.0)) / 1000.0  # 0 = 关闭距离闸
    k = int(kw.get('k', 3))
    json_out = kw.get('json')

    # 取 DEF 骨最多的骨架（文件里常同时存在 Metarig 与 RIG-xxx）
    arms = [o for o in bpy.data.objects if o.type == 'ARMATURE']
    arm = max(arms, key=lambda o: sum(1 for b in o.data.bones if b.name.startswith('DEF-')))
    bones = {b.name: (arm.matrix_world @ b.head_local, arm.matrix_world @ b.tail_local)
             for b in arm.data.bones if b.name.startswith('DEF-')}
    grp = {n: group_of(n) for n in bones}
    zones = {}
    for n, g in grp.items():
        zones.setdefault(g, []).append(n)
    for g in list(zones):
        br = bridge_for(g, bones)
        if br and br not in zones[g]:
            zones[g].append(br)
    zones['other'] = list(bones)

    # 骨架图：候选只给主导骨上下 2 跳内的 DEF 骨，防止整条肢体互串
    par = {b.name: (b.parent.name if b.parent else '') for b in arm.data.bones}
    kids = {}
    for n, p in par.items():
        kids.setdefault(p, []).append(n)

    def near(n, hops=2):
        seen = {n}
        front = [n]
        for _ in range(hops):
            nxt = []
            for x in front:
                for y in (kids.get(x, []) + ([par[x]] if par.get(x) else [])):
                    if y and y not in seen:
                        seen.add(y)
                        nxt.append(y)
            front = nxt
        return {x for x in seen if x in bones and grp[x] == grp.get(n)}

    report = {'verts': 0, 'zones': {g: len(v) for g, v in zones.items()}, 'parts': 0}
    # 只处理「有 DEF 权重的真实网格」，排除 WGT-* 辅助体与骨架控制壳
    cand = [o for o in bpy.data.objects if o.type == 'MESH'
            and len(o.data.vertices) > 500
            and any(g.name.startswith('DEF-') for g in o.vertex_groups)
            and not o.name.startswith('WGT-')]
    cand.sort(key=lambda o: -len(o.data.vertices))
    for ob in cand[:1]:
        mw = ob.matrix_world
        gi = group_name_map(ob)
        doms = dom_bone(ob, gi)
        # 先清空 DEF 组
        for g in list(ob.vertex_groups):
            if g.name.startswith('DEF-'):
                ob.vertex_groups.remove(g)
        vg = {}
        co = [mw @ v.co for v in ob.data.vertices]
        W = []
        fallback = 0
        for idx, p in enumerate(co):
            d0 = doms[idx]
            if d0 in bones and seg_dist(p, *bones[d0]) > max_dom:
                # 主导骨离得太远 => 标签不可信，改用全局最近骨
                d0 = min(bones, key=lambda n: seg_dist(p, *bones[n]))
                fallback += 1
            g = grp.get(d0, 'other')
            cand = near(d0) if d0 in bones else zones[g]
            cand = list(cand) or zones[g]
            ds = sorted(((seg_dist(p, *bones[n]), n) for n in cand), key=lambda t: t[0])[:k]
            ws = [(1.0 / (d + 1e-5) ** power, n) for d, n in ds]
            s = sum(w for w, _ in ws)
            W.append({n: w / s for w, n in ws})

        # 邻接平滑（只在同区域顶点间平均，避免跨区抹平）
        adj = [[] for _ in co]
        for e in ob.data.edges:
            a, b = e.vertices
            adj[a].append(b)
            adj[b].append(a)
        for _ in range(smooth):
            NW = []
            for vI, wv in enumerate(W):
                nb = [u for u in adj[vI] if grp.get(doms[u], 'other') == grp.get(doms[vI], 'other')]
                if not nb:
                    NW.append(dict(wv))
                    continue
                acc = {}
                for u in nb:
                    for n2, w2 in W[u].items():
                        acc[n2] = acc.get(n2, 0.0) + w2
                for n2 in acc:
                    acc[n2] /= len(nb)
                mixw = {}
                for n2 in set(acc) | set(wv):
                    mixw[n2] = 0.5 * wv.get(n2, 0.0) + 0.5 * acc.get(n2, 0.0)
                NW.append(mixw)
            W = NW

        # 接缝带二次平滑：只对跨区边两侧 rings 环内顶点加大平滑，不动全局
        if seam_rings > 0 and seam_iters > 0:
            seam, band = set(), set()
            for e in ob.data.edges:
                a, b = e.vertices
                if (co[a] - co[b]).length < 1e-3:      # 退化边不算接缝
                    continue
                if grp.get(doms[a], 'other') != grp.get(doms[b], 'other'):
                    seam.add(a); seam.add(b)
            band = set(seam); front = list(seam)
            for _ in range(seam_rings):
                nxt = []
                for x in front:
                    for y in adj[x]:
                        if y not in band:
                            band.add(y); nxt.append(y)
                front = nxt
            for _ in range(seam_iters):
                NW = []
                for vI, wv in enumerate(W):
                    nb = adj[vI] if vI in band else []
                    if not nb:
                        NW.append(dict(wv)); continue
                    acc = {}
                    for u in nb:
                        for n2, w2 in W[u].items():
                            acc[n2] = acc.get(n2, 0.0) + w2
                    for n2 in acc:
                        acc[n2] /= len(nb)
                    NW.append({n2: 0.5 * wv.get(n2, 0.0) + 0.5 * acc.get(n2, 0.0)
                               for n2 in set(acc) | set(wv)})
                W = NW
            report['seam_band'] = len(band)

        for vI, wv in enumerate(W):
            top = sorted(wv.items(), key=lambda t: -t[1])[:max_inf]
            s = sum(w for _, w in top) or 1.0
            for n2, w2 in top:
                g2 = vg.get(n2) or ob.vertex_groups.get(n2) or ob.vertex_groups.new(name=n2)
                vg[n2] = g2
                g2.add([vI], w2 / s, 'REPLACE')
        report['verts'] += len(co)
        report['fallback_verts'] = report.get('fallback_verts', 0) + fallback
        report['parts'] += 1

    # 汇总骨质量
    mass = {}
    for ob in bpy.data.objects:
        if ob.type != 'MESH':
            continue
        gi = group_name_map(ob)
        for v in ob.data.vertices:
            for g in v.groups:
                if g.weight > 0:
                    mass[gi[g.group]] = mass.get(gi[g.group], 0.0) + g.weight
    report['bones_weighted'] = len(mass)
    report['mass'] = {k2: round(v2, 1) for k2, v2 in sorted(mass.items())}
    if json_out:
        Path(json_out).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    print('REGION parts=%d verts=%d bones=%d' % (report['parts'], report['verts'], report['bones_weighted']))
    bpy.ops.wm.save_as_mainfile(filepath=out)
    return 0


if __name__ == '__main__':
    sys.exit(main() or 0)
