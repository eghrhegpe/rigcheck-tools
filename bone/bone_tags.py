"""标签单数据源（四十五轮）：G6r 豁免 / spring 链生成 / vrm_inject --spring 三处共读一份表。

为什么单源：`collar_glue ↔ sleeve_seam` 两处各写一遍口径的教训——同一个语义散落在三处，
改一处漏两处，最后没人知道哪份是准的。

表结构（`_rigcheck/tags/<asset>_tags.json`）：
  target_fps          目标运行时帧率。Verlet 的 stiffness 乘 delta、dragForce 是每帧系数，
                      60fps 与 120fps 不等价 ⇒ 帧率必须与 stiffness 一起登记，否则同一组惯例值跨运行时漂。
  tags[].status       built / pending。**只有 built 参与生成与验收**；pending 只登记、不得记成已生效。
  tags[].joints       祖先连续序列（每项必须是下一项的祖先），第 0 项是链根。
  g6r_exempt_prefixes 刚性道具件前缀，仅对 G6r 生效。

校验（load 时就做的静态断言）：
  · status 只能 built/pending，其它值 → TAG-STATUS
  · built 且 joints 为空 → EMPTY-MATCH（筛到 0 个还静默通过）
  · 同一条链里 joint 重复 → TAG-DUP（2026-12-19 补：原来只查跨链，同标签内重复漏检）
  · 两条 **built** spring 链共用 joint → TAG-DUP（VRMC_springBone：分支链执行顺序未定义）；
    pending 只登记、不参与生成与验收，所以不进跨链重复检查（与本文档语义对齐）
"""
from __future__ import annotations

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import read_json  # noqa: E402
import json
from pathlib import Path


def load(path):
    data = read_json(Path(path))
    seen, bad = {}, []
    for t in data.get("tags", []):
        st = t.get("status", "")
        js = t.get("joints", [])
        if "spring" in t and not isinstance(t.get("spring"), bool):
            bad.append("TAG-SPRING %s 的 spring 必须是 bool" % t.get("tag"))
        if st not in ("built", "pending"):
            bad.append("TAG-STATUS %s=%r" % (t.get("tag"), st))
            continue
        if st == "built" and not js:
            bad.append("EMPTY-MATCH %s（status=built 但没有 joints）" % t.get("tag"))
        # DUP 只对**进 spring 的链**判：VRMC_springBone 禁止两条链共用 joint（分支顺序未定义）。
        # 纯节点标签（零权重语义骨）允许共用——G01/G02 本来就没有侧别，左右两条节点链共享。
        if bool(t.get("spring", True)):
            local = set()
            for j in js:
                if j in local:
                    bad.append("TAG-DUP %s 在 %s 内重复" % (j, t.get("tag")))
                local.add(j)
            # 跨链共用只查 built（pending 只登记，不参与生成与验收）
            if st == "built":
                for j in js:
                    if j in seen and seen[j] != t.get("tag"):
                        bad.append("TAG-DUP %s 同时属于 %s 与 %s" % (j, seen[j], t.get("tag")))
                    seen[j] = t.get("tag")
    if bad:
        raise SystemExit("TAGS 校验失败：" + " | ".join(bad))
    return data


def built_tags(data, spring=None):
    """built 标签；spring=True 只要进 spring 的，spring=False 只要不进 spring 的（None 不筛）。

    `spring` 是**独立于 status** 的一个字段：零权重语义骨可以 status=built（节点树里真的有），
    但 spring=false（挂上去只是空链：骨在转、网格不动）。两个维度混在一个字段里，
    就会出现「pending 被记成已生效」或「built 被当成在摆」两类错。
    """
    out = [t for t in data.get("tags", []) if t.get("status") == "built"]
    if spring is not None:
        out = [t for t in out if bool(t.get("spring", True)) is bool(spring)]
    return out


def exempt_prefixes(data):
    return list(data.get("g6r_exempt_prefixes", []))


def seg_hit_radius(gltf, joints):
    """hitRadius = 0.45 × min(相邻段长)（第四十二轮定案的结构量派生，不给经验常数）。

    段长取 glTF 里子节点相对父节点的 translation 长度（Y-up 空间，与运行时一致）。
    """
    nodes = gltf.get("nodes", [])
    idx = {n.get("name"): i for i, n in enumerate(nodes) if n.get("name")}
    lens = []
    for a, b in zip(joints, joints[1:]):
        if a not in idx or b not in idx:
            continue
        pa, pb = idx[a], idx[b]
        if pb in nodes[pa].get("children", []):
            t = nodes[pb].get("translation", [0, 0, 0])
            lens.append((t[0] ** 2 + t[1] ** 2 + t[2] ** 2) ** 0.5)
    if not lens:
        return None
    return 0.45 * min(lens)
