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

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

import numpy as np  # noqa: E402
from core import uv_geom  # noqa: E402


# 单源：uv_geom（面积公式唯一实现）
_uv_area = uv_geom.abs_area2
_signed_area = uv_geom.signed_area2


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
        from tools.uv import uv_defect_probe as probe
    except Exception:  # pragma: no cover - 单文件直跑时的引导兜底
        import uv_defect_probe as probe
    before = probe.probe(V, F, UV_before)
    after = probe.probe(V, F, UV_after)
    worse = (after["defect_area_frac"] > before["defect_area_frac"] + 1e-9
             or len(after["defect_faces"]) > len(before["defect_faces"]))
    return worse, before, after


_REWRAP_KEYS = ("engine", "density_match", "validate")
_REWRAP_DEFAULTS = {"engine": "xatlas", "density_match": True, "validate": True}
_CHECKED_KEYS = ("engine", "density_match")
_CHECKED_DEFAULTS = {"engine": "xatlas", "density_match": True}


def _resolve_options(keys, legacy, opts, defaults):
    """兼容旧位置参数并把可选参数收口到关键字，未知关键字显式报错。"""
    if len(legacy) > len(keys):
        raise TypeError(f"too many positional options (expected at most {len(keys)})")
    cfg = dict(defaults)
    for k, v in zip(keys, legacy):
        cfg[k] = v
    for k, v in opts.items():
        if k not in keys:
            raise TypeError(f"unknown option: {k}")
        if k in keys[:len(legacy)]:
            raise TypeError(f"multiple values for option: {k}")
        cfg[k] = v
    return cfg


def _xatlas_corner_uv(V, F, defect):
    """对缺陷子网格跑 xatlas 并校验输出数组，返回 (uvs, indices, corner_uv)。"""
    used = np.unique(F[defect])
    remap = {v: i for i, v in enumerate(used)}
    Vsub = V[used]
    Fsub = np.array([[remap[v] for v in F[fi]] for fi in defect])
    import xatlas
    vmapping, indices, uvs = xatlas.parametrize(
        Vsub.astype(np.float32), Fsub.astype(np.uint32))
    vmapping = np.asarray(vmapping)
    indices = np.asarray(indices)
    uvs = np.asarray(uvs, dtype=float)
    if (uvs.ndim != 2 or uvs.shape[1] != 2 or vmapping.shape != (len(uvs),)
            or vmapping.dtype.kind not in "iu" or indices.shape != Fsub.shape
            or indices.dtype.kind not in "iu"):
        raise ValueError("xatlas returned invalid corner index or UV array shapes")
    if np.any(indices < 0) or np.any(indices >= len(uvs)):
        raise ValueError("xatlas corner indices out of range")
    if not np.array_equal(vmapping[indices], Fsub):
        raise ValueError("xatlas output corners do not match input faces")
    # 一处 3D 顶点可能对应多个 UV；按输出三角的面角取坐标，不用 vmapping 逆写。
    corner_uv = uvs[indices]
    if not np.isfinite(corner_uv).all():
        raise ValueError("xatlas output corner UVs must be finite")
    return uvs, indices, corner_uv


def _validate_candidate(mesh, UV, UV_new, defect, decisions):
    """执行保向与缺陷探针双重守卫；拒绝时写入拒绝原因并返回 True。"""
    V, F = mesh
    if _orientation_regression(UV[defect], UV_new[defect]):
        decisions["rejected"] = True
        decisions["reject_reason"] = "orientation_regression"
        decisions["orig_neg_faces"] = int((_signed_area(UV[defect]) < -1e-12).sum())
        decisions["candidate_neg_faces"] = int((_signed_area(UV_new[defect]) < -1e-12).sum())
        return True
    worse, before, after = _defect_regression(V, F, UV, UV_new)
    if worse:
        decisions["rejected"] = True
        decisions["reject_reason"] = "defect_regression"
        decisions["defect_before"] = round(float(before["defect_area_frac"]), 6)
        decisions["defect_after"] = round(float(after["defect_area_frac"]), 6)
        decisions["defect_faces_before"] = len(before["defect_faces"])
        decisions["defect_faces_after"] = len(after["defect_faces"])
        return True
    return False


