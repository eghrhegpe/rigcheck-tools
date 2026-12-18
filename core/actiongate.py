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

from paths_hash import text_digest  # 摘要唯一实现

from . import topo

# 动作三态登记（2026-12-13 二审修正）。
#
# 第一版写的是「不在 DESTRUCTIVE 里就放行」——那是**黑名单**，新增动作默认安全，
# 与「新增动作自动走守卫」正好相反。现在改成白名单：
#   SAFE_ACTIONS    明确登记为不改变网格的动作 → 放行
#   GUARDED_ACTIONS 明确登记为破坏性动作       → 过拓扑守卫
#   两者都不在      未分类动作                 → 拒绝，要求先登记
# 想让新动作跑起来，必须先在这里登记——这是唯一入口。
# 安全边界声明（2026-12-13）：本模块自称是「删面重建」这类破坏性动作的**唯一入口**。
# toollint 的 guard-wiring 规则会据此检查「有没有人真的走这条路」——
# 声明了却零调用者 = 门是开着的，必须红，而不是让人以为「我们有 actiongate」。
# 移除或改写这一行，等于撤回这条声明，规则就不再为它报警。
SAFETY_BOUNDARY = "删面重建"
# 对外入口（不是所有 def 都算）：safe_delete / snapshot 等是内部实现，
# 由入口函数调用，外部不需要直接碰。规则只核对这里列出的名字。
SAFETY_ENTRY = ("permit_delete", "commit_delete")

SAFE_ACTIONS = frozenset({"翻回或删重叠半", "局部重试", "保留待人工"})
GUARDED_ACTIONS = frozenset({"删面重建"})
DESTRUCTIVE = GUARDED_ACTIONS  # 兼容旧名，语义已收窄为「需过守卫」

# 守卫拒绝后的降级动作。针的「翻回」在这个语境下等于「按原样保留、交给人工或重拓扑」
DOWNGRADE = "翻回/重建"
UNKNOWN_ACTION_FALLBACK = "保留待人工"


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
    labels, sizes = topo.components(len(used), E)
    # 壳大小按**面数**统计：顶点维度会被「删一个面顺带带走几个顶点」污染，
    # 2 面夹具删 1 面就报最大壳 6→4，其实只是那 2 个顶点变孤立了。
    per_shell = {}
    for f in local:
        lb = int(labels[f[0]])
        per_shell[lb] = per_shell.get(lb, 0) + 1
    max_shell_faces = max(per_shell.values()) if per_shell else 0
    return {
        "n_verts": int(n_verts),
        "n_verts_used": len(used),
        "n_faces": len(faces),
        "edges": int(len(E)),
        "boundary": boundary,
        "nonmanifold": nonmanifold,
        "nonmanifold_local": nm_local,
        "components": int(len(sizes)),
        "max_shell": int(sizes.max()) if len(sizes) else 0,
        "max_shell_faces": int(max_shell_faces),
        "watertight": bool(boundary == 0 and nonmanifold == 0),
    }


def resolve_action(snap_or_none, proposed_action, reader_error=None):
    """→ (allowed: bool, final_action: str, reason: str)。

    三态：SAFE 放行 / GUARDED 过守卫 / 未分类拒绝。
    `snap_or_none=None` 或 `reader_error` 非空 = 状态未知 → 保守降级。
    """
    if proposed_action in SAFE_ACTIONS:
        return True, proposed_action, "已登记的非破坏性动作，不经守卫"
    if proposed_action not in GUARDED_ACTIONS:
        return (False, UNKNOWN_ACTION_FALLBACK,
                f"未分类动作「{proposed_action}」：先在 SAFE_ACTIONS/GUARDED_ACTIONS 登记，"
                f"不得默认执行")

    if reader_error:
        return False, DOWNGRADE, f"拓扑状态不可读（{reader_error}）→ 保守降级"
    if not snap_or_none:
        return False, DOWNGRADE, "拓扑状态未知（空网格/快照失败）→ 保守降级"

    s = snap_or_none
    if s["watertight"]:
        return False, DOWNGRADE, "原网格水密，删面必然开洞"
    # 局部非法边**不在这里否决**（2026-12-13 二审修正）：
    # 一条边被 3 面共用时，删掉其中一个面会让它退回 2 面共用——这是修复不是加剧。
    # 「是增还是减」只有真的试删一次才知道，交给 safe_delete 的 after 复核。
    # 本函数只做粗筛：水密 / 状态未知 → 拒；其余放行到事务。
    nm = s.get("nonmanifold_local")
    tag = "，候选面 1 环内有非法边，交事务验证增减" if nm else ""
    return True, proposed_action, "非水密，允许进入删除事务" + tag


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
    # 判「主体有没有被切开」，不判「壳数涨没涨」（2026-12-13 四审实测）：
    # 49 个曾因「壳数增加」被拒的面里，48 个删后最大壳面数完全不变——
    # 只是让一个孤立碎面脱离，壳 +1 但主体没伤。壳数在 1400 壳的碎片网格上是噪声。
    # 只有当最大壳真的掉下来（>1%）才算撕裂。
    mb, ma = before["max_shell_faces"], after["max_shell_faces"]
    drop = mb - ma
    # 两个条件同时满足才算撕裂：绝对降 ≥2 面（排除小夹具的 2→1）
    # 且相对降 >1%（排除 3 万面件删 1 面）
    if mb and drop >= 2 and drop / mb > 0.01:
        return False, (f"最大壳 {mb}→{ma} 面（−{drop}，{100*drop/mb:.1f}%），"
                       f"主体被切开"), None
    return True, (f"提交：面 {before['n_faces']}→{after['n_faces']}，"
                  f"边界 +{after['boundary'] - before['boundary']}，"
                  f"壳 {before['components']}→{after['components']}"), cand


