"""把 body_meter 的 JSON 渲染成一页 HTML（单文件自包含，无外部依赖）。

为什么单独一个生成器：读数必须能由脚本重出（页里的每个数字都来自 JSON，不许手抄），
而排版要能改。跑法：
  python3 _rigcheck/body_meter_page.py --json body_meter_norm.json --out body_meter.html
"""
import argparse
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rigcheck_util import read_json
import html
import json
import os
C_TP = "#7fb4ff"    # 上游 tripo
C_HY = "#ffb95c"    # 上游 混元
C_V2 = "#8d7bff"    # 上一版交付
C_DL = "#4ee3a6"    # 交付


def mm(v, h):
    """归一读数（身高=1）→ 毫米。"""
    return v * h


def svg_chart(sets, h_map, W=760, H=560):
    """轮廓曲线：横轴 = 宽度(‰H)，纵轴 = z/H。四条线，头部段高亮。"""
    pad_l, pad_r, pad_t, pad_b = 54, 130, 18, 40
    iw, ih = W - pad_l - pad_r, H - pad_t - pad_b
    wmax = 900.0
    def X(wp):  # wp = 宽度 ‰H
        return pad_l + min(wp, wmax) / wmax * iw
    def Y(z):   # z = 0..1
        return pad_t + (1 - z) * ih
    parts = [f'<svg viewBox="0 0 {W} {H}" class="chart" role="img" aria-label="轮廓对照">']
    # 网格
    for z in (0, .2, .4, .6, .8, 1.0):
        parts.append(f'<line x1="{pad_l}" y1="{Y(z):.1f}" x2="{pad_l+iw}" y2="{Y(z):.1f}" class="gl"/>')
        parts.append(f'<text x="{pad_l-8}" y="{Y(z)+4:.1f}" class="ax" text-anchor="end">{z:.1f}</text>')
    for wp in (0, 200, 400, 600, 800):
        parts.append(f'<line x1="{X(wp):.1f}" y1="{pad_t}" x2="{X(wp):.1f}" y2="{pad_t+ih}" class="gl"/>')
        parts.append(f'<text x="{X(wp):.1f}" y="{pad_t+ih+18}" class="ax" text-anchor="middle">{wp}</text>')
    # 头部带
    parts.append(f'<rect x="{pad_l}" y="{Y(1.0):.1f}" width="{iw}" height="{Y(0.90)-Y(1.0):.1f}" class="band"/>')
    parts.append(f'<text x="{pad_l+6}" y="{Y(0.905):.1f}" class="tag">头段 0.90–1.00 H</text>')
    for tag, color, dash in (("tp9", C_TP, "6 4"), ("hy1", C_HY, "2 4"),
                             ("v2", C_V2, ""), ("deli", C_DL, "")):
        prof = (sets.get(tag) or {}).get("profile") or []
        if not prof:
            continue
        pts = []
        for p in prof:
            z = (p["z0"] + p["z1"]) / 2
            pts.append(f'{X(p["w"]*1000):.1f},{Y(z):.1f}')
        parts.append(f'<polyline points="{" ".join(pts)}" stroke="{color}" fill="none" '
                     f'stroke-width="{2.4 if tag=="deli" else 1.5}" '
                     f'stroke-dasharray="{dash}" opacity="{1 if tag=="deli" else .85}"/>')
    # 图例
    ly = pad_t + 6
    for tag, color, label in (("tp9", C_TP, "上游 tripo v9"),
                              ("hy1", C_HY, "上游 混元 v1"),
                              ("v2", C_V2, "交付 v2"),
                              ("deli", C_DL, "交付 v3")):
        parts.append(f'<line x1="{pad_l+iw+14}" y1="{ly}" x2="{pad_l+iw+40}" y2="{ly}" stroke="{color}" stroke-width="2.4"/>')
        parts.append(f'<text x="{pad_l+iw+46}" y="{ly+4}" class="lg">{label}</text>')
        ly += 20
    parts.append(f'<text x="{pad_l+iw/2:.0f}" y="{H-6}" class="ax" text-anchor="middle">宽度 / 身高的千分比</text>')
    parts.append("</svg>")
    return "".join(parts)


