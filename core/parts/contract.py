"""部位化绑骨的公共契约：部位模块只声明「怎么认领」，判定与审计全在这里。

设计约束（都是踩过的坑）：
  1. 认领顺序是**数据**，不是模块 import 顺序 —— 先到先得必须可打印、可断言；
  2. 每个顶点恰好被认领一次（totality），重复认领与无人认领都要报错，不许静默；
  3. 允许骨链只能引用 `parts.bones` 里的常量，禁止模块自己拼骨名字符串
     （门禁和修复各拼一套的后果：修完不绿，§二十.109）；
  4. leak 审计必须在全局跑一次 —— 模块级自检看不见「谁被谁抢了」。

模块只需实现：
    NAME:str / ORDER:int / ALLOWED:tuple[str,...]
    def claim(ctx) -> dict[int, float]      # 顶点索引 -> 该部位内的初始权重（1.0 或渐变）
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, Mapping, Sequence, Tuple


class ClaimError(AssertionError):
    """认领契约被破坏（重复认领 / 无人认领 / 越界骨）。"""


@dataclass(frozen=True)
class PartSpec:
    name: str
    order: int
    allowed: Tuple[str, ...]


@dataclass
class ClaimBook:
    spec: PartSpec
    verts: Dict[int, float] = field(default_factory=dict)


def order_specs(specs: Iterable[PartSpec]) -> list[PartSpec]:
    """按 ORDER 排序；ORDER 重复直接报错（顺序即语义，不允许并列）。"""
    ordered = sorted(specs, key=lambda s: s.order)
    seen = {}
    for s in ordered:
        if s.order in seen:
            raise ClaimError("ORDER 冲突：%s 与 %s 都是 %d" % (seen[s.order], s.name, s.order))
        seen[s.order] = s.name
    return ordered


def check_totality(books: Sequence[ClaimBook], total_verts: int,
                   allow_orphan: int = 0) -> Dict[str, int]:
    """每个顶点恰好被认领一次；返回各部位认领数。

    allow_orphan 只给「已知未绑件」用，且必须显式给数字 —— 默认 0，
    因为「悄悄漏掉几万个顶点」正是 heat 失败退化成吸附时发生的事。
    """
    owner: Dict[int, str] = {}
    for b in books:
        for vi in b.verts:
            if vi in owner:
                raise ClaimError("顶点 %d 被重复认领：%s 与 %s" % (vi, owner[vi], b.spec.name))
            if not (0 <= vi < total_verts):
                raise ClaimError("顶点索引越界：%d（总数 %d）" % (vi, total_verts))
            owner[vi] = b.spec.name
    orphan = total_verts - len(owner)
    if orphan > allow_orphan:
        raise ClaimError("无人认领 %d 个顶点（允许 %d）" % (orphan, allow_orphan))
    counts = {}
    for vi, name in owner.items():
        counts[name] = counts.get(name, 0) + 1
    return counts


def audit_leak(weights: Mapping[int, Mapping[str, float]],
               owner: Mapping[int, str],
               spec_by_name: Mapping[str, PartSpec],
               eps: float = 1e-4) -> Dict[Tuple[str, str], int]:
    """跨部位权重审计：某部位的顶点上出现「不在本部位允许骨链」的权重，计入 leak。

    weights[vi][bone] = w, owner[vi] = 部位名。
    """
    leak: Dict[Tuple[str, str], int] = {}
    for vi, bones in weights.items():
        part = owner.get(vi)
        if part is None:
            continue
        allowed = set(spec_by_name[part].allowed)
        for bone, w in bones.items():
            if w > eps and bone not in allowed:
                leak[(part, bone)] = leak.get((part, bone), 0) + 1
    return leak


def assert_no_leak(leak: Mapping[Tuple[str, str], int]) -> None:
    if leak:
        worst = sorted(leak.items(), key=lambda kv: -kv[1])[:5]
        raise ClaimError("跨部位权重渗漏：%s" % "; ".join("%s←%s ×%d" % (p, b, n) for (p, b), n in worst))


def _selftest() -> int:
    a = PartSpec("skirt", 10, ("DEF-skirt",))
    b = PartSpec("arm", 30, ("hand",))
    order_specs([b, a])
    caught_order = False
    try:
        order_specs([a, PartSpec("dup", 10, ())])
    except ClaimError:
        caught_order = True
    if not caught_order:
        return 1
    books = [ClaimBook(a, {0: 1.0, 1: 1.0}), ClaimBook(b, {2: 1.0})]
    counts = check_totality(books, 3)
    assert counts == {"skirt": 2, "arm": 1}, counts
    leak = audit_leak({0: {"DEF-skirt": 1.0, "hand": 0.3}, 2: {"hand": 1.0}},
                      {0: "skirt", 1: "skirt", 2: "arm"}, {"skirt": a, "arm": b})
    assert leak == {("skirt", "hand"): 1}, leak
    caught_leak = False
    try:
        assert_no_leak(leak)
    except ClaimError:
        caught_leak = True
    if not caught_leak:
        return 2
    # 重复认领必须报错
    caught_dup = False
    try:
        check_totality([ClaimBook(a, {0: 1.0}), ClaimBook(b, {0: 1.0})], 1)
    except ClaimError:
        caught_dup = True
    if not caught_dup:
        return 3
    print("CONTRACT_SELFTEST ok")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(_selftest() if "--selftest" in sys.argv else 0)
