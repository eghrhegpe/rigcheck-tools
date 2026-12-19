# -*- coding: utf-8 -*-
"""边级诊断的唯一分类实现。

为什么单独抽：obj_three（three.json 的缺陷边）与 suspect_render（服务端四张边级图）
各写过一遍「焊后边计数 + 短边过滤 + 绕向判定」。三角网格上计数碰巧一致，四边形上
一份按多边形环、一份先三角化，边集合就会分叉。这里只做**已焊后三角面**的分类，
两个消费方各自负责把面/坐标转成 0-based 三角面。
"""
# path bootstrap: repo root + script dir (moved into diagnostics/probes)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
from collections import defaultdict

MIN_EDGE_M = 0.0005   # 0.5mm：更短的边投影后就是噪点，不画


def classify_tris(tris, coords, min_m=MIN_EDGE_M):
    """三角面边分类。

    tris:   [(a,b,c), ...]，0-based 顶点号
    coords: 可按 [i] 取 (x,y,z) 的序列（list/numpy 均可）
    返回:   {'bnd': [(u,v)], 'nm': [(u,v)], 'flip': [(u,v)]}，边端点为 0-based
    """
    acc = defaultdict(lambda: [0, 0])
    for tri in tris:
        a, b, c = (int(tri[0]), int(tri[1]), int(tri[2]))
        for u, v in ((a, b), (b, c), (c, a)):
            key = (u, v) if u < v else (v, u)
            acc[key][0] += 1
            acc[key][1] += 1 if u < v else -1
    out = {"bnd": [], "nm": [], "flip": []}
    for (u, v), (n, s) in acc.items():
        ax, ay, az = (float(coords[u][0]), float(coords[u][1]), float(coords[u][2]))
        bx, by, bz = (float(coords[v][0]), float(coords[v][1]), float(coords[v][2]))
        if ((ax - bx) ** 2 + (ay - by) ** 2 + (az - bz) ** 2) ** 0.5 < min_m:
            continue
        if n == 1:
            out["bnd"].append((u, v))
        elif n >= 3:
            out["nm"].append((u, v))
        elif n == 2 and abs(s) == 2:
            out["flip"].append((u, v))
    return out


def triangulate(faces):
    """把多边形面（1-based 或 0-based 均可，保持输入索引空间）扇形三角化。"""
    out = []
    for f in faces:
        if len(f) < 3:
            continue
        for k in range(1, len(f) - 1):
            out.append((f[0], f[k], f[k + 1]))
    return out
