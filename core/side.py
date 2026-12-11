"""左右侧别：名字口径 + 几何口径（全仓唯一实现）。

两类东西必须分开，混在一起就是 §43 记的那批错：

- **名字口径**（`side_of_name`）：从名字里取 `.L/.R`、`_L_/_R_`。这是绑定侧的判据。
  刻意**不认** `LeftArm` 这种英文单词——旧实现用 `".L" in n` 会把 `.Left` 判成 L。
- **几何口径**（`geo_side`）：按顶点 x 与中轴的关系分侧。中轴必须从骨架自己算
  （两脚质心中点），不能假设 x=0：该批资产整体偏移、甚至整体镜像都有。

`side_of_english` 是**显式选择加入**的补充（mixamo 那类 `mixamorig:LeftArm` 骨架
一根 `.L` 都没有），只在调用方明确要它时启用，不改 `side_of_name` 的语义。
"""
import re

import numpy as np

_SIDE_RE = r"[._](L|R)(?:[._]|$)"
SIDE_TOKEN = re.compile(_SIDE_RE)
_ENG_RE = re.compile(r"[:_ ](left|right)(?=[A-Z_\s]|$)", re.I)


def side_of_name(name, default=None):
    """名字里的左右（**唯一口径**）：`[._]L[._]` / `[._]R[._]` 命中中段或结尾。

    覆盖四类写法：`DEF-shin.L.001`、`foot_fk.L`、`leg_L_01`、`hair_long_R_01`。
    **不用子串匹配**：`LeftArm` / `Shoulder` 里出现的 L/R 不算侧别。
    认不出返回 `default`。
    """
    m = SIDE_TOKEN.search(name or "")
    return m.group(1) if m else default


def side_of_english(name):
    """`mixamorig:LeftArm` / `RightUpLeg` 这类英文侧别；认不出返回 None。

    **补充口径，不是默认**：与 `side_of_name` 同时命中的名字，两者结论必须一致
    （已在全库 4 995 个骨/组/件名上验过：冲突 0）。
    """
    m = _ENG_RE.search(name or "")
    return None if not m else ("L" if m.group(1).lower() == "left" else "R")


def side_columns(names, english=False):
    """名字列表 → (L 掩码, R 掩码) 两个 bool 数组，供权重矩阵列向求和。"""
    if english:
        def s(n):
            return side_of_name(n) or side_of_english(n)
    else:
        s = side_of_name
    vals = [s(n) for n in names]
    return (np.array([v == "L" for v in vals], dtype=bool),
            np.array([v == "R" for v in vals], dtype=bool))


def dom_strength(W, colL, colR):
    """权重矩阵 → (主导侧, 强度)。+1 = R 主导，-1 = L 主导，0 = 无侧向权重。"""
    sL = W @ colL.astype(float)
    sR = W @ colR.astype(float)
    dom = np.where(sR > sL, 1, np.where(sL > sR, -1, 0)).astype(np.int8)
    return dom, np.maximum(sL, sR)


def geo_side(xs_mm, mid_mm, l_on_plus, eps=5.0):
    """【旧口径，仅 x 轴】按顶点 x 分侧：−1 = L 侧几何，+1 = R 侧几何，0 = 中轴 ±eps。

    `l_on_plus` 说明 `.L` 在 +x 侧（+1）还是 −x 侧（−1）——由骨架自己定
    （`lr_sign_from_rig`），不能写死：Tripo/MMD 输出两边都见过，整体镜像也有。
    """
    xs = np.asarray(xs_mm, dtype=float)
    geo = np.where((xs > mid_mm) == bool(l_on_plus), -1, 1).astype(np.int8)
    geo[np.abs(xs - mid_mm) < eps] = 0
    return geo


def wrong_side(dom, geo):
    """主导侧与几何侧相反且两侧都非 0 —— 该顶点挂在对侧的骨上。"""
    return (dom != 0) & (geo != 0) & (dom != geo)


