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


def _signed_area(uv):
    """逐面有符号 UV 面积（(m,3,2) → (m,)）；>0 表示与 3D 绕序同向。"""
    du = uv[:, 1] - uv[:, 0]
    dv = uv[:, 2] - uv[:, 0]
    return 0.5 * (du[:, 0] * dv[:, 1] - du[:, 1] * dv[:, 0])


def _orientation_regression(before, after, tol=1e-12):
    """候选 UV 是否让绕序变差：原正向面变非正，或负面积面数增加。"""
    ab = _signed_area(before)
    aa = _signed_area(after)
    if not np.isfinite(after).all():
        return True
    if ((ab > tol) & (aa <= tol)).any():
        return True
    return int((aa < -tol).sum()) > int((ab < -tol).sum())


def _defect_regression(V, F, UV_before, UV_after):
    """候选 UV 是否让缺陷探针读数变差（面积占比或缺陷面数上升）。"""
    try:
        from uv import uv_defect_probe as probe
    except Exception:  # pragma: no cover - 单文件直跑时的引导兜底
        import uv_defect_probe as probe
    before = probe.probe(V, F, UV_before)
    after = probe.probe(V, F, UV_after)
    worse = (after["defect_area_frac"] > before["defect_area_frac"] + 1e-9
             or len(after["defect_faces"]) > len(before["defect_faces"]))
    return worse, before, after


def rewrap_local(V, F, UV, defect_faces, engine="xatlas", density_match=True, validate=True):
    """局部重展缺陷面。

    参数
    ----
    V, F : 顶点 / 三角面（0-based）
    UV   : (nf, 3, 2) 逐角点 UV
    defect_faces : 缺陷面序号清单（探针输出）
    engine : 局部展开器（当前仅 xatlas）
    density_match : 是否按原缺陷区 UV 面积做密度匹配缩放
    validate : 双重守卫。xatlas 重排的缺陷子图集可能整体/部分镜像、密度失衡或
      制造新的重叠/畸变；若候选让原正向面变非正、负面积面数增加、出现非有限值，
      或缺陷探针的缺陷面积占比/缺陷面数上升，整批回退原 UV，
      decisions["rejected"]=True（宁可不修，不制造新缺陷）。

    返回
    ----
    dict(UV (nf,3,2), decisions)
    """
    UV_new = UV.copy()
    decisions = dict(engine=engine, rewrapped_faces=[],
                     density_scale=None, failed=[], rejected=False)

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
    if validate:
        if _orientation_regression(UV[defect], UV_new[defect]):
            decisions["rejected"] = True
            decisions["reject_reason"] = "orientation_regression"
            decisions["orig_neg_faces"] = int((_signed_area(UV[defect]) < -1e-12).sum())
            decisions["candidate_neg_faces"] = int((_signed_area(UV_new[defect]) < -1e-12).sum())
            return dict(UV=UV.copy(), decisions=decisions)
        worse, before, after = _defect_regression(V, F, UV, UV_new)
        if worse:
            decisions["rejected"] = True
            decisions["reject_reason"] = "defect_regression"
            decisions["defect_before"] = round(float(before["defect_area_frac"]), 6)
            decisions["defect_after"] = round(float(after["defect_area_frac"]), 6)
            decisions["defect_faces_before"] = len(before["defect_faces"])
            decisions["defect_faces_after"] = len(after["defect_faces"])
            return dict(UV=UV.copy(), decisions=decisions)
    decisions["rewrapped_faces"] = [int(x) for x in defect]
    return dict(UV=UV_new, decisions=decisions)
