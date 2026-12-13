"""破坏性动作的拓扑安全守卫。

**分工**：`quadq` 判「这个面是不是蝶形」（几何事实），本模块判「这个面能不能动」（操作许可）。
两者必须分别验收——98.9% 的检出精度推不出 98.9% 的删除安全性。

设计要点（2026-12-13 定）：
  1. 检测器不 import 本模块，也不认识 watertight；本模块只吃 `proposed_action`。
     这样几何判据怎么改都不会碰坏安全逻辑。
  2. 无法确认拓扑状态时**默认拒绝**，不做「大概安全」的推断。
  3. 删除是事务：快照 → 试删 → 复查 → 恶化就回滚，绝不 commit 一个更差的拓扑。
  4. **不要求删前后边界边相等**。开放薄片本来就带边界，删一片会多几条，是预期内的；
     真正要守的是「非流形边不增」「连通分量不增」。

拓扑原语全部来自 `core.topo`（本仓唯一实现），不在这里另写一套。
"""
from __future__ import annotations

from . import topo

DESTRUCTIVE = frozenset({"删面重建"})

# 守卫拒绝后的降级动作。针的「翻回」在这个语境下等于「按原样保留、交给人工或重拓扑」
DOWNGRADE = "翻回/重建"

# 允许自动执行的动作（白名单，不是黑名单）——新增 action 时若忘了登记，默认走守卫
SAFE_ACTIONS = frozenset({"翻回或删重叠半", "局部重试", "保留待人工"})


def snapshot(n_verts, faces, focus_verts=None):
    """网格拓扑快照。只吃顶点数与面表（ragged：可混三角/四边），不碰 bpy。

    水密 = 无边界边 且 无非流形边。不额外看体积：体积为负是朝向问题，不是开口问题。

    **壳数只数「有面覆盖的顶点」**：删面会把被删面独占的顶点留成孤立点（度 0），
    若把孤立点也算一个壳，任何一次边界处的删除都会假报「壳被劈开」。
    这与 `topo.components` 的通用语义（按边连通）不同，是有意收窄的——本模块问的是
    「面区域碎成几块」，不是「顶点图有几块」。

    **非流形边分全局与局部两档**（2026-12-13 实测）：全库 22 次已执行删除里，
    19 件的**全局**非法边 >0，但落在候选面 1 环内的只有 3 件。用全局数当否决条件
    等于让 86% 的件失去修复能力，且与「这一刀会不会加剧非法边」无关。
    所以传 `focus_verts`（候选面的顶点集）时另算 `nonmanifold_local`，守卫用局部数。
    """
    faces = list(faces)
    if n_verts is None or not faces:
        return None
    used = sorted({int(v) for f in faces for v in f})
    remap = {v: i for i, v in enumerate(used)}
    local = [[remap[int(v)] for v in f] for f in faces]
    E, C = topo.face_edge_counts(local)
    boundary = int((C == 1).sum())
    bad = E[C >= 3]
    nonmanifold = int(len(bad))
    nm_local = None
    if focus_verts is not None:
        fv = {remap[int(v)] for v in focus_verts if int(v) in remap}
        nm_local = int(sum(1 for a, b in bad if int(a) in fv or int(b) in fv))
    _, sizes = topo.components(len(used), E)
    return {
        "n_verts": int(n_verts),
        "n_verts_used": len(used),
        "n_faces": len(faces),
        "edges": int(len(E)),
        "boundary": boundary,
        "nonmanifold": nonmanifold,
        "nonmanifold_local": nm_local,
        "components": int(len(sizes)),
        "watertight": bool(boundary == 0 and nonmanifold == 0),
    }


def resolve_action(snap_or_none, proposed_action, reader_error=None):
    """→ (allowed: bool, final_action: str, reason: str)。

    `snap_or_none=None` 或 `reader_error` 非空 = 状态未知 → 保守降级。
    """
    if proposed_action not in DESTRUCTIVE:
        return True, proposed_action, "非破坏性动作，不经守卫"

    if reader_error:
        return False, DOWNGRADE, f"拓扑状态不可读（{reader_error}）→ 保守降级"
    if not snap_or_none:
        return False, DOWNGRADE, "拓扑状态未知（空网格/快照失败）→ 保守降级"

    s = snap_or_none
    if s["watertight"]:
        return False, DOWNGRADE, "原网格水密，删面必然开洞"
    nm = s.get("nonmanifold_local")
    if nm is None:
        nm = s["nonmanifold"]
        scope = "全局"
    else:
        scope = "候选面 1 环内"
    if nm > 0:
        return False, DOWNGRADE, f"{scope}有 {nm} 条非流形边，删面会加剧"
    return True, proposed_action, "非水密、局部无非法边，允许进入删除事务"