def mid_from_feet(xs_mm, W, names, english=False):
    """中轴 x（mm）= 两脚加权质心中点；取不到脚权重时退到 thigh。

    返回 (mid, l_on_plus, src)。`src` 记用了哪一步（"foot"/"thigh"/"none"）。
    """
    gi = {n: i for i, n in enumerate(names)}
    for fam, src in (("foot", "foot"), ("thigh", "thigh")):
        cs = {}
        for side, l in (("L", -1), ("R", 1)):
            cand = [n for n in names if (side_of_name(n) or (side_of_english(n) if english else None)) == side
                    and fam in n.lower()]
            for n in cand:
                m = W[:, gi[n]] > 0.5
                if m.any():
                    cs[side] = float(np.mean(xs_mm[m]))
                    break
        if len(cs) == 2:
            mid = 0.5 * (cs["L"] + cs["R"])
            return mid, (cs["L"] > mid), src
    return 0.0, True, "none"


def mid_from_bones(heads_mm, english=False):
    """【旧口径，仅 x 轴】中轴 x（mm）从骨架自身算：两脚骨头位置的中点，取不到脚退到 thigh。

    `heads_mm` 是 {骨名: 头位置 x(mm)}。**这是首选口径**：不依赖权重，
    单壳件里每个 piece 网格都能共用同一条中轴（批30 首版按网格自己算，
    189/216 个网格取不到脚权重 → 静默退到 x=0，读数全废）。

    返回 (mid, l_on_plus, src)；src ∈ {"foot","thigh","none"}。

    **不要在新代码里用它**：左右不一定沿 x。`常陆茉子-制服-绑定-v2` 的
    `LeftUpLeg` 与 `RightUpLeg` x 完全相同、差在 y，按 x 判会把整件读成 21% 对侧顶点（批31）。
    用 `side_axis` + `geo_side_2d`。保留它只为让旧调用方的读数可复现。
    """
    for fam in ("foot", "thigh"):
        cs = {}
        for side in ("L", "R"):
            for n, x in sorted(heads_mm.items()):
                if side_of_name(n) == side or (english and side_of_english(n) == side):
                    if fam in n.lower() and abs(x) > 1.0:
                        cs[side] = x
                        break
            if side not in cs and fam == "foot":
                break
        if len(cs) == 2:
            mid = 0.5 * (cs["L"] + cs["R"])
            return mid, (cs["L"] > mid), fam
    return 0.0, True, "none"


def center_bones(heads_xy, axis, mid, band_mm):
    """贴在轴线 ±band_mm 内的骨 → 当中心骨干用（名字带 `.L/.R` 也不算侧）。

    骨盆、肩根、锁骨、胸这类骨头本来就长在中线附近，它们的权重合法地往两侧铺。
    批33 实测：`matsuri_casual` 193 个「对侧顶点」全落在 `DEF-shoulder.R` 上，
    `koharu_dessert` 57 个落在 `pelvis.L`/`breast.L` —— 判它们侧别没有意义。
    """
    out = set()
    for n, xy in heads_xy.items():
        if abs(float((np.asarray(xy) - np.asarray(mid)) @ np.asarray(axis))) <= band_mm:
            out.add(n)
    return out


def side_columns3(names, english=False, center=()):
    """名字 → (L, R, C) 三个 bool 列掩码。C = 中心链（认不出侧别的骨 + `center` 里点名的骨）。

    `center` 由 `center_bones()` 给出：贴着中线的骨虽然名字带侧别，也按中心骨干处理。
    """
    center = set(center or ())
    if english:
        def s(n):
            return side_of_name(n) or side_of_english(n)
    else:
        s = side_of_name
    vals = [None if n in center else s(n) for n in names]
    return (np.array([v == "L" for v in vals], dtype=bool),
            np.array([v == "R" for v in vals], dtype=bool),
            np.array([v is None for v in vals], dtype=bool))


def judge_side(W, names, margin=0.5, english=False, center=()):
    """每顶点判「归属哪一侧」，判不了记 0。

    三条都要满足才判（批30 首版的教训，全是假红）：
      1 `|sL − sR| ≥ margin`：两侧权重差不出一截，说明这条顶点本就是中缝混权；
      2 `max(sL, sR) ≥ sC`：侧向权重不输中心链（`spine`/`pelvis` 主导的顶点是中件，不该判侧）；
      3 顶点不在中轴 ±eps 内（由 `geo_side` 负责，这里不管）。

    返回 (dom, strength, judged)：dom ∈ {−1 L, +1 R, 0}。
    """
    colL, colR, colC = side_columns3(names, english, center)
    sL = W @ colL.astype(float)
    sR = W @ colR.astype(float)
    sC = W @ colC.astype(float)
    side = np.where(sL > sR, -1, 1).astype(np.int8)
    amt = np.abs(sL - sR)
    mx = np.maximum(sL, sR)
    judged = (amt >= margin) & (mx >= sC)
    dom = np.where(judged, side, 0).astype(np.int8)
    return dom, mx, judged