def rewrap_local(V, F, UV, defect_faces, *legacy, **opts):
    """局部重展缺陷面。

    V, F : 顶点 / 三角面（0-based）；UV : (nf, 3, 2) 逐角点 UV；
    defect_faces : 缺陷面序号清单（探针输出）。
    可选关键字：engine（当前仅 xatlas）、density_match（按原面积做密度匹配）、
    validate（保向 + 缺陷探针双重守卫，宁可不修不制造新缺陷）。
    返回 dict(UV (nf,3,2), decisions)。
    """
    cfg = _resolve_options(_REWRAP_KEYS, legacy, opts, _REWRAP_DEFAULTS)
    UV_new = UV.copy()
    decisions = dict(engine=cfg["engine"], rewrapped_faces=[],
                     density_scale=None, failed=[], rejected=False)
    if not defect_faces:
        decisions["rewrapped_faces"] = []
        return dict(UV=UV_new, decisions=decisions)

    defect = np.asarray(defect_faces, int)
    try:
        uvs, indices, corner_uv = _xatlas_corner_uv(V, F, defect)
    except Exception as exc:  # noqa: BLE001
        decisions["failed"] = [int(x) for x in defect]
        decisions["error"] = str(exc)
        return dict(UV=UV_new, decisions=decisions)

    orig_area = float(_uv_area(UV[defect]).sum())
    new_area = float(_uv_area(corner_uv).sum())
    scale = 1.0
    if cfg["density_match"] and new_area > 1e-18 and orig_area > 1e-18:
        scale = float(np.sqrt(orig_area / new_area))
    decisions["density_scale"] = scale
    # 以被引用的输出顶点（含切缝副本）为中心，按面角保留展开后的 UV。
    if cfg["density_match"]:
        center = uvs[np.unique(indices)].mean(axis=0)
        corner_uv = (corner_uv - center) * scale + center
    UV_new[defect] = corner_uv
    if cfg["validate"]:
        if _validate_candidate((V, F), UV, UV_new, defect, decisions):
            return dict(UV=UV.copy(), decisions=decisions)
    decisions["rewrapped_faces"] = [int(x) for x in defect]
    return dict(UV=UV_new, decisions=decisions)


def _checked_inputs(V, VT, F, FT, chosen):
    V, VT = np.asarray(V, float), np.asarray(VT, float)
    F, FT, chosen = np.asarray(F), np.asarray(FT), np.asarray(chosen)
    if (V.ndim != 2 or V.shape[1] != 3 or VT.ndim != 2 or VT.shape[1] != 2
            or not np.isfinite(V).all() or not np.isfinite(VT).all()):
        raise ValueError("V and VT must be finite XYZ and UV arrays")
    if F.ndim != 2 or F.shape[1] != 3 or FT.shape != F.shape:
        raise ValueError("F and FT must be matching triangle arrays")
    for name, ix, count in (("F", F, len(V)), ("FT", FT, len(VT))):
        if ix.dtype.kind not in "iu" or np.any(ix < 0) or np.any(ix >= count):
            raise ValueError(f"{name} must contain valid zero-based integer indices")
    if (chosen.ndim != 1 or (chosen.size and chosen.dtype.kind not in "iu")
            or np.any(chosen < 0) or np.any(chosen >= len(F))):
        raise ValueError("defect_faces must contain valid zero-based face indices")
    return V, VT, F, FT, chosen


def _whole_atlas_gate(data, report):
    """总图集合法性守卫；失败或非法时写入拒绝状态并返回 False。"""
    V, VT, F, trial_ft, new_uv = data
    from core.uv_legalize import whole_atlas_audit
    try:
        with np.errstate(over="raise", invalid="raise"):
            audit = whole_atlas_audit(V, np.vstack((VT, new_uv)), F, trial_ft, include_pairs=False)
    except FloatingPointError:
        report.update(rejected=True, reject_reason="whole_atlas_unverified", rewrapped_faces=[])
        return False
    report["whole_atlas_audit"] = audit
    if not audit["audit_legal"]:
        report.update(rejected=True, reject_reason="whole_atlas_illegal", rewrapped_faces=[])
        return False
    return True


def rewrap_local_checked(V, VT, F, FT, defect_faces, *legacy, **opts):
    """Opt in to exact whole-atlas UV geometry checks before using a local candidate.

    F and FT are matching (face, 3) integer arrays, with zero-based indices.
    Invalid input raises ValueError. This is a strict final check, not a
    comparison against the original atlas: an existing defect can also cause
    rejection. The audit reconstructs the patch indices from its corner UVs;
    it does not certify exact xatlas seam IDs, textures or [0, 1] placement.
    """
    cfg = _resolve_options(_CHECKED_KEYS, legacy, opts, _CHECKED_DEFAULTS)
    V, VT, F, FT, chosen = _checked_inputs(V, VT, F, FT, defect_faces)
    original = VT[FT]
    trial = rewrap_local(V, F, original, np.unique(chosen).tolist(),
                         engine=cfg["engine"], density_match=cfg["density_match"])
    report = trial["decisions"]
    changed_faces = report["rewrapped_faces"]
    if not changed_faces:
        return trial

    # Keep the original corner IDs outside the edited patch (and for unchanged
    # corners within it). Append IDs only for new per-corner UVs.
    local_uv = trial["UV"][changed_faces]
    changed = (local_uv != original[changed_faces]).any(axis=-1)
    new_uv, inverse = np.unique(local_uv[changed], axis=0, return_inverse=True)
    trial_ft = FT.astype(np.intp, copy=True)
    patch_ft = trial_ft[changed_faces]
    patch_ft[changed] = len(VT) + inverse
    trial_ft[changed_faces] = patch_ft
    if not _whole_atlas_gate((V, VT, F, trial_ft, new_uv), report):
        return dict(UV=original, decisions=report)
    return trial
