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
  · joints 里出现重复骨 → TAG-DUP（多条链共用 joint 违反 VRMC_springBone：分支链执行顺序未定义）
  · 一个 joint 不得同时是另一条链的第 0 joint
"""
from __future__ import annotations

import json
from pathlib import Path


def load(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    seen, bad = {}, []
    for t in data.get("tags", []):
        st = t.get("status", "")
        js = t.get("joints", [])
        if st not in ("built", "pending"):
            bad.append("TAG-STATUS %s=%r" % (t.get("tag"), st))
            continue
        if st == "built" and not js:
            bad.append("EMPTY-MATCH %s（status=built 但没有 joints）" % t.get("tag"))
        for j in js:
            if j in seen and seen[j] != t.get("tag"):
                bad.append("TAG-DUP %s 同时属于 %s 与 %s" % (j, seen[j], t.get("tag")))
            seen[j] = t.get("tag")
    if bad:
        raise SystemExit("TAGS 校验失败：" + " | ".join(bad))
    return data


def built_tags(data):
    return [t for t in data.get("tags", []) if t.get("status") == "built"]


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
