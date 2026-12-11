"""joint_band：沿关节轴加宽「上段骨 ↔ 下段骨」的过渡带（膝/髋/肘通用）。

为什么按轴向而不是按 z：膝是竖直的，肘/髋不是——肘的关节轴沿手臂（Y 向），
用 z 带会横切整条手臂。这里统一用 `d = (p − joint)·u`，u 是上段骨指向下段骨的轴。

原理：LBS 里过渡带越窄，折角内侧越容易塌成一条线；加宽是拿"更长的曲面过渡"换"更小的局部剪切"。
两端必须和外面未动的区域连续（外面是上段 1.0 / 下段 0.0），所以带的两端权重要刚好跑到 0/1。
方向写反过一次（下端给成上段 1.0）→ 与外部 shin 1.0 直接撕到 16×。

用法：blender -b --factory-startup -P joint_band.py -- <in.blend> <out.blend> \
        --upper DEF-thigh.L --lower DEF-shin.L --w 0.08
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # blender 的 sys.path 不含脚本目录

from core.geom import smoothstep as ss  # 唯一实现（core/geom.py）

import bpy
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
SRC, OUT = argv[0], argv[1]


def opt(name, default):
    return type(default)(argv[argv.index(name) + 1]) if name in argv else default


UPPER, LOWER, W = opt("--upper", ""), opt("--lower", ""), opt("--w", 0.08)
EXCL = [x for x in opt("--exclude-parts", "").split(",") if x.strip()]
DOM_ONLY = opt("--dom-only", 0)
MINLAT = opt("--min-lat", 0.0)     # 硬排除：距中线小于该值完全不动（会造成新的硬切）
LATRAMP = [float(x) for x in opt("--lat-ramp", "").split(",") if x.strip()]
                                   # 软过渡：|y| 从 y0 到 y1 逐级放开给大腿（裆部留给 hips）          # 1 = 只动「主导骨就是这两根」的顶点
PZ = {}
if EXCL:
    _pa = bpy.data.objects

if not (UPPER and LOWER):
    print("需要 --upper / --lower", file=sys.stderr)
    raise SystemExit(2)   # rc=1 会被 run.py 当"软失败"放过（R19-F4）

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda a: len(a.data.bones))
ms = [o for o in bpy.data.objects if o.type == 'MESH'
      and (o.parent == arm or any(m.type == 'ARMATURE' and m.object == arm for m in o.modifiers))]
mesh = max(ms, key=lambda m: len(m.data.vertices))
me = mesh.data
mz = mesh.matrix_world
gi = {g.name: g.index for g in mesh.vertex_groups}
iu, il = gi[UPPER], gi[LOWER]
co = np.array([(mz @ v.co)[:] for v in me.vertices], dtype=np.float64)

_part = np.zeros(len(me.vertices), dtype=np.int64)
if me.attributes.get("part") is not None:
    me.attributes["part"].data.foreach_get("value", _part)
EXCLSET = set(int(x) for x in EXCL)
_dom = np.full(len(me.vertices), -1, dtype=np.int64)
for _v in me.vertices:
    if _v.groups:
        _dom[_v.index] = max(_v.groups, key=lambda g: g.weight).group

bu, bl = arm.data.bones[UPPER], arm.data.bones[LOWER]
joint = np.array(bl.head_local[:], dtype=np.float64)
# 轴必须"从上段指向下段"，不能用上段骨自己的朝向：
# 大腿骨朝下、髋骨朝上，用骨朝向会在髋上把 0/1 反过来（实测撕到 27×）。
axis = np.array(bl.head_local[:], dtype=np.float64) - np.array(bu.head_local[:], dtype=np.float64)
axis /= (np.linalg.norm(axis) + 1e-12)


def seg_dist(P, h, t):
    d = t - h
    dl = np.linalg.norm(d) + 1e-12
    proj = np.clip((P - h) @ (d / dl), 0.0, dl)
    return np.linalg.norm(P - (h + proj[:, None] * (d / dl)), axis=1)




d = (co - joint) @ axis
key = np.round(co / 5e-4).astype(np.int64)
clusters = {}
for i in range(len(me.vertices)):
    clusters.setdefault(tuple(key[i]), []).append(i)

picked = verts = 0
for _, ids in clusters.items():
    dv = float(d[ids].mean())
    if not (-W <= dv <= W):
        continue
    share = np.mean([sum(g.weight for g in me.vertices[i].groups if g.group in (iu, il)) for i in ids])
    if share < 0.5:
        continue
    if EXCLSET and any(int(_part[i]) in EXCLSET for i in ids):
        continue                          # 排掉裙/荷叶边这类不能跟腿走的件
    if DOM_ONLY and not all(_dom[i] in (iu, il) for i in ids):
        continue                          # 只动主导骨就是这两根的点，避免把外套/腰饰拖走
    # 侧别：离"这根下段骨"比离对侧同名骨更近才动。髋带不筛侧会两边通吃
    # （L 段给左腿、R 段再盖右腿），实测把左腰点写成 thigh.R 0.89 → 撕 13×。
    if MINLAT > 0:
        mid = np.abs(co[ids, 1])                  # 本资产左右沿 Y，中线 y=0
        if (mid < MINLAT).any():
            continue
    if LOWER.endswith((".L", ".R")):
        other = LOWER[:-1] + ("R" if LOWER.endswith(".L") else "L")
        if other in arm.data.bones:
            ob = arm.data.bones[other]
            d_here = seg_dist(co[ids], np.array(bl.head_local[:]), np.array(bl.tail_local[:]))
            d_other = seg_dist(co[ids], np.array(ob.head_local[:]), np.array(ob.tail_local[:]))
            if (d_here > d_other).any():
                continue
    a = ss((dv + W) / max(2 * W, 1e-9))          # 0=上段侧, 1=下段侧
    if LATRAMP:
        lat = float(np.mean(np.abs(co[ids, 1])))
        a *= ss((lat - LATRAMP[0]) / max(LATRAMP[1] - LATRAMP[0], 1e-9))
    picked += 1
    for vi in ids:
        other = sum(g.weight for g in me.vertices[vi].groups
                    if g.group not in (iu, il) and g.weight > 1e-6)
        s = max(1.0 - other, 0.0)
        mesh.vertex_groups[UPPER].add([vi], s * (1.0 - a), 'REPLACE')
        mesh.vertex_groups[LOWER].add([vi], s * a, 'REPLACE')
        verts += 1

bad = sum(1 for v in me.vertices if abs(sum(g.weight for g in v.groups) - 1.0) > 1e-3)
print("JOINTBAND " + json.dumps(dict(upper=UPPER, lower=LOWER, w=W, clusters=picked,
                                    verts=verts, wsum_off_1=bad)))
bpy.ops.wm.save_as_mainfile(filepath=OUT)
