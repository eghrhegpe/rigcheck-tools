"""几何原语单一实现。seg_dist / nearest_bone / bone_A0 全仓唯一来源。

约定：所有坐标必须由调用方转成世界坐标后传入；本模块不做 object 变换。
"""
import math


def seg_dist(p, a, b):
    """点到**骨线段**的距离（全仓唯一实现；单位跟随输入，米 / mm 都行）。

    `p` 为 3 维 → 返回 float；`p` 为 N×3 → 返回长度 N 的数组。
    退化骨（a==b）按点距算，不除零。float64 与 `rigcheck_util` 旧实现逐位一致
    （阈值都按它标定过，换算法等于换所有阈值）。
    """
    import numpy as _np
    pp = _np.asarray(p, dtype=_np.float64)
    aa = _np.asarray(a, dtype=_np.float64)
    bb = _np.asarray(b, dtype=_np.float64)
    d = bb - aa
    L2 = float(d @ d)
    single = pp.ndim == 1
    if single:
        pp = pp.reshape(1, 3)
    if L2 < 1e-18:
        out = _np.linalg.norm(pp - aa, axis=1)
    else:
        t = _np.clip(((pp - aa) @ d) / L2, 0.0, 1.0)
        out = _np.linalg.norm(pp - aa - t[:, None] * d, axis=1)
    return float(out[0]) if single else out


def nearest_bone(p, segs):
    """segs: {name: (head, tail)}；返回 (bone_name, dist)。"""
    best, bn = float("inf"), None
    for name, (h, t) in segs.items():
        d = seg_dist(p, h, t)
        if d < best:
            best, bn = d, name
    return bn, best


def bone_A0(co, head, tail, rad=0.40, tmin=0.15):
    """骨段可用性 A0：0.40L 圆柱内顶点数。正确绑定的骨必然贴网格走，收紧即空即为悬空骨。"""
    L = (tail - head).length
    if L < 1e-9:
        return 0
    u = (tail - head) / L
    n = 0
    for c in co:
        d = c - head
        t = max(0.0, min(L, d.dot(u)))
        if t / L < tmin:
            continue
        if (d - u * t).length <= rad * L:
            n += 1
    return n


def bone_available(co, head, tail, a0_min=50, ratio_max=0.30):
    """A0 判据 + 最近顶点/骨长 比值双条件。返回 dict 供门禁与报告共用。"""
    L = (tail - head).length or 1e-9
    a0 = bone_A0(co, head, tail)
    near = min((seg_dist(c, head, tail) for c in co), default=float("inf"))
    ok = (a0 >= a0_min) and (near / L <= ratio_max)
    return dict(a0=a0, near=near, ratio=near / L, L=L, ok=ok)


def sole_z(vs, foot_ids, sign, lateral=(0.0, 1.0, 0.0)):
    """支撑脚掌最低点（世界坐标 z）。只取中心在侧向轴 sign 侧的脚区顶点。

    `vs` 必须是**当前帧**的世界坐标（调用方先 evald）；`sign` 来自实测侧向
    （旧资产 L 在 y=+0.075；换朝向资产由调用方传 lateral=FWD×Z）。空集仍抛 ValueError。
    """
    lx, ly = float(lateral[0]), float(lateral[1])
    lz = float(lateral[2]) if len(lateral) > 2 else 0.0
    return min(vs[i].z for i in foot_ids
               if (vs[i].x * lx + vs[i].y * ly + vs[i].z * lz) * sign > 0)


def smoothstep(x):
    """三次 Hermite 平滑：x 先夹到 [0,1]，返回 3x²−2x³（S 曲线，两端导数为 0）。"""
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


def smoothstep_array(t):
    """numpy 数组版 smoothstep：输入先夹到 [0,1]，返回 3t²−2t³。

    `clav_yoke / torso_field / wgeo` 曾各自手写数组版；标量单参场景仍用 `smoothstep`。
    """
    import numpy as np
    t = np.clip(np.asarray(t, dtype=float), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def smoothstep_range(a, b, x):
    """数组版区间 smoothstep：把 x 从 [a,b] 映射到 [0,1] 后做三次平滑。"""
    import numpy as np
    a, b = float(a), float(b)
    t = np.clip((np.asarray(x, dtype=float) - a) / max(b - a, 1e-9), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def longest_run(dev, ceiling):
    """`dev` 里连续满足 `dev > ceiling` 的最长游程长度（0 表示没有超限点）。"""
    best = cur = 0
    for over in dev > ceiling:
        cur = cur + 1 if over else 0
        best = max(best, cur)
    return best


def edge_scale_mm(verts, faces):
    """去重边的中位/平均长度（mm）。`verts` 0-based，`faces` 顶点号 1-based。

    越界或 0 号顶点跳过的旧口径与 si_cluster / si_split 原实现一致；
    无有效边时返回 `(None, None)`。
    """
    seen, lens = set(), []
    for fc in faces:
        n = len(fc)
        for i in range(n):
            a, b = fc[i], fc[(i + 1) % n]
            if not (0 < a <= len(verts) and 0 < b <= len(verts)):
                continue
            k = (a, b) if a < b else (b, a)
            if k in seen:
                continue
            seen.add(k)
            lens.append(math.dist(verts[a - 1], verts[b - 1]))
    if not lens:
        return None, None
    lens.sort()
    return 1000.0 * lens[len(lens) // 2], 1000.0 * sum(lens) / len(lens)

def build_kdtree(points):
    """按顺序插入点并 balance，返回 mathutils.kdtree.KDTree（索引 = 输入序号）。

    收敛全仓手写 `KDTree(n); for i,p in enumerate(pts): insert(p,i); balance()`；
    点的类型与逐点转换方式由调用方决定（保持既有 Vector/tuple/ndarray 输入口径）。
    """
    from mathutils.kdtree import KDTree
    pts = list(points)
    kd = KDTree(len(pts))
    for i, p in enumerate(pts):
        kd.insert(p, i)
    kd.balance()
    return kd

