"""给"零权重顶点"补最近的骨：rest 姿态下它们不显形，一摆件就掉队（莲脚底 3451 点留在原地）。

判据与做法：
  · 零权重 = 全部 vertex_group 权重和 <= 1e-5
  · 只允许挂到 DEF-* / Head 这几根真骨，按"到骨段（head→tail）的距离"取最近，整点 1.0
  · 不做平滑：这些点本来就是孤块（鞋底、腰饰内侧），平滑会把邻居的梯度带进来制造新台阶
  · 报 max_dist：若有顶点离所有骨都 >4cm，说明它不属于任何肢体（比如漂浮装饰），要么单独建骨要么删

用法：
  blender -b --factory-startup <in.blend> -P zero_bind.py -- <out.blend>
"""
import sys

import bpy
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
dst = argv[0] if argv else ""

arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
bones = [b for b in arm.data.bones if b.name.startswith("DEF-") or b.name == "Head"]
segs = [(b.name, np.array(b.head_local), np.array(b.tail_local)) for b in bones]

# 收集全部 mesh 顶点（世界坐标）与零权重点
P, OB, IDX = [], [], []
for ob in bpy.data.objects:
    if ob.type != "MESH" or not ob.vertex_groups:
        continue
    mw = np.array(ob.matrix_world)
    for v in ob.data.vertices:
        P.append((mw @ np.append(np.array(v.co), 1.0))[:3])
        OB.append(ob)
        IDX.append(v.index)
P = np.array(P)


def seg_dist(q, a, b):
    ab = b - a
    t = np.clip(((q - a) @ ab) / (ab @ ab + 1e-12), 0.0, 1.0)
    return np.linalg.norm(q - (a + t[:, None] * ab), axis=1)


# 一次算完所有骨的距离矩阵（54149 × 19，够小）
D = np.stack([seg_dist(P, a, b) for _, a, b in segs], axis=1)
best = D.argmin(axis=1)
bestd = D.min(axis=1)

empty = np.array([sum(g.weight for g in v.groups) <= 1e-5
                  for v in [vv for ob in set(OB) for vv in ob.data.vertices]]) if False else None

# 重新按对象求零权重掩码（保持与 P 同序）
mask = np.zeros(len(P), dtype=bool)
k = 0
for ob in bpy.data.objects:
    if ob.type != "MESH" or not ob.vertex_groups:
        continue
    for v in ob.data.vertices:
        mask[k] = sum(g.weight for g in v.groups) <= 1e-5
        k += 1

targets = np.where(mask)[0]
report = {}
for i in targets:
    name = segs[best[i]][0]
    report[name] = report.get(name, 0) + 1

def _ss(t):
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


# 腰区（0.45–0.75H）单独走躯干分带，别用最近骨：
# 这块是裙内衬/腰饰内侧，最近骨在 spine 与 thigh 之间跳，刚性 1.0 → hipflex 40° 撕 1.97×。
# 用与裙一致的口径（hips 到 0.58、spine 从 0.66 起，中间 smoothstep），跟邻居的梯度对齐。
TORSO_Z = (0.45, 0.75)

# 建缺失的顶点组并写入
cache = {}
def _vg(ob, nm):
    vg = cache.get((ob.name, nm)) or ob.vertex_groups.get(nm) or ob.vertex_groups.new(name=nm)
    cache[(ob.name, nm)] = vg
    return vg


torso_pts = 0
for i in targets:
    ob = OB[i]
    z = float(P[i][2])
    if TORSO_Z[0] <= z <= TORSO_Z[1]:
        s2 = _ss((z - 0.58) / 0.08)
        _vg(ob, "DEF-hips").add([IDX[i]], 1.0 - s2, "REPLACE")
        if s2 > 1e-4:
            _vg(ob, "DEF-spine").add([IDX[i]], s2, "REPLACE")
        torso_pts += 1
        continue
    name = segs[best[i]][0]
    _vg(ob, name).add([IDX[i]], 1.0, "REPLACE")
bpy.context.view_layer.update()

print("ZB empty=%d assigned=%d torso_band=%d" % (len(targets), len(targets), torso_pts))
print("ZB per_bone=" + ";".join("%s:%d" % (k2, v2) for k2, v2 in sorted(report.items(), key=lambda t: -t[1])))
print("ZB max_dist=%.4f p99=%.4f" % (bestd[targets].max(), np.percentile(bestd[targets], 99)))
far = targets[bestd[targets] > 0.04]
if len(far):
    print("ZB far_pts=%d sample=%s" % (len(far), ["%.3f,%.3f,%.3f" % tuple(P[i]) for i in far[:3]]))

if dst:
    bpy.ops.wm.save_as_mainfile(filepath=dst)
    print("ZB SAVED " + dst)
