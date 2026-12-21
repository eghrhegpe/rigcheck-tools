# -*- coding: utf-8 -*-
"""pose_localization_v1：姿态证据定位记录的可选网格级目标契约（纯逻辑，不 import bpy）。

定位记录本身（part/bone/deg/p999）说明「哪件、哪骨、哪角度」；
`target` 进一步绑定到同一次 defect_export 的全局顶点/三角索引空间，
Viewer 才能从文本点击跳到精确子网格，而不靠前端猜 part→顶点。

坐标/索引口径（与 defect/defect_export.py 输出一致）：
  space="gltf_yup_world"；
  vertex_ids 为 D["positions"] 的全局下标（= D.meshes[mesh_id].offset + 局部下标）；
  face_ids 为 D["triangles"] 按 3 个一组切分的三角面下标（0..n_tris-1）。
"""
from __future__ import annotations

import math

SCHEMA = "pose_localization_v1"
SPACE = "gltf_yup_world"


def _is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def _id_list(v, name, issues, allow_empty=True):
    if not isinstance(v, list):
        issues.append(name + "_not_list")
        return []
    if not v and not allow_empty:
        issues.append(name + "_empty")
    out = []
    for i, x in enumerate(v):
        if not _is_int(x) or x < 0:
            issues.append("%s_invalid_item:%d" % (name, i))
        else:
            out.append(x)
    if len(set(out)) != len(out):
        issues.append(name + "_duplicate")
    return out


