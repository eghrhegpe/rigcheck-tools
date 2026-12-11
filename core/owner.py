"""顶点归属契约：一个顶点「该归谁管」的唯一判法（批35）。

三条线（侧别 / 裙 / 体量）各自都在问同一件事，各写一套就会漂。这里只给一个判法与四个判词：

  OK        主导骨就是最近骨（或近得合理）——归它，没话说
  BLEED     主导骨比最近骨远 `gap_mm` 以上 —— **权重域越界**（手落在腿上，手臂骨灌进髋部）
  SIDE      主导侧与几何侧相反，且两侧权重差够、中链压不住 —— 左右标错
  UNDECIDED 中缝混权 / 中链主导 / 两侧权重咬得太紧 —— 判不了，不许硬判

判据全部是**距离与权重的比**，不掺件名、不掺骨名侧别（侧别只用来回答"哪一侧"，不用来回答"该不该管"）。
所有坐标由调用方转世界坐标后传入（mm），本模块不碰 bpy。
"""
import numpy as np

from core.geom import seg_dist

# 契约阈值（改这里等于改全库判据，三线共用）
GAP_MM = 30.0        # 主导骨比最近骨远多少算越界
NEAR_MM = 80.0       # 离最近骨超过这个距离的顶点不进契约（离体表面/悬空件）
MARGIN = 0.5         # 两侧权重差小于它 = 中缝混权
DOM_W = 0.30         # 主导权重低于它 = 没主导骨


# ---- 骨族：判"越界"必须先排除同链 ----
_ARM = ("hand", "finger", "thumb", "index", "middle", "ring", "pinky", "f_",
        "forearm", "lowerarm", "lower_arm", "upperarm", "upper_arm", "arm",
        "shoulder", "clavicle", "scapula", "wrist")
_LEG = ("upleg", "upperleg", "upper_leg", "thigh", "femur", "shin", "calf",
        "leg", "foot", "toe", "ankle")
_HEAD = ("head", "neck", "jaw", "eye", "hair")
_SIDE_TOK = (".l", ".r", "_l", "_r", "left", "right")


def bone_family(name):
    """骨名 → 族（arm / leg / head / axis）。只看词根，不看侧别、不看段号。"""
    n = name.lower()
    for t in _SIDE_TOK:
        n = n.replace(t, "")
    if any(k in n for k in _ARM):
        return "arm"
    if any(k in n for k in _LEG):
        return "leg"
    if any(k in n for k in _HEAD):
        return "head"
    return "axis"


def chain_family(name, parent_of, hops=8):
    """从骨自己往上走，取第一个 limb 族（arm/leg/head）；走到顶只有 axis → axis。

    这一步就是"同链豁免"：hand → f_pinky.03 都是 arm 族，距离再大也不算越界；
    forearm → thigh 是 arm/leg 两族，才算"远处肢体骨拿了近处肢体的顶点"。
    """
    cur, k = name, 0
    while cur and k < hops:
        f = bone_family(cur)
        if f != "axis":
            return f
        cur = parent_of.get(cur)
        k += 1
    return "axis"


def deform_segs(bones, prefix=("DEF-",), mm=1000.0):
    """骨架 → {骨名: (head, tail)}（世界坐标 mm）。默认只取 DEF 形变层。"""
    segs = {}
    for b in bones:
        n = b.name if hasattr(b, "name") else str(b)
        if prefix and not any(n.startswith(p) for p in prefix):
            continue
        h = np.array([b.head_local.x, b.head_local.y, b.head_local.z]) * mm
        t = np.array([b.tail_local.x, b.tail_local.y, b.tail_local.z]) * mm
        segs[n] = (h, t)
    return segs


def _dist_to(pts, segs, names):
    """pts(N,3) → 到 names 里每根骨的距离矩阵 (N, k)，以及列名顺序。"""
    cols, out = [], []
    for n in names:
        if n in segs:
            cols.append(n)
            out.append(seg_dist(pts, segs[n][0], segs[n][1]))
    if not cols:
        return None, []
    return np.stack(out, axis=1), cols