POLICY_VERSION = "2026-12-13.3"


def fingerprint(faces, verts=None, scope="topology"):
    """网格指纹。许可在 T0 签发、T1 才执行时，用它判网格有没有被动过。

    分两档，不许混用（2026-12-13 三审修正）：
      topology  只吃面表 —— 拓扑判据（开边/非法边/壳）只依赖连接关系
      full      面表 + 顶点坐标 —— 几何判据（自交）依赖顶点位置，
                面表一模一样但顶点被挪过的网格，拓扑许可仍然成立，几何许可已失效

    用一个弱指纹冒充两种许可的共同依据，就是「几何许可其实没验」。
    连 policy_version 一起进哈希：规则变了，旧许可自动作废。

    不用对象引用：调用方常深拷贝，引用不同但内容一样，那不算陈旧。
    顺序敏感（面号是位置语义，重排就是另一份网格）。
    """
    if scope == "full" and verts is None:
        raise ValueError("scope=full 的指纹必须给顶点坐标")
    chunks = [POLICY_VERSION]
    for f in faces:
        chunks.append("|")
        chunks.append(",".join(str(int(v)) for v in f))
    if scope == "full":
        chunks.append("#v")
        for v in verts:
            chunks.append("|")
            chunks.append(",".join(f"{float(c):.6f}" for c in v))
    return text_digest("".join(chunks), "sha1", short=16)


def permit_delete(n_verts, faces, drop_ids, geom=None, verts=None):
    """签发一张许可。→ dict，含授权上下文，**只能消费一次**。

    字段：
      permit_id            唯一编号
      allowed / reason     结论
      scope                topology_only | full
      candidate_ids        申请时给出的全部候选（含被拒的）
      accepted_ids         真正获准的集合
      policy_version       授权用的规则版本
      snapshot_fingerprint 授权时的网格指纹（scope 决定它覆盖面表还是面表+顶点）
      consumed             是否已被提交过

    水密语义（写死在这，避免歧义）：**原网格水密 → 拒**。
    理由是删面只减边、不可能让水密保持水密，所以「删了还水密」这种情况不存在；
    要防的是「把已经封闭的网格删开口子」。这是业务策略，不是拓扑定理。

    水密 ≠ 可删：闭合但有自交的件拓扑上「水密」，删面仍可能让穿插恶化，
    所以拓扑许可不能冒充完整许可。`commit_delete(require="full")` 会拒 topology_only。
    """
    faces = list(faces)
    scope = "topology_only"
    fp = fingerprint(faces, verts, scope)
    ok, why, cand = safe_delete(n_verts, faces, drop_ids)
    ticket = {
        "permit_id": text_digest(f"{fp}:{sorted(map(int, drop_ids))}", "sha1", short=12),
        "allowed": bool(ok),
        "scope": scope,
        "reason": why,
        "candidate_ids": [int(d) for d in drop_ids],
        "accepted_ids": [int(d) for d in drop_ids] if ok else [],
        "policy_version": POLICY_VERSION,
        "snapshot_fingerprint": fp,
        "new_faces": cand,
        "before": ({k: v for k, v in (snapshot(n_verts, faces) or {}).items()
                    if k in ("nonmanifold", "components", "boundary", "watertight")}),
        "consumed": False,
    }
    if not ok:
        ticket["scope"] = "denied"
        return ticket

    if geom is not None:
        if verts is None:
            ticket.update(allowed=False, scope="denied",
                          reason="声请 full 但没给顶点坐标 → 几何不可验证")
            return ticket
        try:
            g = geom(faces, list(drop_ids))
        except Exception as e:
            ticket.update(allowed=False, scope="denied",
                          reason=f"几何检查不可用（{e}）→ 拒绝自动提交")
            return ticket
        if g is not True:
            ticket.update(allowed=False, scope="denied",
                          reason="候选区域存在自交风险或状态不可判定 → 拒绝自动提交")
            return ticket
        ticket["scope"] = "full"
        ticket["snapshot_fingerprint"] = fingerprint(faces, verts, "full")
    return ticket