def validate_target(target, defect=None, mesh_scope=None):
    """校验一条 localization[].target；返回问题码列表，空列表=通过。

    defect / mesh_scope 可选：给出时进一步核对索引范围与 MeshScope 身份。
    """
    issues = []
    if not isinstance(target, dict):
        return ["target_not_object"]
    if target.get("schema") != SCHEMA:
        issues.append("schema_mismatch")
    for k in ("mesh_id", "bone", "mesh_source_hash"):
        if not isinstance(target.get(k), str) or not target.get(k).strip():
            issues.append(k + "_missing")
    if target.get("space") != SPACE:
        issues.append("space_mismatch")
    pose = target.get("pose_deg")
    if isinstance(pose, bool) or not isinstance(pose, (int, float)) or not math.isfinite(float(pose)):
        issues.append("pose_deg_invalid")
    if not _is_int(target.get("vertex_offset")) or target["vertex_offset"] < 0:
        issues.append("vertex_offset_invalid")
    if not _is_int(target.get("vertex_count")) or target["vertex_count"] <= 0:
        issues.append("vertex_count_invalid")
    vids = _id_list(target.get("vertex_ids"), "vertex_ids", issues, allow_empty=False)
    fids = _id_list(target.get("face_ids"), "face_ids", issues, allow_empty=True)
    if "mesh_part" in target and (not isinstance(target["mesh_part"], str) or not target["mesh_part"]):
        issues.append("mesh_part_invalid")
    if "mesh_scope_source_hash" in target:
        msh = target.get("mesh_scope_source_hash")
        if not isinstance(msh, str) or not msh.strip():
            issues.append("mesh_scope_source_hash_invalid")
    if "face_order_hash" in target:
        foh = target.get("face_order_hash")
        if not isinstance(foh, str) or not foh.strip():
            issues.append("face_order_hash_invalid")

    if isinstance(defect, dict):
        meshes = {}
        for m in defect.get("meshes") or []:
            if isinstance(m, dict) and isinstance(m.get("name"), str):
                meshes[m["name"]] = m
        mid = target.get("mesh_id")
        m = meshes.get(mid) if isinstance(mid, str) else None
        if m is None:
            issues.append("mesh_id_not_in_defect")
        else:
            off, cnt = m.get("offset"), m.get("count")
            if target.get("vertex_offset") != off or target.get("vertex_count") != cnt:
                issues.append("mesh_range_mismatch")
            if _is_int(off) and _is_int(cnt):
                for vid in vids:
                    if not (off <= vid < off + cnt):
                        issues.append("vertex_out_of_mesh_range:%d" % vid)
                        break
            positions = defect.get("positions") or []
            if _is_int(off) and _is_int(cnt) and len(positions) != 3 * (off + cnt) and len(positions) != off + cnt:
                if len(positions) and max(vids or [off]) >= len(positions):
                    issues.append("vertex_out_of_defect_bounds")
            tris = defect.get("triangles") or []
            if tris and isinstance(tris[0], (list, tuple)):
                tris = [v for tri in tris for v in tri]
            n_tri = len(tris) // 3
            for fid in fids:
                if fid >= n_tri:
                    issues.append("face_out_of_defect_bounds:%d" % fid)
                    break
                a, b, c = tris[3 * fid:3 * fid + 3]
                if _is_int(off) and _is_int(cnt) and not all(off <= v < off + cnt for v in (a, b, c)):
                    issues.append("face_outside_mesh:%d" % fid)
                    break
            if vids and fids:
                fv = set()
                for fid in fids:
                    if 0 <= fid < n_tri:
                        fv.update(tris[3 * fid:3 * fid + 3])
                if not (set(vids) & fv):
                    issues.append("vertex_ids_do_not_touch_face_ids")
    if isinstance(mesh_scope, dict):
        vc = mesh_scope.get("vertex_counts") or {}
        mid = target.get("mesh_id")
        if isinstance(mid, str) and vc and mid not in vc:
            issues.append("mesh_id_not_in_mesh_scope")
        scope_src = mesh_scope.get("source_hash") or ""
        per_mesh = mesh_scope.get("mesh_source_hashes") or {}
        if per_mesh:
            # 新口径：target.mesh_source_hash 是单个网格摘要，scope 摘要是独立维度。
            if isinstance(mid, str) and mid in per_mesh:
                if target.get("mesh_source_hash") != per_mesh[mid]:
                    issues.append("mesh_source_hash_mismatch")
            elif isinstance(mid, str) and mid in vc:
                issues.append("mesh_source_hash_unavailable")
            if "mesh_scope_source_hash" in target and isinstance(
                    target.get("mesh_scope_source_hash"), str):
                if not scope_src:
                    issues.append("mesh_scope_source_hash_unavailable")
                elif target["mesh_scope_source_hash"] != scope_src:
                    issues.append("mesh_scope_source_hash_mismatch")
            face_hashes = mesh_scope.get("face_order_hashes") or {}
            if face_hashes:
                want_foh = face_hashes.get(mid) if isinstance(mid, str) else None
                if not want_foh:
                    issues.append("face_order_hash_unavailable")
                elif not isinstance(target.get("face_order_hash"), str) or not target.get("face_order_hash"):
                    issues.append("face_order_hash_missing")
                elif target["face_order_hash"] != want_foh:
                    issues.append("face_order_hash_mismatch")
            elif target.get("face_order_hash"):
                issues.append("face_order_hash_unavailable")
        else:
            # 旧 scope 摘要兼容路径：旧 defect/旧证据没有逐网格摘要。
            if scope_src and target.get("mesh_source_hash") != scope_src:
                issues.append("mesh_source_hash_mismatch")
        mp = target.get("mesh_part")
        if isinstance(mp, str):
            parts = mesh_scope.get("parts") or {}
            owner = [p for p, slot in parts.items() if mid in (slot or {}).get("meshes", [])]
            if not owner or owner[0] != mp:
                issues.append("mesh_part_mismatch")
    return issues


def validate_localization_row(row, defect=None, mesh_scope=None):
    """校验 localization 行：target 可选（旧证据兼容）；出现即必须通过契约。"""
    if not isinstance(row, dict):
        return ["row_not_object"]
    if "target" not in row or row["target"] is None:
        return []
    return validate_target(row["target"], defect=defect, mesh_scope=mesh_scope)