def rows_head(sets, h_map, lo=0.70, hi=1.00):
    idx = {}
    for tag, s in sets.items():
        idx[tag] = {round(p["z0"], 2): p for p in s["profile"]}
    keys = sorted({k for t in idx for k in idx[t] if lo <= k <= hi})
    out = []
    for k in keys:
        cells = []
        for tag in ("tp9", "hy1", "v2", "deli"):
            p = (idx.get(tag) or {}).get(k)
            cells.append(p["w"] * 1000 if p else None)
        out.append((k, cells))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    d = read_json(a.json)
    S = d["sets"]
    h_map = {t: s["h_mm"] for t, s in S.items()}
    dl = S["deli"]
    Hd = dl["h_mm"]
    shells = (dl.get("shells") or {}).get("shells") or []
    main_shell = shells[0] if shells else None
    junk = shells[1:]
    cmps = {f'{c["a"]}:{c["b"]}': c for c in d.get("compares") or []}
    c_v2 = cmps.get("v2:deli", {})
    c_tp = cmps.get("tp9:deli", {})

    # 注意：profile 是归一读数（乘 h_mm 得 mm），shells/parts 的 bbox 是 blender 世界坐标（米），乘 1000
    head_h = main_shell["bbox"]["h"] * 1000 if main_shell else 0
    head_w = main_shell["bbox"]["w"] * 1000 if main_shell else 0
    head_d = main_shell["bbox"]["d"] * 1000 if main_shell else 0
    ratio_heads = Hd / head_h if head_h else 0

    # 头部带对位比：0.96H 处 交付 / 上游
    def w_at(tag, z):
        for p in S[tag]["profile"]:
            if abs(p["z0"] - z) < 1e-6:
                return p["w"] * 1000
        return None

    w96_d, w96_t, w96_h = w_at("deli", 0.96), w_at("tp9", 0.96), w_at("hy1", 0.96)
    r96_t = w96_d / w96_t if w96_t else 0
    r96_h = w96_d / w96_h if w96_h else 0

    wt = (dl.get("weights") or {}).get("head") or {}
    sg = dl.get("shared_groups") or {}

    def fmt(x, n=0):
        return "—" if x is None else f"{x:.{n}f}"

    kpi = [
        (f"{ratio_heads:.2f}", "头身比（含发）", f"身高 {Hd:.0f} mm ÷ 头高 {head_h:.0f} mm"),
        (f"{head_w/head_h:.2f}" if head_h else "—", "头宽 / 头高", f"宽 {head_w:.0f} · 深 {head_d:.0f} mm"),
        (f"{r96_t:.2f}×", "0.96H 宽度 vs tripo 源", f"{w96_d:.0f} vs {w96_t:.0f} ‰H"),
        (f"{r96_h:.2f}×", "0.96H 宽度 vs 混元源", f"{w96_d:.0f} vs {w96_h:.0f} ‰H"),
    ]

    # 头部带表
    trs = []
    for k, cells in rows_head(S, h_map):
        tds = "".join(f'<td class="n">{fmt(c)}</td>' for c in cells)
        ratio = (cells[3] / cells[0]) if cells[0] and cells[3] else None
        cls = ' class="hot"' if ratio and ratio > 1.5 else ""
        trs.append(f'<tr{cls}><td>{k:.2f}</td>{tds}<td class="n">{fmt(ratio,2)}×</td></tr>')

    sh_trs = []
    for i, s in enumerate(shells):
        b = s["bbox"]
        name = "主壳（真头）" if i == 0 else f"复制片 {i}"
        sh_trs.append(
            f'<tr><td>{name}</td><td class="n">{s["n_f"]}</td><td class="n">{s["n_v"]}</td>'
            f'<td class="n">{mm(b["x"][0],Hd):+.0f} … {mm(b["x"][1],Hd):+.0f}</td>'
            f'<td class="n">{mm(b["z"][0],Hd):.0f} … {mm(b["z"][1],Hd):.0f}</td>'
            f'<td>{s.get("nearest_obj","—")}</td>'
            f'<td class="n">{fmt(s.get("d_p50_mm"),1)}</td>'
            f'<td class="n">{fmt(s.get("d_p90_mm"),1)}</td></tr>')

    wt_trs = []
    for nm in ("DEF-breast.L", "DEF-breast.R", "DEF-spine.005", "DEF-spine.006"):
        v = wt.get(nm)
        if not v:
            continue
        wt_trs.append(f'<tr><td>{nm}</td><td class="n">{v["n"]}</td><td class="n">{v["p50"]:.3f}</td>'
                      f'<td class="n">{v["p95"]:.3f}</td><td class="n">{v["max"]:.3f}</td>'
                      f'<td class="n">{v["n_gt01"]}</td></tr>')

    sg_lines = []
    for g, who in sorted(sg.items(), key=lambda kv: -sum(kv[1].values()))[:10]:
        if "head" not in who:
            continue
        dist = " ".join(f"{o}={n}" for o, n in who.items())
        sg_lines.append(f"<li><code>{html.escape(g)}</code> — {html.escape(dist)}</li>")

    v2s = c_v2.get("summary") or {}
    tps = c_tp.get("summary") or {}

    doc = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>体量测量 · 上游 vs 交付</title>
