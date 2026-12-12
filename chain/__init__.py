"""骨链解析（BoneChainResolver）：不再硬编码 DEF-shin.{side}。
输入根骨名（如 DEF-shin.L），自动收集同根的全部段（.001/.002…），按 head→tail 排序成链，
并给出每段的权重覆盖（wsum / 主导顶点数），用于 CHAIN_BROKEN 前置判定。
纯函数式：resolve() 只吃 (bone_names, bone_geo, W, groups)，便于脱离 Blender 测试。


族目录化（2026-12-12）：chain_* 已移入本包。
2026-12-13：根 chain.py 并入本包——同名包与模块并存时包优先，`import chain` 只拿到空包，
wprofile.py 的 CH.resolve 直接 AttributeError，test_chain 也 ImportError。
"""
__all__ = ["SUFFIXES", "KINDS_ORDER", "seg_names", "resolve", "full_chain", "coverage", "chain_verdict"]
SUFFIXES = ("", ".001", ".002", ".003")
KINDS_ORDER = ["thigh", "shin", "foot", "toe"]


def seg_names(kind, side):
    """枚举一根根骨的全部分段名（存在与否由调用方过滤）。"""
    return ["DEF-%s.%s%s" % (kind, side, suf) for suf in SUFFIXES]


def resolve(kind, side, bone_geo, groups):
    """bone_geo: {name: (head_z, tail_z)}（mm）；groups: {name: group_index}。
    返回按 head→tail 排序的段列表 [{name, top, bot, gi}]，跳过不存在的段。"""
    segs = []
    for n in seg_names(kind, side):
        if n not in bone_geo:
            continue
        hz, tz = bone_geo[n]
        segs.append({"name": n, "top": max(hz, tz), "bot": min(hz, tz), "gi": groups.get(n)})
    segs.sort(key=lambda s: -s["top"])
    return segs


def full_chain(side, bone_geo, groups):
    """thigh → shin → foot → toe 的完整腿链（每根再展开段），按 z 从高到低。"""
    out = []
    for k in KINDS_ORDER:
        out.extend(resolve(k, side, bone_geo, groups))
    out.sort(key=lambda s: -s["top"])
    return out


def coverage(segs, W):
    """每段权重覆盖。W: (nverts, ngroups) 数组，segs 里 gi 可缺。"""
    res = []
    for s in segs:
        if s["gi"] is None:
            res.append(dict(s, wsum=0.0, verts=0, share=0.0))
            continue
        col = W[:, s["gi"]]
        res.append(dict(s, wsum=float(col.sum()), verts=int((col > 0.05).sum())))
    tot = sum(r["wsum"] for r in res) or 1.0
    for r in res:
        r["share"] = round(r["wsum"] / tot, 3)
    return res


def chain_verdict(segs_cov, min_share=0.05, max_ratio=2.0):
    """CHAIN_BROKEN 判定：某段权重近乎为 0、或两段占比差超过 max_ratio 倍。"""
    live = [r for r in segs_cov if r["wsum"] > 0]
    if not live:
        return "CHAIN_ABSENT", "链上没有任何段有权重"
    shares = [r["share"] for r in segs_cov]
    zero = [r["name"] for r in segs_cov if r["share"] < min_share]
    hi, lo = max(shares), min(shares)
    if zero:
        return "CHAIN_BROKEN", "段权重缺失：" + ",".join(zero)
    if hi / max(lo, 1e-6) > max_ratio:
        return "CHAIN_UNBALANCED", "段占比悬殊 %.2f:1" % (hi / max(lo, 1e-6))
    return "CHAIN_OK", "占比 %.2f:1" % (hi / max(lo, 1e-6))
# 2026-12-13：根 chain.py 与 chain/ 包同名，包优先 → `import chain` 拿到空包，
# wprofile.py:69 的 CH.resolve() 会 AttributeError。把根模块搬进来再导出，保持 `import chain as CH` 语义。
from .chain_resolve import (SUFFIXES, KINDS_ORDER, seg_names, resolve,  # noqa: F401
                            full_chain, coverage, chain_verdict)