def classify(pts, W, names, segs, side_of=None, geo=None,
             parent_of=None, fam_of=None,
             gap_mm=GAP_MM, near_mm=NEAR_MM, margin=MARGIN, dom_min=DOM_W):
    """逐顶点判归属。返回 dict：class(N,) 字符串数组 + 聚合计数 + 明细掩码。

    pts   (N,3) mm；W (N,K)；names K 个顶点组名；segs {骨名:(h,t)} mm
    side_of 可调用对象（名字→"L"/"R"/None），给的话才判 SIDE
    geo   (N,) 每条顶点的几何侧（−1 L / +1 R / 0 中缝）
    """
    pts = np.asarray(pts, dtype=float)
    n = len(pts)
    cls = np.full(n, "UNDECIDED", dtype="<U9")
    if W.size == 0 or not segs:
        return {"class": cls, "ok": n, "bleed": 0, "side": 0, "undecided": 0}

    all_segs = _dist_to(pts, segs, list(segs.keys()))
    d_all, cols_all = all_segs
    d_near = d_all.min(axis=1)
    near_name = np.array(cols_all)[d_all.argmin(axis=1)]

    dom_i = W.argmax(axis=1)
    wmax = W.max(axis=1)
    dom_name = np.array(names, dtype=object)[dom_i]
    d_dom = np.full(n, np.inf)
    in_segs = np.isin(dom_name, cols_all)
    if in_segs.any():
        idx = {c: i for i, c in enumerate(cols_all)}
        col = np.array([idx.get(x, -1) for x in dom_name])
        ok = col >= 0
        d_dom[ok] = d_all[np.where(ok)[0], col[ok]]

    # 只判"贴着身体"的顶点：离最近骨太远的（薄片外沿、悬空发丝）不进契约
    inside = d_near <= near_mm
    has_dom = wmax >= dom_min
    judged = inside & has_dom & np.isfinite(d_dom)
    gap = d_dom - d_near
    bleed = judged & (gap > gap_mm)
    if fam_of is None and parent_of is not None:
        fam_of = {k: chain_family(k, parent_of) for k in set(cols_all) | set(names)}
    if fam_of is not None:
        # 同链豁免：主导骨与最近骨同属一个肢体族 → 是"父骨管末端"的正常情形，不算越界
        fam_d = np.array([fam_of.get(x, "axis") for x in dom_name], dtype=object)
        fam_n = np.array([fam_of.get(x, "axis") for x in near_name], dtype=object)
        # 只判"肢体 vs 肢体"：axis（脊柱/骨盆/衣料挂点）与肢体之间的远距离是衣服常态，不是越界
        limb_d = np.isin(fam_d.astype(str), ("arm", "leg"))
        limb_n = np.isin(fam_n.astype(str), ("arm", "leg"))
        bleed = bleed & (fam_d != fam_n) & limb_d & limb_n
    cls[judged] = "OK"
    cls[bleed] = "BLEED"

    side_bad = np.zeros(n, dtype=bool)
    if side_of is not None and geo is not None:
        Lc = np.array([side_of(x) == "L" for x in names])
        Rc = np.array([side_of(x) == "R" for x in names])
        sL = W @ Lc.astype(float)
        sR = W @ Rc.astype(float)
        dom_s = np.where(sL > sR, -1, np.where(sR > sL, 1, 0))
        enough = (np.abs(sL - sR) >= margin) & (np.maximum(sL, sR) >= dom_min)
        side_bad = judged & enough & (dom_s != 0) & (geo != 0) & (dom_s != geo)
        cls[side_bad] = "SIDE"
    return {
        "class": cls,
        "ok": int((cls == "OK").sum()),
        "bleed": int((cls == "BLEED").sum()),
        "side": int((cls == "SIDE").sum()),
        "undecided": int((cls == "UNDECIDED").sum()),
        "inside": int(inside.sum()),
        "_gap": gap,
        "_d_dom": d_dom,
        "_d_near": d_near,
        "_near_name": near_name,
        "_dom_name": dom_name.astype(str),
        "_bleed": bleed,
        "_side": side_bad,
    }