def safe_delete(n_verts, faces, drop_ids):
    """事务式删面。→ (ok: bool, reason: str, new_faces | None)。

    拒绝条件（任一）：
      · 原网格水密 / 有非流形边 / 快照失败
      · 删后非流形边增加
      · 删后连通分量增加   ← 把一个壳劈成两壳，比多几条边界严重得多
    不检查边界边是否相等：开放薄片上删一片加几条边界是预期行为。
    """
    faces = list(faces)
    drop = set(int(i) for i in drop_ids)
    focus = {int(v) for i in drop if 0 <= i < len(faces) for v in faces[i]}
    before = snapshot(n_verts, faces, focus_verts=focus)
    ok, _, why = resolve_action(before, "删面重建")
    if not ok:
        return False, why, None

    if not drop:
        return False, "drop_ids 为空", None
    bad = [i for i in drop if i < 0 or i >= len(faces)]
    if bad:
        return False, f"面号越界：{bad[:5]}", None

    cand = [f for i, f in enumerate(faces) if i not in drop]
    after = snapshot(n_verts, cand)
    if after is None:
        return False, "删后网格为空", None
    if after["nonmanifold"] > before["nonmanifold"]:
        return False, (f"非流形边 {before['nonmanifold']}→{after['nonmanifold']}，"
                       f"拒绝提交"), None
    if after["components"] > before["components"]:
        return False, (f"连通分量 {before['components']}→{after['components']}，"
                       f"删面把壳劈开了，拒绝提交"), None
    return True, (f"提交：面 {before['n_faces']}→{after['n_faces']}，"
                  f"边界 +{after['boundary'] - before['boundary']}，"
                  f"壳 {before['components']}→{after['components']}"), cand


def audit_manifest(n_verts, faces, drop_ids):
    """对**已经执行过**的删除做回溯审计：当初那一步，守卫会不会放行。

    用于回放 `fixed/_fix_manifest.json`，回答「历史上删的 29 面里有多少本来就不该自动删」。
    """
    ok, reason, _ = safe_delete(n_verts, faces, drop_ids)
    return {"would_allow": ok, "reason": reason}


def plan_deletes(n_verts, faces, drop_ids, max_rounds=200):
    """把「一次删一批」改成「能删多少删多少」——整批失败就二分，只剔掉真正致命的那几个面。

    为什么不能整批一刀：实测 102 件里整批提交只有 25 件过；被拒的多数只有 1–4 个桥面
    或 1 环非法边，其余上百个面本来可以安全删。整批拒绝等于把判据废掉。

    预筛（省掉大部分二分轮次）：候选面自己身上挂着非流形边（被 ≥3 面共用）的，
    删它必然加剧，直接拒，不进递归。

    → {"accepted": [...], "rejected": [{face, reason}], "batches": n}
    """
    faces = list(faces)
    ids = list(dict.fromkeys(int(d) for d in drop_ids if 0 <= int(d) < len(faces)))
    E, C = topo.face_edge_counts(faces)
    bad_edges = {tuple(sorted(map(int, e))) for e, c in zip(E, C) if c >= 3}

    accepted, rejected = [], []
    pool = []
    for fi in ids:
        f = faces[fi]
        own_bad = 0
        for i in range(len(f)):
            a, b = int(f[i]), int(f[(i + 1) % len(f)])
            if (min(a, b), max(a, b)) in bad_edges:
                own_bad += 1
        if own_bad:
            rejected.append({"face": fi, "reason": f"面自身挂 {own_bad} 条非流形边"})
        else:
            pool.append(fi)

    rounds = [0]

    def try_batch(batch):
        if not batch or rounds[0] >= max_rounds:
            return
        rounds[0] += 1
        ok, why, _ = safe_delete(n_verts, faces, accepted + batch)
        if ok:
            accepted.extend(batch)
            return
        if len(batch) == 1:
            rejected.append({"face": batch[0], "reason": why})
            return
        mid = len(batch) // 2
        try_batch(batch[:mid])
        try_batch(batch[mid:])

    try_batch(pool)
    return {"accepted": accepted, "rejected": rejected, "batches": rounds[0]}