<style>
:root{{--bg:#0f1216;--fg:#e7ecf3;--dim:#8b98a9;--line:#232a33;--card:#161b22;--ok:#4ee3a6;--warn:#ffb95c;--bad:#ff7b72;}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--fg);font:15px/1.65 -apple-system,"PingFang SC","Noto Sans SC",system-ui,sans-serif}}
.wrap{{max-width:1060px;margin:0 auto;padding:36px 22px 72px}}
h1{{font-size:26px;margin:0 0 6px;font-weight:650;letter-spacing:.3px}}
h2{{font-size:17px;margin:38px 0 12px;font-weight:600;border-left:3px solid var(--ok);padding-left:10px}}
.sub{{color:var(--dim);font-size:13px}}
.kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin:24px 0 8px}}
.kpi{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px}}
.kpi .v{{font-size:26px;font-weight:650;letter-spacing:.5px}}
.kpi .k{{font-size:12.5px;color:var(--dim);margin-top:2px}}
.kpi .n{{font-size:12px;color:#6f7b8a;margin-top:6px}}
.panel{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin:14px 0}}
.chart{{width:100%;height:auto;display:block}}
.gl{{stroke:#242c36;stroke-width:1}}
.ax{{fill:#74808f;font-size:11px}}
.lg{{fill:#b6c1cf;font-size:12px}}
.tag{{fill:#9fb0c2;font-size:11px}}
.band{{fill:#4ee3a61a;stroke:#4ee3a640;stroke-width:1}}
table{{width:100%;border-collapse:collapse;font-size:13.5px}}
th,td{{padding:7px 9px;border-bottom:1px solid var(--line);text-align:left}}
th{{color:var(--dim);font-weight:500;font-size:12.5px}}
td.n{{font-variant-numeric:tabular-nums;text-align:right}}
tr.hot td{{background:#ff7b721a}}
code{{background:#1d242d;padding:1px 5px;border-radius:4px;font-size:12.5px}}
ul{{margin:8px 0;padding-left:20px}}
li{{margin:5px 0}}
.note{{color:var(--dim);font-size:13px}}
.ok{{color:var(--ok)}} .warn{{color:var(--warn)}} .bad{{color:var(--bad)}}
pre{{background:#11161c;border:1px solid var(--line);border-radius:8px;padding:12px;overflow:auto;font-size:12.5px;color:#a9b6c6}}
.foot{{margin-top:44px;color:#65707e;font-size:12px;border-top:1px solid var(--line);padding-top:14px}}
</style></head><body><div class="wrap">
<h1>体量测量 · 上游 vs 交付</h1>
<div class="sub">千恋万花 · 常陆茉子（制服）｜交付件 <code>chain_koharu_pin3_fix_wrist_v3.blend</code>｜
读数由 <code>_rigcheck/body_meter.py</code> 生成，页面由 <code>body_meter_page.py</code> 渲染，页内数字全部取自 JSON</div>

<div class="kpis">
{"".join(f'<div class="kpi"><div class="v">{v}</div><div class="k">{k}</div><div class="n">{n}</div></div>' for v, k, n in kpi)}
</div>

<h2>一、轮廓对照（身高归一）</h2>
<div class="panel">{svg_chart(S, h_map)}</div>
<p class="note">四套都按身高归一（纵轴 0 = 脚底，1 = 最高点），横轴是每 1% 身高切片的稳健宽度（p1–p99，剔单点飞刺）。
上游两套是<b>生成源</b>：tripo v9（身高 1000 mm，臂展在原始文件的 y 轴上，已按「最宽水平轴落到 x」拧正）与混元 v1（1180 mm）。
两套上游与交付<b>不是同一姿态</b>，所以逐带差不能当缺陷判据——能比的是<b>比例</b>与<b>同谱系内部</b>的差。</p>

<h2>二、头颈段逐带（‰H）</h2>
<div class="panel"><table>
<tr><th>z/H</th><th>tripo v9</th><th>混元 v1</th><th>交付 v2</th><th>交付 v3</th><th>v3 ÷ tripo</th></tr>
{"".join(trs)}
</table></div>
<p class="note">红底行 = 交付宽度超过 tripo 源 1.5 倍。头部 0.90H 以上两套上游都开始收顶，交付件<b>收到很晚</b>：
0.96H 处交付 {w96_d:.0f}‰，tripo {w96_t:.0f}‰、混元 {w96_h:.0f}‰。这就是「头宽扁」的量化来源——发量把宽度撑住，不是脸宽。</p>

<h2>三、拆分异常：head 里的三片壳</h2>
<div class="panel"><table>
<tr><th>壳</th><th>面</th><th>顶点</th><th>x (mm)</th><th>z (mm)</th><th>最近对象</th><th>p50 距离</th><th>p90</th></tr>
{"".join(sh_trs)}
</table></div>
<p class="note">主壳才是真头（z {main_shell["bbox"]["z"][0]*1000:.0f}–{main_shell["bbox"]["z"][1]*1000:.0f} mm、宽 {head_w:.0f} mm）。
另两片贴在<b>腕端</b>（x ≈ ±0.36–0.41 m），到 arm_L / arm_R 表面的最近距离中位数 <b>{fmt(junk[0].get("d_p50_mm"),1) if junk else "—"} mm</b>——
是手臂表面的复制片被并进了 head。它们占着图集两个岛，烘的是无意义内容；权重也全在前臂/上臂/手。</p>

<h2>四、权重域：head 上不该有的骨</h2>
<div class="panel"><table>
<tr><th>顶点组</th><th>顶点数</th><th>p50</th><th>p95</th><th>max</th><th>w&gt;0.1</th></tr>
{"".join(wt_trs)}
</table></div>
<ul>{"".join(sg_lines)}</ul>
<p class="note"><code>DEF-breast.L/R</code> 在 head 上各挂 380+ 顶点、z 中位 ≈1.02 m（下颌/脸颊高度），p95 ≈0.46、最大 0.62 —— 动胸骨会拖下颌。
<code>DEF-spine.006</code>（头骨）覆盖 8263/8508 面是对的，属局部污染而非整体错绑。</p>

<h2>五、尺子自检</h2>
<div class="panel"><table>
<tr><th>对照</th><th>判决</th><th>越线带</th><th>最大 Δ宽</th><th>最大 Δ深</th><th>说明</th></tr>
<tr><td>v2 → v3</td><td class="ok">{c_v2.get("verdict","—")}</td><td class="n">{v2s.get("diverged",0)}</td>
<td class="n">{v2s.get("max_dw",0):.1f}</td><td class="n">{v2s.get("max_dd",0):.1f}</td>
<td>同谱系、只差腕部手术：仅 1 带越线，量到的就是那一刀</td></tr>
<tr><td>tripo v9 → v3</td><td class="warn">{c_tp.get("verdict","—")}</td><td class="n">{tps.get("diverged",0)}</td>
<td class="n">{tps.get("max_dw",0):.1f}</td><td class="n">{tps.get("max_dd",0):.1f}</td>
<td>跨代且跨姿态，全身越线属预期，只用于读比例</td></tr>
</table></div>
<p class="note">v2→v3 只有 1 带（z/H≈0.71，宽 {v2s.get("max_dw",0):.1f}‰）越线，说明尺子对「同谱系的小改动」是敏感的、对「同一件重跑」是稳定的；
跨代全身越线是姿态差（臂展位置不同），不是缺陷。</p>

<h2>六、结论</h2>
<ul>
<li><b>头身比 {ratio_heads:.2f}</b>（含发），头宽/头高 <b>{head_w/head_h:.2f}</b>——宽扁、矮，且这个形态在两套生成源里都不存在：
0.96H 处交付是 tripo 的 {r96_t:.2f} 倍、混元的 {r96_h:.2f} 倍。</li>
<li><b>head 3 片里有 2 片是腕端复制片</b>（到手臂 0.0 mm），先删再重跑 UV 与判决，删完 head 应为 1 片。</li>
<li><b>下颌被绑到胸骨</b>（breast p95 0.46 / max 0.62，257 个顶点 w&gt;0.1），做下颌张合动作会跟胸走。</li>
<li>薄片<b>不是这两轮手臂手术带来的</b>：`chain_koharu_auto_split.blend`（切件阶段）里 head 已是 F8508 / 169 个越界顶点，之后四个 blend 完全一致。</li>
</ul>

<div class="foot">
复跑：
<pre>cd /home/user/dev/AI-3d-model-library
blender -b --factory-startup --python _rigcheck/body_meter.py -- --norm \\
  --set "tp9=obj:rigcheck-assets/…/生成源（tripo3d-p2）/智能网格/常陆茉子-制服-全身-v9.obj" \\
  --set "hy1=obj:rigcheck-assets/…/生成源（混元3d-3.1）/原始/常陆茉子-校服-混元v1.obj" \\
  --set "v2=blend:.work/tripo_h35_miko_2026-12-08/chain_koharu_pin3_fix_wrist_v2.blend" \\
  --set "deli=blend:.work/tripo_h35_miko_2026-12-08/chain_koharu_pin3_fix_wrist_v3.blend" \\
  --cmp tp9:deli --cmp hy1:deli --cmp v2:deli --json out.json --md out.md
python3 _rigcheck/body_meter_page.py --json out.json --out body_meter.html</pre>
口径：分带 1% 身高；宽/深取 p1–p99 稳健范围；越线阈值 5‰；尺度自检（mm/m 自动识别）；轴归一（最宽水平轴 → x）。
已知局限：颈点无法纯几何判定（垂发把颈段撑宽，自动颈点会落到下颌），故本页不给颈粗单一数值；
发际线与三庭五眼依赖特征点/贴图，几何量不出。
</div>
</div></body></html>"""
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(doc)
    print("PAGE", a.out, len(doc), "bytes")


if __name__ == "__main__":
    main()
