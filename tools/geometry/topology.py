"""tools/geometry/topology.py — 壳（连通分量）的唯一实现：face=面-边连通 / vertex=顶点合并，数字不可混用。

两种口径，数字不可混用：
  face   面-边连通：两个面共享一条边才算同壳。门禁 islands、体检、预览默认都用它。
  vertex 顶点合并：只共一个顶点也算同壳。会把纽扣/领带/荷叶边焊进主体壳（茉子实测 51→26）。

新增口径时：在这里加函数，并同步 SHELL_DEFS；不要在调用点自己写并查集。
"""
# path bootstrap: repo root + script dir (moved into tools/geometry)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
from core import topo

SHELL_DEF = "face"
SHELL_DEFS = ("face", "vertex")


def union_find(n):
    """→ `(find, union)`；根挂向 `parent[ra]=rb`（历史口径，与 `lazy` / `list` 一致）。

    实现委托 `core.topo.UnionFind`（并查集唯一实现，2026-12-11 `131affc` 声称转发但没落，
    2026-12-14 补）。`root_of_a=True` 是硬约束不是风格：`preview_parts` 把 root 当稳定 ID
    打印，换成 `rb→ra` 读数会整片变（连通块本身相同，只差根编号）。

    `union` **不返回 bool**：旧实现返回 None，调用方 `if union(a, b)` 恒假；
    暴露 bool 会把一条死分支变成活分支（不是等价迁移）。
    """
    uf = topo.UnionFind(n, root_of_a=True)

    def union(a, b):
        uf.union(a, b)

    return uf.find, union


def _poly_edges(p):
    ek = getattr(p, "edge_keys", None)
    if ek is not None:
        return ek
    vs = list(p.vertices)
    return [tuple(sorted((vs[i], vs[(i + 1) % len(vs)]))) for i in range(len(vs))]


def face_groups(me):
    """面-边连通分组，返回 [[poly_index...], ...]（按面数降序）。"""
    find, union = union_find(len(me.polygons))
    e2p = {}
    for p in me.polygons:
        for ek in _poly_edges(p):
            e2p.setdefault(tuple(sorted(ek)), []).append(p.index)
    for ps in e2p.values():
        for i in range(1, len(ps)):
            union(ps[0], ps[i])
    groups = {}
    for p in me.polygons:
        groups.setdefault(find(p.index), []).append(p.index)
    return sorted(groups.values(), key=len, reverse=True)


def vertex_groups(me):
    """顶点并查集分组，返回 [[vertex_index...], ...]（按顶点数降序）。"""
    find, union = union_find(len(me.vertices))
    for p in me.polygons:
        vs = list(p.vertices)
        for v in vs[1:]:
            union(vs[0], v)
    groups = {}
    for v in range(len(me.vertices)):
        groups.setdefault(find(v), []).append(v)
    return sorted(groups.values(), key=len, reverse=True)


def groups(me, shell_def=SHELL_DEF):
    if shell_def == "face":
        return face_groups(me)
    if shell_def == "vertex":
        return vertex_groups(me)
    raise ValueError("unknown shell_def %r（合法：%s）" % (shell_def, ", ".join(SHELL_DEFS)))
