# -*- coding: utf-8 -*-
"""uv_local_rewrap.py — 缺陷区域局部重展编排（健康区域保留原 UV）。

流程（与 uv_island_retry.retry 同骨架，但 OBJ 级纯编排）：
  1. 抽出缺陷子网格（缺陷面引用的顶点）；
  2. xatlas 对子网格局部参数化；
  3. 按原缺陷区 UV 面积做密度匹配（均匀缩放，使新旧缺陷区 UV 面积比一致）；
  4. 健康面原样保留，只替换缺陷岛 UV。

边界：子网格退化 / xatlas 失败 → 该批缺陷面保留原 UV，决策里记 rewrapped=False。
"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

import numpy as np  # noqa: E402


def _uv_area(uv):
    du = uv[:, 1] - uv[:, 0]
    dv = uv[:, 2] - uv[:, 0]
    return 0.5 * np.abs(du[:, 0] * dv[:, 1] - du[:, 1] * dv[:, 0])


def rewrap_local(V, F, UV, defect_faces, engine="xatlas", density_match=True):
    """局部重展缺陷面。

    参数
    ----
    V, F : 顶点 / 三角面（0-based）
    UV   : (nf, 3, 2) 逐角点 UV
    defect_faces : 缺陷面序号清单（探针输出）
    engine : 局部展开器（当前仅 xatlas）
    density_match : 是否按原缺陷区 UV 面积做密度匹配缩放

    返回
    ----
    dict(UV (nf,3,2), decisions)
    """
    UV_new = UV.copy()
    decisions = dict(engine=engine, rewrapped_faces=[],
                     density_scale=None, failed=[])

    if not defect_faces:
        decisions["rewrapped_faces"] = []
        return dict(UV=UV_new, decisions=decisions)

    defect = np.asarray(defect_faces, int)
    used = np.unique(F[defect])
    remap = {v: i for i, v in enumerate(used)}
    Vsub = V[used]
    Fsub = np.array([[remap[v] for v in F[fi]] for fi in defect])

    try:
        import xatlas
        vmapping, indices, uvs = xatlas.parametrize(
            Vsub.astype(np.float32), Fsub.astype(np.uint32))
    except Exception as exc:  # noqa: BLE001
        decisions["failed"] = [int(x) for x in defect]
        decisions["error"] = str(exc)
        return dict(UV=UV_new, decisions=decisions)

    # 输出顶点 → 输入局部顶点；逐输入局部顶点取新 UV
    local_uv = np.zeros((len(Vsub), 2))
    for out_i, in_i in enumerate(vmapping):
        local_uv[in_i] = uvs[out_i]

    orig_area = float(_uv_area(UV[defect]).sum())
    new_area = float(_uv_area(local_uv[Fsub]).sum())
    scale = 1.0
    if density_match and new_area > 1e-18 and orig_area > 1e-18:
        scale = float(np.sqrt(orig_area / new_area))
    decisions["density_scale"] = scale

    # 密度匹配：绕图集中心缩放
    if density_match:
        center = local_uv.mean(axis=0)
        local_uv = (local_uv - center) * scale + center

    for li, fi in enumerate(defect):
        UV_new[fi] = local_uv[Fsub[li]]
    decisions["rewrapped_faces"] = [int(x) for x in defect]
    return dict(UV=UV_new, decisions=decisions)
