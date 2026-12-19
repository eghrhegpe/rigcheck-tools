# -*- coding: utf-8 -*-
"""裙摆语义与驱动能力分离（纯逻辑）：先看几何有没有裙摆，再看骨架/权重能不能驱动。"""
from __future__ import annotations

SKIRT_KEYS = ("skirt", "裙", "petticoat", "tutu")


def is_skirt_geometry(name, materials=(), bone_names=()):
    hay = " ".join([str(name or "")] + [str(x) for x in (materials or ())] +
                   [str(x) for x in (bone_names or ())]).lower()
    return any(k in hay for k in SKIRT_KEYS)


def diagnose_skirt(mesh_infos, bone_names, hem_counts=None):
    """返回 {"status", "geometry_meshes", "skirt_bones", "hem_vertices", "reason"}。

    status:
      NOT_APPLICABLE  几何里确实没有裙摆
      UNSUPPORTED_RIG 存在裙摆几何，但没有专用裙骨（不能静默按 N/A 放过）
      ERROR           裙摆几何与裙骨都存在，却采不到任何裙顶点（绑定/采样失败）
      OK              可评估
    """
    geometry = []
    for item in mesh_infos or ():
        if isinstance(item, str):
            nm, mats, bones = item, (), ()
        else:
            nm = item.get("name", "")
            mats = item.get("materials", ()) or ()
            bones = item.get("bones", ()) or ()
        if is_skirt_geometry(nm, mats, bones):
            geometry.append(str(nm))
    geometry = sorted(set(geometry))
    skirt_bones = sorted(str(b) for b in (bone_names or ())
                         if "skirt" in str(b).lower() or "裙" in str(b))
    if not geometry:
        return {"status": "NOT_APPLICABLE", "geometry_meshes": [], "skirt_bones": skirt_bones,
                "hem_vertices": 0, "reason": "资产几何中未发现裙摆"}
    if not skirt_bones:
        return {"status": "UNSUPPORTED_RIG", "geometry_meshes": geometry, "skirt_bones": [],
                "hem_vertices": 0, "reason": "存在裙摆几何但缺少 SKIRT 专用骨，无法评估摆动/接缝"}
    total_hem = sum(int((hem_counts or {}).get(n, 0)) for n in geometry)
    if total_hem <= 0:
        return {"status": "ERROR", "geometry_meshes": geometry, "skirt_bones": skirt_bones,
                "hem_vertices": 0, "reason": "存在裙摆几何与裙骨，但未采到任何裙摆下缘顶点"}
    return {"status": "OK", "geometry_meshes": geometry, "skirt_bones": skirt_bones,
            "hem_vertices": total_hem, "reason": "可评估"}
