#!/usr/bin/env python3
"""topo_flow.py — 布线规则度探针：四边面畸变 / 密度均匀 / 奇异点连片。

分工（与 defect_inv 不重叠）：
  defect_inv  管「有没有缺陷」：非流形边/点、绕向翻转、退化面、自交、壁厚、碎片化。
  topo_flow   管「线布得好不好」：四边面 scaled jacobian、长宽比、正交度、
              奇异点连片、相邻面面积比、边长变异。
              同一件可以缺陷全 0、自交 0，但布线全烂——这批件现在没人管。

为什么另开一件（2026-12-12）：quad-retopology（MIT）的 22 道门槛在 133 件源 obj 上
16 道全红、零区分度，那是给人工重拓扑定的终极标准。本探针只留**跨面型成立**的几项，
门槛统一写在 `rigcheck_util`（SINGULAR_CLUSTER_MAX / AREA_RATIO_P95_MAX /
EDGE_LENGTH_CV_MAX / QUAD_SJ_MIN_GATE），这里不留常数。

判定：
  翻转面 >0                         → fail（凹角/翻转，绑上去必撕）
  奇异点连片 或 面积比 或 CV 超限    → conditional pass（能绑，但该区权重会跳）
  纯三角件（quad.count=0）          → 四边面项判 na，只看奇异点/面积比/CV

用法：
    python3 topo_flow.py a.obj [b.obj ...] [--json out.json] [--quiet]
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from proc_io import write_json  # noqa: E402

from core import quadq  # noqa: E402
from core import verdict as V  # noqa: E402
from core.objfile import parse_obj  # noqa: E402


def load_mesh(path):
    """→ (V (n,3) float64, faces [tuple[int]])。目前只吃 .obj。

    .glb 暂不支持：本仓的 glb 读取在 `glb_uv_peek.load_glb` 里只服务 UV，
    要读 POSITION+indices 得另写一段。源件（布线问题的来源）全是 .obj，先覆盖它。
    """
    low = path.lower()
    if low.endswith(".obj"):
        Vv, _, F = parse_obj(path)
        return Vv, [tuple(v) for v, _ in F]
    if low.endswith(".glb"):
        raise NotImplementedError("glb 暂不支持；用 blender 转 obj 或先跑 glb_uv_peek")
    raise ValueError(f"不认的扩展名：{os.path.basename(path)}")


def evaluate(rep, util):
    """→ 门槛表 [dict(gate, op, limit, value, pass, hard)]。`hard` 决定 fail 还是 conditional。"""
    q, d, s = rep["quad"], rep["density"], rep["singular"]
    g = [{"gate": "quad.flipped", "op": "<=", "limit": 0, "value": q["flipped"],
          "pass": q["flipped"] == 0, "hard": True,
          "note": "凹角/翻转四边面（sj<0）：覆盖不全，见下一行"},
         {"gate": "quad.bowtie", "op": "<=", "limit": 0, "value": q.get("bowtie"),
          "pass": None if q.get("bowtie") is None else q["bowtie"] == 0, "hard": True,
          "note": f"真蝶形（边相交）⊇自交；sj<0 只抓到其中 {(q['flipped'] / q['bowtie'] * 100) if q.get('bowtie') else 0:.0f}%"}]
    if q["count"]:
        sj = q["sj_min"]
        g.append({"gate": "quad.sj_min", "op": ">=", "limit": util.QUAD_SJ_MIN_GATE,
                  "value": sj, "pass": sj is not None and sj >= util.QUAD_SJ_MIN_GATE,
                  "hard": True, "note": "只判符号；人工线 0.30 不适用于生成件"})
        # 折叠面（warp>90°）是 flipped 的超集：面级实测「只翻不折 = 0」，
        # 而「只折不翻」是 1.7–2.4 倍。软项，不改 verdict，只暴露 flipped 低估了多少。
        # 手工构造的 rep 可能没这字段（老调用方），缺了就报「未测」而不是假装 0。
        fold = q.get("warp_gt90")
        g.append({"gate": "quad.warp_fold", "op": "<=", "limit": 0,
                  "value": fold, "pass": None if fold is None else fold == 0, "hard": False,
                  "note": f"折叠面（>90°）⊇翻转面（{q['flipped']} 是它的子集，件级同集）"})
    else:
        g.append({"gate": "quad.sj_min", "op": ">=", "limit": util.QUAD_SJ_MIN_GATE,
                  "value": None, "pass": None, "hard": True, "note": "纯三角件，无四边面"})
    mc = s["max_cluster"]
    g.append({"gate": "singular.max_cluster", "op": "<=", "limit": util.SINGULAR_CLUSTER_MAX,
              "value": mc, "pass": mc <= util.SINGULAR_CLUSTER_MAX, "hard": False,
              "note": "连片 valence≠4：该区弯曲方向不可预测"})
    ar = d["area_ratio_p95"]
    # ar=None 说明整件没有「被两个面共用」的边——碎片化网格（每片独立顶点）。
    # 那是「测不了」，不是「超标」：交 defect_inv 的 fragmentation 去判。
    g.append({"gate": "density.area_ratio_p95", "op": "<=", "limit": util.AREA_RATIO_P95_MAX,
              "value": ar, "pass": None if ar is None else ar <= util.AREA_RATIO_P95_MAX,
              "hard": False,
              "note": "相邻面大小突变" if ar is not None else "无共边：碎片化，交 defect_inv"})
    cv = rep["edge_length_cv"]
    g.append({"gate": "density.edge_length_cv", "op": "<=", "limit": util.EDGE_LENGTH_CV_MAX,
              "value": cv, "pass": cv <= util.EDGE_LENGTH_CV_MAX, "hard": False,
              "note": "边长变异：顶点密度不均"})
    sf = rep.get("surface")
    if sf:
        fwd, bwd = sf["a_to_b"]["p95_h"], sf["b_to_a"]["p95_h"]
        worst = max(fwd, bwd)
        g.append({"gate": "surface.same_asset", "op": "<=", "limit": util.SURFACE_SAME_ASSET_H,
                  "value": worst, "pass": worst <= util.SURFACE_SAME_ASSET_H, "hard": False,
                  "note": f"对参考件 fwd {fwd:.3f}h / bwd {bwd:.3f}h；判是否同源，不判好坏"})
    return g


def verdict_of(gates, n_quad=None):
    """硬项红 → fail；软项红 → conditional pass；无四边面 → na；全过 → pass。

    为什么要 `na` 而不是 `pass`：纯三角件没有四边面布线，本探针的核心判据
    （翻转 / 畸变）不适用。判 pass 会误导成「布线合格」——它只是「没东西可翻」。
    全库 134 件里有 21 件是纯三角，这个区分不能丢。
    """
    hard_fail = [x for x in gates if x["pass"] is False and x["hard"]]
    soft_fail = [x for x in gates if x["pass"] is False and not x["hard"]]
    if hard_fail:
        return "fail"
    if soft_fail:
        return "conditional pass"
    if not n_quad:
        return "na"
    return "pass"


def _bt_hot_line(q):
    hot = q.get("bowtie_hot") or []
    if not hot:
        return "  蝶形热点  —"
    top = hot[:3]
    txt = "、".join(
        f"#{h['face']} {h['area_mm2']:.0f}mm²@({h['c_mm'][0]:.0f},{h['c_mm'][1]:.0f},{h['c_mm'][2]:.0f})"
        for h in top)
    return f"  蝶形热点  {txt}（面号可直接在 blender 选，坐标 mm，Y 向上）"


def _warp_line(q):
    """翘曲定位一行：折叠面（>90°）比一般翘曲（>30°）更该被看见，分开报。"""
    if not q.get("count"):
        return "  翘曲      —（无四边面）"
    bands = q.get("warp_bands") or []
    hot = sorted(bands, key=lambda b: -b["gt90"])[:3]
    where = "、".join(f"带{b['band']}×{b['gt90']}" for b in hot if b["gt90"]) or "无"
    pct = q.get("warp_fold_area_pct")
    big = q.get("warp_fold_big")
    scale = "—" if pct is None else f"面积 {pct:.2f}%"
    if big is not None:
        scale += f"、大面(>10mm²) {big} 个"
    return (f"  翘曲      max={_f(q['warp_max'], 1)}°  "
            f"折叠(>90°)={q['warp_gt90']}  翘曲(>30°)={q['warp_gt30']}  {scale}  "
            f"折叠集中在 {where}（带0=脚 … 带9=头）")


def render(rep, gates, name):
    q, s = rep["quad"], rep["singular"]
    _bp, _bb = q.get("bowtie_area_pct"), q.get("bowtie_big")
    bt_txt = f"蝶形={q.get('bowtie', 0)}" + (
        f"（{_bp:.2f}%、大面 {_bb}）" if _bp is not None else "")
    lines = [f"{name}：V={rep['verts']:,} F={rep['faces']:,}  "
             f"四边 {q['count']:,} / 三角 {rep['faces_tri']:,} / N-gon {rep['faces_ngon']:,}"
             f"（quad {rep['quad_ratio'] * 100:.1f}%）  h={rep['h_mm']:.2f}mm",
             f"  四边畸变  sj_min={_f(q['sj_min'])}  sj_p05={_f(q['sj_p05'])}  "
             f"{bt_txt}  翻转={q['flipped']}  长宽比p95={_f(q['aspect_p95'], 2)}  ",
             _bt_hot_line(q),
             f"正交p95={_f(q['ortho_cos_p95'], 3)}  角偏差p95={_f(q['angle_dev_p95'])}°  "
             f"扭转p95={_f(q['warp_p95'])}°",
             _warp_line(q),
             f"  密度      面积比p95={_f(rep['density']['area_ratio_p95'], 2)}（{rep['density']['neighbor_pairs']} 对）  "
             f"边长CV={rep['edge_length_cv']:.3f}",
             f"  奇异点    内部 {s['count']:,} 个，最大连片 {s['max_cluster']}  "
             f"（前5簇 {s['top_clusters'][:5]}）"]
    sf = rep.get("surface")
    if sf:
        lines.append(f"  对参考    fwd p95={sf['a_to_b']['p95_h']:.3f}h  "
                     f"bwd p95={sf['b_to_a']['p95_h']:.3f}h  bwd max={sf['b_to_a']['max_h']:.2f}h  "
                     f"未覆盖={sf['uncovered_ratio'] * 100:.1f}%  "
                     f"（{os.path.basename(rep.get('ref', '?'))}）")
    for g in gates:
        mark = {True: "PASS", False: "FAIL", None: " na "}[g["pass"]]
        lines.append(f"  [{mark}] {g['gate']:<26} {_f(g['value'], 6):>12}  "
                     f"({g['op']} {g['limit']})  {g.get('note', '')}")
    return "\n".join(lines)


def _f(x, nd=4):
    if x is None:
        return "—"
    return f"{x:.{nd}g}" if abs(x) < 1e-4 and x != 0 else f"{x:.{nd}f}"


def measure(path, util=None, ref=None):
    if util is None:
        import rigcheck_util as util
    t0 = time.time()
    Vv, faces = load_mesh(path)
    rep = quadq.summarize(Vv, faces)
    if ref:
        from core import proximity as prox
        Vr, Fr = load_mesh(ref)
        rep["surface"] = prox.surface_dev(Vv, faces, Vr, Fr)
        rep["ref"] = ref
    rep["file"] = path
    gates = evaluate(rep, util)
    rep["gates"] = gates
    rep["verdict"] = verdict_of(gates, rep["quad"]["count"])
    rep["sec"] = round(time.time() - t0, 1)
    return rep


def main(argv=None):
    ap = argparse.ArgumentParser(description="布线规则度探针（四边畸变/密度/奇异点）")
    ap.add_argument("mesh", nargs="*", help="一个或多个 .obj")
    ap.add_argument("--tree", default=None,
                    help="扫这棵树下的全部 *.obj（与 mesh 参数可并用）；基线就是这么跑出来的")
    ap.add_argument("--json", default="")
    ap.add_argument("--ref", default=None, help="参考件 obj：测双向表面偏差，判是否同源")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    import rigcheck_util as util
    import glob
    paths = list(a.mesh)
    if a.tree:
        paths += sorted(glob.glob(os.path.join(a.tree, "**", "*.obj"), recursive=True))
    if not paths:
        ap.error("没有输入：给若干 .obj，或 --tree <根目录>")
    out, worst = [], "pass"
    rank = {"na": 0, "pass": 0, "conditional pass": 1, "fail": 2}
    for p in paths:
        try:
            r = measure(p, util, ref=a.ref)
        except (ValueError, OSError, NotImplementedError) as ex:
            print(f"{os.path.basename(p)}: {ex}")
            return V.emit("input_error", file=p, error=str(ex))
        if not a.quiet:
            print(render(r, r["gates"], os.path.basename(p)))
        out.append(r)
        if rank[r["verdict"]] > rank[worst]:
            worst = r["verdict"]
    if a.json:
        os.makedirs(os.path.dirname(os.path.abspath(a.json)) or ".", exist_ok=True)
        write_json(a.json, out if len(out) > 1 else out[0], indent=1)
        if not a.quiet:
            print(f"json → {a.json}")
    return V.emit(worst, n=len(out), files=[r["file"] for r in out])


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio as _u8
    _u8()
    from rigcheck_util import exit_cli
    sys.exit(exit_cli(main))