def bilateral_share(geo):
    """几何分侧占比 (L 占比, R 占比)，分母只算非中轴顶点。

    一个「`_L`」件很可能横跨两侧（批30 实测 `matsuri/hair_long_L`：
    13 765 顶点、x 均值 0.3 mm、x<0 占 51%）——名字在撒谎，不是权重错。
    """
    nz = geo != 0
    if not nz.any():
        return 0.0, 0.0
    n = int(nz.sum())
    return float((geo[nz] == -1).sum()) / n, float((geo[nz] == 1).sum()) / n


def _family(n):
    """骨族名：抹掉侧别写法再聚族（`.L`/`_L`/`Left`/`Right` 都抹掉）。"""
    s = re.sub(r"[._](L|R)(?=([._]|$))", "", n)
    return re.sub(r"[:_ ](left|right)(?=[A-Z_]|$)", "", s, flags=re.I)


def side_axis(heads_xy, english=False):
    """从骨架自己定「左右轴」：取所有镜像骨对 (L − R) 的均值方向。

    返回 (axis(2,), mid(2,), pairs)。**不能假设左右就是 x**：`常陆茉子-制服-绑定-v2`
    的 `LeftUpLeg` 与 `RightUpLeg` 的 x 完全相同（21.5 mm），差在 y（+44.9 / −41.0）——
    角色朝 +x，左右在 y 轴上。批30 按 x 判，于是这件被读成 21% 对侧顶点，全是假的。
    """
    fam = {}
    for n, xy in heads_xy.items():
        s = side_of_name(n) or (side_of_english(n) if english else None)
        if s:
            fam.setdefault(_family(n), {})[s] = np.asarray(xy, dtype=float)
    vecs, mids = [], []
    for k, d in fam.items():
        if "L" in d and "R" in d:
            v = d["L"] - d["R"]
            if np.linalg.norm(v) > 1e-6:
                vecs.append(v)
                mids.append(0.5 * (d["L"] + d["R"]))
    if not vecs:
        return None, None, 0
    v = np.mean(vecs, axis=0)
    axis = v / np.linalg.norm(v)
    # 同族里若有一半朝反方向，均值会缩短；用投影对齐再平均一次
    al = np.array([np.dot(x, axis) for x in vecs])
    fix = np.where(al < 0, -1.0, 1.0)[:, None]
    axis = np.mean(np.array(vecs) * fix, axis=0)
    axis = axis / np.linalg.norm(axis)
    return axis, np.mean(mids, axis=0), len(vecs)


def geo_side_2d(pts_xy, mid_xy, axis, eps=5.0):
    """按「左右轴投影」分侧：−1 = L 侧，+1 = R 侧，0 = 中轴 ±eps。

    `axis` 指向 L 侧（`side_axis` 的返回），`pts_xy`/`mid_xy` 单位 mm。
    """
    pts = np.asarray(pts_xy, dtype=float)
    s = (pts - np.asarray(mid_xy, dtype=float)) @ np.asarray(axis, dtype=float)
    geo = np.where(s > eps, -1, np.where(s < -eps, 1, 0)).astype(np.int8)
    return geo


HIP_KEYWORDS = ("thigh", "upleg", "upperleg", "femur")


def hip_halfwidth(heads_xy, axis, mid, english=False, keys=HIP_KEYWORDS):
    """半胯宽（mm）：大腿骨对在中轴上的投影距离的一半。

    缝带不该是固定 mm——细腰/小体型的资产 20 mm 已经吃掉半个裆，大块头 20 mm 又太窄。
    拿髋宽当尺，缝带 = k × 半胯宽（批33）。
    """
    fam = {}
    for n, xy in heads_xy.items():
        s = side_of_name(n) or (side_of_english(n) if english else None)
        if s and any(k in n.lower() for k in keys):
            fam.setdefault(_family(n), {})[s] = float((np.asarray(xy) - mid) @ axis)
    vals = [0.5 * (abs(d["L"]) + abs(d["R"])) for d in fam.values() if "L" in d and "R" in d]
    return (float(np.mean(vals)) if vals else None)
