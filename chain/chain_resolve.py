"""骨链解析（BoneChainResolver）：不再硬编码 DEF-shin.{side}。
输入根骨名（如 DEF-shin.L），自动收集同根的全部段（.001/.002/.004…，**不限段数**），
按 head→tail 排序成链，并给出每段的权重覆盖（wsum / 主导顶点数），用于 CHAIN_BROKEN 前置判定。
纯函数式：resolve() 只吃 (bone_names, bone_geo, W, groups)，便于脱离 Blender 测试。

锐评整改（2026-12-19）：
  - 段枚举改为从实际骨名发现（旧版写死到 .003，`.004` 被静默忽略仍判 CHAIN_OK）；
  - coverage 保留原始 share_raw，chain_verdict 只用原始精度判定（round 后的 share 只做展示）；
  - 有效覆盖顶点为 0 / 全部段无权重 → CHAIN_ABSENT，不再对 1e-6 权重给出 CHAIN_OK。
"""
from .chain_common import (KINDS_ORDER, SUFFIXES, discover_seg_names, order_segments,  # noqa: F401
                           seg_names, seg_suffix_num)


def resolve(kind, side, bone_geo, groups, parent_of=None):
    """bone_geo: {name: (head_z, tail_z)}（mm）；groups: {name: group_index}。
    返回按 head→tail 排序的段列表 [{name, top, bot, gi}]，跳过不存在的段。
    parent_of（可选，{骨名: 父名}）给出时按真实父子拓扑排序（倒置/水平/弯曲肢体也排对），
    否则退回按 z 高度。"""
    segs = []
    for n in discover_seg_names(kind, side, bone_geo.keys()):
        hz, tz = bone_geo[n]
        segs.append({"name": n, "top": max(hz, tz), "bot": min(hz, tz), "gi": groups.get(n)})
    return order_segments(segs, parent_of)


def full_chain(side, bone_geo, groups, parent_of=None):
    """thigh → shin → foot → toe 的完整腿链（每根再展开段）；有 parent_of 时沿父子拓扑排序。"""
    out = []
    for k in KINDS_ORDER:
        out.extend(resolve(k, side, bone_geo, groups))
    return order_segments(out, parent_of)


def coverage(segs, W):
    """每段权重覆盖。W: (nverts, ngroups) 数组，segs 里 gi 可缺。
    字段：wsum / verts(权重>0.05 的顶点数) / share_raw(判定用原值) / share(展示用三位小数)。"""
    res = []
    for s in segs:
        if s["gi"] is None:
            res.append(dict(s, wsum=0.0, verts=0, share=0.0, share_raw=0.0))
            continue
        col = W[:, s["gi"]]
        res.append(dict(s, wsum=float(col.sum()), verts=int((col > 0.05).sum())))
    tot = sum(r["wsum"] for r in res) or 1.0
    for r in res:
        r["share_raw"] = r["wsum"] / tot
        r["share"] = round(r["share_raw"], 3)
    return res


def chain_verdict(segs_cov, min_share=0.05, max_ratio=2.0):
    """CHAIN_BROKEN 判定：无有效顶点 / 某段权重近乎为 0 / 两段占比差超过 max_ratio 倍。
    阈值只比原始 share_raw（旧版先 round 到三位再比，临界值受显示精度影响）。"""
    if not segs_cov:
        return "CHAIN_ABSENT", "链上没有任何段"
    if sum(int(r.get("verts", 0)) for r in segs_cov) <= 0:
        return "CHAIN_ABSENT", "有效覆盖顶点为 0"
    shares = [r.get("share_raw", r["share"]) for r in segs_cov]
    zero = [r["name"] for r in segs_cov
            if r["wsum"] <= 0 or int(r.get("verts", 0)) <= 0
            or r.get("share_raw", r["share"]) < min_share]
    hi, lo = max(shares), min(shares)
    ratio = hi / max(lo, 1e-9)
    if zero:
        return "CHAIN_BROKEN", "段权重缺失：" + ",".join(zero)
    if ratio > max_ratio:
        return "CHAIN_UNBALANCED", "段占比悬殊 %.2f:1" % ratio
    return "CHAIN_OK", "占比 %.2f:1" % ratio