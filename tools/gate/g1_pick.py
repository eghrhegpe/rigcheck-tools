# -*- coding: utf-8 -*-
"""tools/gate/g1_pick.py — S3 选版指标卡：硬裁 → 支配分析 → 不可逆性 tiebreak（只读，纯 Python）

## 这张卡解决什么

`g1-variant-selection` 给的是五要素清单（人读的），`g1gate` 给的是单版 pass/fail。
**没有一件东西回答「这几版里哪版当基准版，凭什么」**——于是每次选版都靠翻一堆读数手工比，
2026-12-15 就这么错过一次：v2 的「最大件占比 34.1% 全仓最低」被当成「拆得最干净」，
实际是**身体被劈成两件**（腿 `#1` / 躯干 `#0`，腰线断开）。指标本身没错，错在拿它单独下结论。

本卡把选版拆成三步，每步都能被脚本判、也能被人复核：

1. **硬裁（H1–H3）**——结构连通性，任一不过该版不能当基准版。理由：结构错是**不可逆**的
   （断腰要焊、脚粘身要切），拓扑与贴图都能修。
2. **支配分析**——八条软指标逐条比，A 支配 B 当且仅当 A 在每条上都不差且至少一条更好。
   不用加权总分：权重得人给，给了就会被数字牵着走（ADR-013 的教训）。
3. **tiebreak**——若出现环（互不支配），按「返工代价」排序：自卷 > 深穿 > 蝶形 > 翻转 >
   奇异点 > 面积比 > quad > 件数占比。前两项出在权重扩散与变形上，后四项多在 UV/手工修阶段被吸收。

## 硬裁判据（为什么是这三条）

取四个高度点的 `vertex_comp` 件号（脚 0.04H / 膝 0.25H / 腰 0.55H / 胸 0.62H）与指尖件比：

- **H1 身体完整**：最大件在膝带（0.20–0.30H）与胸带（0.64–0.72H）**都有自己的顶点**。
  身体不覆盖膝带 = 腿在别的壳里 = 断腰（v2 实测），绑骨后抬腿/扭腰在腰线撕开。
  这里看「它在带里有没有顶点」，不看「谁是该带主导件」——胸带常被上衣壳主导。
- **H2 脚/鞋独立**：脚件 != 膝件。同件 = 足部权重隔离要人工切（v1/v4 实测），多一道不可逆操作。
- **H3 手与躯干同件**：指尖件 == 腰件。分离成浮件 = 臂长对齐与权重都要跨件补（v2 实测臂是独立壳）。

## 用法

    python _rigcheck/g1_pick.py a.obj b.obj c.obj [--si-dir DIR] [--json out.json]

`--si-dir` 里有 `<stem>_si_split.json` 就并入自卷/深穿两列（那两列要跑 40s/版的自交，)
本卡不重复算：缺就标 `NA`，不猜 0。

输出：一版一行 + 硬裁结果 + 被支配关系 + 结论（基准版 / 需人定）。
退出码：0 跑通；2 参数错。**不表达 pass/fail**——选版是人的决定，本卡只把依据摆齐。
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/gate)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

from proc_io import read_json  # noqa: E402

import collections
import os
import sys

_HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
if os.path.join(_HERE, "tools", "part") not in sys.path:
    sys.path.insert(0, os.path.join(_HERE, "tools", "part"))

from proc_io import write_json
from core.cli import parse_probe_args as parse_argv

REV = 1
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
    import part_peek
    return _structure(part_peek.analyze(path, vertex_maps=True))


def measure(path, si_dir=None):
    import part_peek
    from tools.geometry import topo_flow

    pk = part_peek.analyze(path, vertex_maps=True)
    st = _structure(pk)
    parts = pk["parts"]
    tot = sum(x["faces"] for x in parts) or 1
    big = max(parts, key=lambda x: x["faces"])
    tf = topo_flow.measure(path)                      # 同一套布线判据，与 run.py topofl 同源
    q, t, ng = tf["faces_quad"], tf["faces_tri"], tf["faces_ngon"]

    from rigcheck_util import sha256_of
    m = {
        "file": path, "stem": os.path.splitext(os.path.basename(path))[0],
        "src_sha16": sha256_of(path, short=16),
        "verts": pk["verts"], "faces": pk["faces"], "parts": len(parts),
        "quad_pct": round(100.0 * tf["quad_ratio"], 1),
        "tri_budget": int(q * 2 + t + ng * 3),
        "largest_share": round(100.0 * big["faces"] / tot, 1),
        "largest_span": round(100.0 * (big["bbox"][3] - big["bbox"][2]), 0),
        "body_part": st["body"], "body_def": st.get("body_def"),
        "body_by_faces": st.get("body_by_faces"),
        "band_parts": st["dom"],
        "fingertip_part": st["fingertip_part"], "skirt_loose": st["skirt_loose"],
        "H1_body_whole": st["H1_body_whole"],
        "H2_foot_loose": st["H2_foot_loose"],
        "H3_hand_on_body": st["H3_hand_on_body"],
        "H3_fragile": st.get("H3_fragile"),
        "H1_any_def_pass": st.get("H1_any_def_pass"),
        "structure_alts": st.get("alts"),
        "bowtie": tf["quad"]["bowtie"], "flipped": tf["quad"]["flipped"],
        "singular": tf["singular"]["count"],
        "area_p95": tf["density"]["area_ratio_p95"],
        "edge_cv": tf["edge_length_cv"],
        "same": None, "deep_cross": None, "si_src": None,
        "joint_quad_min": None, "joint_thru_min": None, "joint_worst": None,
        "joint_note": None, "si_line": None,
    }
    # 关节带（变形准备度）：八条软指标原先全是「整模统计」，没有一条看关节——
    # 而绑骨后出问题的位置恰好是膝/肘/肩。joint_loops 是纯 Python，几秒可跑，直接接。
    try:
        from joint import joint_loops
        jl = joint_loops.analyze(path)
        js = jl.get("joints") or []
        if js:
            m["joint_quad_min"] = round(min(float(j["quad_ratio"]) for j in js), 3)
            m["joint_thru_min"] = round(min(float(j["ring_throughput"]) for j in js), 3)
            m["joint_worst"] = jl.get("worst")
    except (ImportError, ValueError, KeyError) as e:
        # 关节带定位失败（没识别出膝/肘/肩）= 该列记 NA，不猜 0；失败原因随行带出，免得看着像"没跑"。
        m["joint_note"] = "%s: %s" % (type(e).__name__, e)
    if si_dir:
        # 文件名两种常见写法都认：全名 `<stem>_si_split.json`、短名 `<尾段>_si_split.json`（v3 这种）
        cand = None
        for name in ("%s_si_split.json" % m["stem"], "%s_si_split.json" % m["stem"].split("-")[-1]):
            cand = os.path.join(si_dir, name)
            if os.path.exists(cand):
                break
        if cand and os.path.exists(cand):
            d = read_json(cand)
            # 优先吃「1× 中位边长」这条几何可见线（si_split rev>=2）；老 json 没有就退回 1% 对角线口径，
            # 并在读数里标出来源，免得两个口径的数混在一张表里比。
            if d.get("cross_gt1edge") is not None:
                m["same"] = d.get("same_gt1edge")
                m["deep_cross"] = d.get("cross_gt1edge")
                m["si_line"] = "1x_median_edge"
            else:
                m["same"] = d.get("same")
                m["deep_cross"] = d.get("deep_cross")
                m["si_line"] = "1pct_diag"
            m["cross"] = d.get("cross")
            m["si_src"] = cand
    return m


def dominated(a, b):
    """b 是否支配 a（每条软指标 b 不差且至少一条更好；NA 不参与也不阻断）。"""
    better = False
    for key, sign in ((k, s) for k, s, _ in AXES):
        va, vb = a.get(key), b.get(key)
        if va is None or vb is None:
            continue
        if sign > 0:
            if vb < va:
                return False
            better = better or vb > va
        else:
            if vb > va:
                return False
            better = better or vb < va
    return better


def render(rows):
    hdr = ("%-6s %7s %6s %5s %6s %5s %5s %5s %6s %6s %6s %7s %6s    H1 H2 H3" %
           ("版本", "三角", "quad%", "件数", "最大件", "跨高%", "蝶形", "翻转", "奇异", "面积比",
            "关节q%", "关节贯通", "自卷/深穿"))
    print(hdr)
    for r in rows:
        si = "NA" if r["same"] is None else "%d/%d" % (r["same"], r["deep_cross"])
        jq = "-" if r.get("joint_quad_min") is None else "%.0f" % (100 * r["joint_quad_min"])
        jt = "-" if r.get("joint_thru_min") is None else "%.2f" % r["joint_thru_min"]
        print("%-6s %7s %6s %5d %6.1f %5.0f %5s %5s %6s %6s %6s %7s %11s    %s %s %s" % (
            r["stem"], r.get("tri_budget") or "-", r["quad_pct"], r["parts"],
            r["largest_share"], r["largest_span"], r["bowtie"], r["flipped"], r["singular"],
            ("%.2f" % r["area_p95"]) if r["area_p95"] is not None else "-", jq, jt, si,
            "OK" if r["H1_body_whole"] else "×", "OK" if r["H2_foot_loose"] else "×",
            "OK" if r["H3_hand_on_body"] else "×"))
    print("  件号 身体/脚/膝/裙/胸/指尖：" + "；".join(
        "%s=%s/%s/%s/%s/%s/%s" % (r["stem"], r["body_part"], r["band_parts"]["foot"],
                                  r["band_parts"]["knee"], r["band_parts"]["skirt"],
                                  r["band_parts"]["chest"], r["fingertip_part"]) for r in rows))


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    pos, kv = parse_argv(argv)
    if not pos:
        print(__doc__.strip().splitlines()[0])
        print("用法：python _rigcheck/g1_pick.py a.obj b.obj [--si-dir DIR] [--json out.json]")
        return 2
    rows = [measure(p, kv.get("si_dir")) for p in pos]
    render(rows)
    if rows and all(not r["H1_body_whole"] for r in rows):
        print("  注：H1 本批全灭（所有版的躯干件在膝带均无顶点）→ 只作结构整改项，不参与版本排序/优劣比较。")
    frag = [r["stem"] for r in rows if r.get("H3_fragile")]
    if frag:
        print("  注：H3 在「身体件」不同定义下结论不一致：%s（报告需带定义说明，不能单独淘汰）。"
              % ", ".join(frag))

    dead = [r["stem"] for r in rows if not (r["H1_body_whole"] and r["H2_foot_loose"] and r["H3_hand_on_body"])]
    alive = [r for r in rows if r["stem"] not in dead]
    print("\n硬裁：%s" % ("全部通过" if not dead else "不能当基准版 → " + ", ".join(
        "%s(%s)" % (r["stem"], "/".join([n for n, ok in (("H1", r["H1_body_whole"]),
                                                        ("H2", r["H2_foot_loose"]),
                                                        ("H3", r["H3_hand_on_body"])) if not ok]))
        for r in rows if r["stem"] in dead)))
    if alive:
        dom = [(a["stem"], b["stem"]) for a in alive for b in alive
               if a is not b and dominated(a, b)]
        undom = [r["stem"] for r in alive if not any(x[0] == r["stem"] for x in dom)]
        if dom:
            print("被支配：" + "；".join("%s ← %s" % (x, y) for x, y in dom))
        if len(undom) == 1:
            print("结论：%s 不被任何版支配 → 基准版" % undom[0])
        else:
            print("结论：%s 并列不被支配，按返工代价 tiebreak（%s）→ %s"
                  % ("/".join(undom), " > ".join(TIEBREAK), _tiebreak([r for r in alive if r["stem"] in undom])))
    if kv.get("json"):
        out = os.path.abspath(kv["json"])
        write_json(out, {"tool": "g1_pick", "rev": REV, "rows": rows,
                         "dead": dead, "tiebreak_order": list(TIEBREAK)}, indent=1)
        print("→ %s" % out)
    return 0


def _tiebreak(rows):
    """按 TIEBREAK 顺序逐条比，谁先赢谁出；NA 跳过该条。"""
    for key in TIEBREAK:
        sign = dict((k, s) for k, s, _ in AXES)[key]
        vals = [(r["stem"], r.get(key)) for r in rows if r.get(key) is not None]
        if not vals:
            continue
        best = max(vals, key=lambda t: t[1] * sign)[1]
        win = [s for s, v in vals if v == best]
        if len(win) == 1:
            return win[0]
    return "无法裁决"


if __name__ == "__main__":
    raise SystemExit(main())