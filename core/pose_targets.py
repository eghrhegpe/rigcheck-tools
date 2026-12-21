# -*- coding: utf-8 -*-
"""pose_targets.py — 把 G6 逐件最坏边（Blender 局部顶点/三角索引）映射为 pose_localization_v1.target。

身份口径分两层，禁止混用：
  mesh_source_hash        单个网格的几何来源摘要（MeshScope.mesh_source_hashes[name]）
  mesh_scope_source_hash  整个角色 MeshScope 的聚合摘要（MeshScope.source_hash）

局部索引来自 bind_gate 对同一 blend 的实测：part 是网格对象名，worst_edge 为该网格
本地顶点号，worst_faces 为 fetch_tris 三角序下的本地三角号。导出时按 mesh_order
（网格名排序，与 defect_export 的规范顺序一致）累加 offset，得到全局顶点/面索引。
"""
from __future__ import annotations

import math

from paths_hash import bytes_digest

from core.pose_localization import SCHEMA, SPACE, validate_target


def tri_order_digest(tris):
    """最终三角序摘要：逐三角记录 (a,b,c) 的顺序，绑定 fetch_tris 的本地三角编号。"""
    vals = [int(x) for x in (tris.reshape(-1).tolist() if hasattr(tris, "reshape") else (tris or []))]
    if len(vals) % 3:
        return ""
    parts = []
    for i in range(0, len(vals), 3):
        parts.append("%d:%d,%d,%d;" % (i // 3, vals[i], vals[i + 1], vals[i + 2]))
    return bytes_digest("".join(parts).encode("utf-8"))


def mesh_offsets(mesh_scope):
    """返回 (顶点 offset 表, 三角 offset 表)；mesh_order 缺省时退回按名排序。"""
    ms = mesh_scope or {}
    vc = ms.get("vertex_counts") or {}
    tc = ms.get("tri_counts") or {}
    order = ms.get("mesh_order") or sorted(vc)
    voff, toff = {}, {}
    v = t = 0
    for name in order:
        voff[name] = v
        toff[name] = t
        v += int(vc.get(name) or 0)
        t += int(tc.get(name) or 0)
    return voff, toff


def target_from_part_row(row, mesh_scope):
    """一条 g6.parts 行 → (target|None, reason)。

    无 worst_edge / 无逐网格摘要时明确拒绝（None + reason），绝不按 part 名称猜索引。
    """
    if not isinstance(row, dict):
        return None, "row_not_object"
    ms = mesh_scope if isinstance(mesh_scope, dict) else {}
    mesh_id = row.get("part")
    if mesh_id == "*union*":
        mesh_id = row.get("part_worst")
    if not isinstance(mesh_id, str) or not mesh_id:
        return None, "mesh_id_missing"
    vc = ms.get("vertex_counts") or {}
    tc = ms.get("tri_counts") or {}
    hashes = ms.get("mesh_source_hashes") or {}
    face_hashes = ms.get("face_order_hashes") or {}
    if mesh_id not in vc or mesh_id not in tc:
        return None, "mesh_not_in_scope"
    if not hashes.get(mesh_id):
        return None, "mesh_source_hash_missing"
    if not face_hashes.get(mesh_id):
        return None, "face_order_hash_missing"
    if not ms.get("source_hash"):
        return None, "mesh_scope_source_hash_missing"
    edge = row.get("worst_edge")
    if (not isinstance(edge, (list, tuple)) or len(edge) != 2
            or any(isinstance(x, bool) or not isinstance(x, int) for x in edge)):
        return None, "worst_edge_missing"
    n_v = int(vc.get(mesh_id) or 0)
    if any(x < 0 or x >= n_v for x in edge):
        return None, "worst_edge_out_of_mesh_range"
    voff, toff = mesh_offsets(ms)
    if mesh_id not in voff:
        return None, "mesh_order_missing"
    local_faces = row.get("worst_faces") or []
    if not isinstance(local_faces, list):
        return None, "worst_faces_invalid"
    n_tri = int(tc.get(mesh_id) or 0)
    clean_faces = []
    for f in local_faces:
        if isinstance(f, bool) or not isinstance(f, int) or f < 0 or f >= n_tri:
            return None, "worst_faces_out_of_mesh_range"
        if f not in clean_faces:
            clean_faces.append(f)
    pose = row.get("deg")
    if isinstance(pose, bool) or not isinstance(pose, (int, float)) or not math.isfinite(float(pose)):
        return None, "pose_deg_invalid"
    bone = row.get("worst_bone") or row.get("bone")
    if not isinstance(bone, str) or not bone.strip():
        return None, "bone_missing"
    target = {
        "schema": SCHEMA, "space": SPACE,
        "mesh_id": mesh_id,
        "mesh_source_hash": hashes[mesh_id],
        "mesh_scope_source_hash": ms["source_hash"],
        "face_order_hash": face_hashes[mesh_id],
        "vertex_offset": int(voff[mesh_id]),
        "vertex_count": n_v,
        "vertex_ids": sorted({int(voff[mesh_id]) + x for x in edge}),
        "face_ids": [int(toff[mesh_id]) + f for f in clean_faces],
        "bone": bone,
        "pose_deg": float(pose),
    }
    part_map = ms.get("mesh_parts") or {}
    mp = part_map.get(mesh_id)
    if isinstance(mp, str) and mp:
        target["mesh_part"] = mp
    cls = row.get("class")
    if cls in ("skin", "hair", "cloth"):
        target["class"] = cls
    # mesh_part 仅在 scope 带 parts 摘要时参与对拍；不会因此伪造 part。
    probe_scope = ms if isinstance(ms.get("parts"), dict) else {
        k: v for k, v in ms.items() if k != "parts"}
    issues = validate_target(target, mesh_scope=probe_scope)
    if issues:
        return None, "contract:" + ",".join(issues)
    return target, ""
