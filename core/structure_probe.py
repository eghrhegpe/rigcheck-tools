# -*- coding: utf-8 -*-
"""structure_probe.py — 变体结构连通性（H1/H2/H3）判定单源。"""
import collections

BANDS = {"foot": (0.02, 0.07), "knee": (0.20, 0.30), "skirt": (0.48, 0.56), "chest": (0.64, 0.72)}
MIN_BAND_VERTS = 5          # 一条带里少于 5 个顶点就不算「这件覆盖了这条带」，防边缘擦到
# 软指标：(键, 方向, 中文名)；方向 +1 = 越大越好，-1 = 越小越好
AXES = (
    ("same", -1, "同件自卷"), ("deep_cross", -1, "深穿(跨件)"),
    ("bowtie", -1, "蝶形"), ("flipped", -1, "翻转四边"), ("singular", -1, "奇异点"),
    ("area_p95", -1, "面积比 p95"), ("quad_pct", +1, "四边占比"), ("largest_share", -1, "最大件占比"),
    ("joint_quad_min", +1, "关节带最差 quad%"), ("joint_thru_min", +1, "关节带最差贯通"),
)
# 环状互不支配时的裁决顺序（返工代价从高到低）
TIEBREAK = ("same", "deep_cross", "bowtie", "flipped", "singular", "area_p95", "quad_pct")



BODY_DEFS = ("chest_skirt", "by_faces", "by_verts", "max_chest", "by_height")
DEFAULT_BODY_DEF = "chest_skirt"   # 胸带+裙带双覆盖优先/顶点最多件（2026-12-18 复核后改为默认）
_BODY_DEF_LABEL = {"chest_skirt": "胸+裙带双覆盖优先/带内顶点最多件", "by_faces": "最大面件（旧默认）",
                   "by_verts": "最大顶点件", "max_chest": "胸带顶点最多件",
                   "by_height": "最高包围盒件"}


def _structure(pk):
    """结构连通性：默认以「胸带+裙带顶点最多件」为身体，输出 H1/H2/H3 与各定义对照。

    为什么改默认：旧默认 `body = max(parts, key=faces)` 在哥特裙 v1 选中的是头/发
    （bbox y0.74–0.97），躯干其实是另一件；H3 随 body 定义在 4/3/2/1 间漂移，
    H1 在 12/12 的任何合理躯干定义下都恒 ✗（腿在独立壳，膝带无身体顶点）。
    高置信做法是按胸带+裙带覆盖选躯干；H1 保留，但全灭时只作结构整改项、不作版本信号。
    """
    co, vc = pk["coords"], pk["vertex_comp"]
    up = {"X": 0, "Y": 1, "Z": 2}.get(str(pk["up_axis"]).upper(), 1)
    H = max(c[up] for c in co) or 1.0
    parts = pk["parts"]
    n_parts = len(parts)
    band_cnt = {}
    for name, (lo, hi) in BANDS.items():
        cnt = collections.Counter()
        for k, c in enumerate(co):
            if lo * H <= c[up] <= hi * H and k < len(vc):
                cnt[vc[k]] += 1
        band_cnt[name] = cnt
    dom = {n: (c.most_common(1)[0][0] if c and c.most_common(1)[0][1] >= MIN_BAND_VERTS else None)
           for n, c in band_cnt.items()}
    vert_cnt = collections.Counter(vc[:len(co)])
    # 臂轴 = 除身高轴外跨度最大那根；把身高轴排除，否则永远选到身高
    lateral = max([i for i in range(3) if i != up],
                  key=lambda i: max(c[i] for c in co) - min(c[i] for c in co))
    tip = max(range(len(co)), key=lambda k: abs(co[k][lateral]))
    tip_part = vc[tip] if tip < len(vc) else None
    faces_of = lambda i: int(parts[i].get("faces") or 0)
    fallback = max(range(n_parts), key=faces_of) if n_parts else None

    def _height(i):
        bb = parts[i].get("bbox") or [0, 0, 0, 0, 0, 0]
        return float(bb[2 * up + 1]) - float(bb[2 * up])

    def _body_for(defn):
        if n_parts == 0:
            return None
        if defn == "by_faces":
            return fallback
        if defn == "by_verts":
            return max(range(n_parts), key=lambda i: (vert_cnt.get(i, 0), faces_of(i)))
        if defn == "max_chest":
            key = lambda i: (band_cnt["chest"].get(i, 0), faces_of(i))
        elif defn == "by_height":
            key = lambda i: (_height(i), faces_of(i))
        else:                                   # chest_skirt：覆盖胸+裙两带的优先，再看带内顶点数
            def key(i):
                nb = sum(1 for b in ("chest", "skirt")
                         if band_cnt[b].get(i, 0) >= MIN_BAND_VERTS)
                return (nb, band_cnt["chest"].get(i, 0) + band_cnt["skirt"].get(i, 0), faces_of(i))
        best = max(range(n_parts), key=key)
        # 带内没有任何顶点时（如退化件）退回最大面件，不选 part 0 碰运气
        if defn != "by_faces" and defn != "by_height" and key(best)[0] <= 0:
            return fallback
        return best

    def _eval(defn):
        body = _body_for(defn)
        # 身体是否「覆盖」某条带：看它自己在该带里的顶点数，不看谁是该带主导件——
        # 胸带常被上衣/胸饰壳主导，拿主导件比会把「身体在衣服下连着」误判成断腰。
        covers = ({n: band_cnt[n][body] >= MIN_BAND_VERTS for n in band_cnt}
                  if body is not None else {n: False for n in band_cnt})
        return {
            "body": body,
            "covers": covers,
            "H1_body_whole": bool(covers["knee"] and covers["chest"]),
            "H2_foot_loose": dom.get("foot") is not None and dom.get("foot") != body,
            "H3_hand_on_body": tip_part == body,
            "skirt_loose": dom.get("skirt") is not None and dom.get("skirt") != body,
        }

    alts = {d: _eval(d) for d in BODY_DEFS}
    main = alts[DEFAULT_BODY_DEF]
    return {
        "body": main["body"], "body_def": DEFAULT_BODY_DEF,
        "body_by_faces": alts["by_faces"]["body"],
        "dom": dom, "covers": main["covers"],
        "fingertip_part": tip_part,
        "H1_body_whole": main["H1_body_whole"],
        "H2_foot_loose": main["H2_foot_loose"],
        "H3_hand_on_body": main["H3_hand_on_body"],
        "skirt_loose": main["skirt_loose"],
        # 各「身体件」定义下的对照：下游/报告要能看到 H3 等结论是否依赖定义
        "alts": alts,
        "H3_fragile": len({bool(a["H3_hand_on_body"]) for a in alts.values()}) > 1,
        "H1_any_def_pass": any(a["H1_body_whole"] for a in alts.values()),
    }


def structure_of(path):
    """对外入口：结构连通性四项（H1/H2/H3 + 裙是否独立），`variant_select` 的 P0 复用这一份实现。

    单源理由：选版脚本与指标卡若各算一遍「腰断没断」，两个数字迟早对不上（ADR-013 工具重复建设的教训）。
    """
    from core import part_peek
    return _structure(part_peek.analyze(path, vertex_maps=True))