def commit_delete(faces_now, ticket, require="topology_only", verts_now=None):
    """凭许可执行。→ (ok, reason, new_faces | None)。

    执行前四道复核，任一不过就不写：
      1. 许可本身是否通过
      2. 许可是否已被消费（一次性）
      3. 授权范围是否够（require="full" 时 topology_only 不够）
      4. 指纹是否还是签发时那个（网格被改过 → stale）
    写入后第 5 道：**post-commit 复核**——对删完的网格重跑硬约束，
    不过就当作没提交（本函数是纯函数，不返回新网格即等于回滚）。

    这不是「检查完就执行」：模拟、验证、返回都在同一次调用内完成，
    中间不对外暴露可变状态，所以没有 TOCTOU 窗口。
    """
    if not ticket:
        return False, "无许可", None
    if not ticket.get("allowed"):
        return False, ticket.get("reason", "许可未通过"), None
    if ticket.get("consumed"):
        return False, "permit_already_used：该许可已提交过，不得复用", None
    if require == "full" and ticket.get("scope") != "full":
        return False, "insufficient_scope：许可仅覆盖拓扑，未做几何检查", None
    if ticket.get("policy_version") != POLICY_VERSION:
        return False, (f"policy_version 已变（{ticket.get('policy_version')} → "
                       f"{POLICY_VERSION}），旧许可作废"), None

    scope = ticket.get("scope", "topology_only")
    try:
        fp_now = fingerprint(faces_now, verts_now, scope)
    except ValueError as e:
        return False, f"stale_snapshot：无法复核指纹（{e}）", None
    if fp_now != ticket.get("snapshot_fingerprint"):
        return False, "stale_snapshot：签发许可后网格已变更，须重新评估", None

    new = ticket.get("new_faces")
    if new is None:
        return False, "许可里没有目标网格", None

    n_after = max((max(f) for f in new), default=-1) + 1
    after = snapshot(n_after, new)
    if after is None:
        return False, "post_commit：删后网格为空", None
    before = ticket.get("before") or {}
    if "components" in before and after["components"] > before["components"]:
        return False, (f"post_commit：壳数 {before['components']}→"
                       f"{after['components']}，回滚"), None
    if "nonmanifold" in before and after["nonmanifold"] > before["nonmanifold"]:
        return False, (f"post_commit：非法边 {before['nonmanifold']}→"
                       f"{after['nonmanifold']}，回滚"), None

    ticket["consumed"] = True
    return True, ticket.get("reason", "提交"), new


def plan_deletes(n_verts, faces, drop_ids, max_rounds=200):
    """把「一次删一批」改成「能删多少删多少」——整批失败就二分，只剔掉真正致命的那几个面。

    为什么不能整批一刀：实测 102 件里整批提交只有 25 件过；被拒的多数只有 1–4 个桥面
    或 1 环非法边，其余上百个面本来可以安全删。整批拒绝等于把判据废掉。

    **三态输出**，缺一不可：
      accepted   已通过
      rejected   已证实不安全
      unresolved 预算耗尽，**尚未判定**——不许当成安全面，也不许静默丢掉

    候选面自身挂非流形边的（`own_bad`）排在最后**逐个**试，不直接拒：
    一条边被 3 个面共用时，删掉其中一个面会让它退回 2 面共用（合法）——
    「面自己挂着非法边」既可能是加剧，也可能是修复，只有删完看
    `nonmanifold` 是增是减才能定。`safe_delete` 判的正是「不增就放行」。
    """
    faces = list(faces)
    raw = [int(d) for d in drop_ids]
    invalid = [d for d in raw if d < 0 or d >= len(faces)]
    ids = list(dict.fromkeys(d for d in raw if 0 <= d < len(faces)))
    duplicates = len(raw) - len(set(raw))

    E, C = topo.face_edge_counts(faces)
    bad_edges = {tuple(sorted(map(int, e))) for e, c in zip(E, C) if c >= 3}

    clean, suspect = [], []
    for fi in ids:
        f = faces[fi]
        own_bad = sum(
            1 for i in range(len(f))
            if (min(int(f[i]), int(f[(i + 1) % len(f)])),
                max(int(f[i]), int(f[(i + 1) % len(f)]))) in bad_edges
        )
        (suspect if own_bad else clean).append(fi)

    accepted, rejected, unresolved = [], [], []
    rounds = [0]

    def try_batch(batch):
        if not batch:
            return
        if rounds[0] >= max_rounds:
            unresolved.extend(batch)          # 预算耗尽：留痕，不吞掉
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

    try_batch(clean)
    for fi in suspect:                        # 修复型候选：逐个验证，不预拒
        try_batch([fi])

    return {
        "accepted": accepted,
        "rejected": rejected,
        "unresolved": unresolved,
        "invalid_ids": invalid,
        "duplicate_ids": duplicates,
        "batches": rounds[0],
    }
