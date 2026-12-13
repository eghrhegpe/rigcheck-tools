"""actiongate 的 Blender 执行层：把「纯函数决策」落到 bmesh 上，失败不留半成品。

为什么单独一层（2026-12-13）：
`core.actiongate` 是**纯函数**——`commit_delete(faces, ticket)` 成功返回新面表、
失败返回 None，从不修改传入对象。它给不了「在 Blender 里改到一半崩了怎么办」的答案，
那是另一件事。硬把回滚塞进纯函数层，会让它既不像事务、也不再是纯函数。

所以分工：
  actiongate.permit_delete / commit_delete   判「准不准删」（白名单、默认拒绝、指纹、一次性）
  本模块                                      做「怎么落盘」（副本 → 验证 → 通过才替换）

关键实测（Blender 5.2.5，见 /tmp/probe_bmcopy.py）：
  * `bm.copy()` 后 face 顺序与顶点索引序列**一致** ⇒ 面身份映射可以用同索引，
    不必另建 id 表。
  * 面级自定义属性（int layer）在 copy 后**保留**。
  * 在副本上按 index 删，原 bm 面数不变。
  这三条是接线的依据，不是假设；换 Blender 大版本要重测。

不做什么：
  * 不认识「什么是小岛」——领域判据留在调用方（fix_tiny_islands 单面 + 面积阈值）。
  * 不做几何自交判定——只守非流形边不增、连通分量不增（与 actiongate.safe_delete 同口径）。
"""
from __future__ import annotations

import bmesh

from . import actiongate
from . import topo


def _invariants(n_verts, faces):
    """拓扑读数**复用 actiongate.snapshot**，不在这里另立一套口径。

    2026-12-13 踩过：自己写 len(topo.components(...))，而它返回 (labels, sizes)，
    len 恒等于 2，于是「壳数 2→2」这种假读数一路绿灯。口径必须单源，
    尤其这种「看起来像数字」的返回值。
    """
    snap = actiongate.snapshot(n_verts, faces)
    return {
        "faces": len(faces),
        "nonmanifold": snap["nonmanifold"],
        "components": snap["components"],
        "watertight": snap["watertight"],
    }


def guarded_delete_faces(bm, drop_face_indices, *, note=""):
    """在 bm 的**副本**上删指定面；拓扑变差或任何异常都不提交。

    → (bm_new | None, reason, info)
      bm_new 非 None 时由调用方负责 `to_mesh` 并 `free()`；本函数不碰原 bm。
    """
    info = {"note": note, "requested": len(list(drop_face_indices))}
    ids = sorted({int(i) for i in drop_face_indices})
    if not ids:
        return None, "空候选", {**info, "stage": "precheck"}

    bm.faces.ensure_lookup_table()
    bm.verts.index_update()
    faces_idx = [[v.index for v in f.verts] for f in bm.faces]
    n_verts = len(bm.verts)
    if any(i < 0 or i >= len(faces_idx) for i in ids):
        return None, "面号越界", {**info, "stage": "precheck"}

    # ① 许可（纯函数层）：白名单 / 默认拒绝 / 水密拒 / 非流形不增 / 分量不增
    ticket = actiongate.permit_delete(n_verts, faces_idx, ids)
    info["permit_id"] = ticket.get("permit_id")
    if not ticket.get("allowed"):
        return None, f"许可拒绝：{ticket.get('reason')}", {**info, "stage": "permit"}

    # ② 纯函数预演：拿到删除后的面表（不落盘），再据此复核一次
    ok, why, simulated = actiongate.commit_delete(faces_idx, ticket)
    if not ok or simulated is None:
        return None, f"提交前复核未过：{why}", {**info, "stage": "commit"}

    before = _invariants(n_verts, faces_idx)
    after_sim = _invariants(n_verts, simulated)
    if after_sim["nonmanifold"] > before["nonmanifold"]:
        return (None,
                f"非流形边增加 {before['nonmanifold']}→{after_sim['nonmanifold']}",
                {**info, "stage": "invariant", "before": before})
    if after_sim["components"] > before["components"]:
        return (None,
                f"连通分量增加 {before['components']}→{after_sim['components']}",
                {**info, "stage": "invariant", "before": before})

    # ③ 落到副本（失败就丢副本，原 bm 一个字节都不动）
    work = bm.copy()
    try:
        work.faces.ensure_lookup_table()
        bmesh.ops.delete(work, geom=[work.faces[i] for i in ids], context="FACES")
        work.faces.ensure_lookup_table()
        work.verts.index_update()
        real = [[v.index for v in f.verts] for f in work.faces]
        after_real = _invariants(n_verts, real)
        if after_real["faces"] != after_sim["faces"]:
            raise RuntimeError(
                f"副本实测面数 {after_real['faces']} ≠ 预演 {after_sim['faces']}")
        if after_real["nonmanifold"] > before["nonmanifold"]:
            raise RuntimeError(
                f"副本实测非流形 {before['nonmanifold']}→{after_real['nonmanifold']}")
        if after_real["components"] > before["components"]:
            raise RuntimeError(
                f"副本实测壳数 {before['components']}→{after_real['components']}")
    except Exception as e:                                    # noqa: BLE001
        try:
            work.free()
        finally:
            return None, f"副本执行失败，未提交：{type(e).__name__}: {e}", \
                {**info, "stage": "apply", "before": before}

    info.update(stage="committed", before=before, after=after_real)
    return work, "已提交", info
