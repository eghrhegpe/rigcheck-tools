"""rigfit.py — 绑前适配度预检：这份网格进 S2（绑定）前会撞哪堵墙

    python _rigcheck\\run.py rigfit x.obj [--bones 150]
    python _rigcheck\\run.py rigfit x.glb [--tier pc]

为什么单写一个：AGENTS 说「绑不动先查规格，别先查权重」，可这套规格散在四处——
面数预算在 budget（只吃 asset.json）、焊接三数在 obj_peek、结构/权重判定在 glb_gate、
UV 路线判据在 602/603。生成件进门时四样都得看，没人拦着你漏看。
本命令合成一次预检：逐项 过/注意：/超 + 判定 + 动作清单，判据全部来自已实测的墙
（002 预算档位 / 400·600 焊接 / 601 heat 全零 / 耀星「有权重禁焊」）。只预检，不修。
"""
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

# 判据版本：改本文件的预检门槛（或它引用的 BUDGET_TIERS/RATIO_BAND_*）必须 +1，
# 否则 --json 读数的判词会在阈值改动后静默过期（docs/738 方案 A、R41-F2）。
RIGFIT_REV = 1


def _facing_row_plain(fr, path):
    """朝向预检行（level/判定逻辑与旧版完全一致，仅把术语详情翻成人话）。"""
    front = fr["front"]
    h = front[::-1] if str(front)[:1] in ("+", "-") else str(front)
    frame_zh = "OBJ 文件本地坐标，Y 轴向上" if fr.get("frame") == "file" else "导入后场景坐标"
    lv = "OK" if fr["confidence"] == "HIGH" else "WARN"
    det = (f"面朝 {front}（正脸在 {h} 侧外法线方向，{frame_zh}；左右镜像重合 {float(fr.get('mirror_iou') or 0):.0%}，"
           f"左右轴把握 {fr['axis_confidence']}、正反把握 {fr['sign_confidence']} → 总 {fr['confidence']}）")
    act = ("" if fr["confidence"] == "HIGH" else
           f"正反方向把握非高，别只看标签：run.py objface \"{path}\" --render <目录> 出两张图看哪张是正脸，"
           "或绑骨后用 facing.py 按脚尖朝向复核")
    return lv, det, act


def _fmt_ratio(r: float) -> str:
    return f"{r:,.0f}"


def fit_obj(path: str, bones: int | None = None, intent: str = "bind", readout: dict | None = None):
    """OBJ：纯 Python（复用 obj_peek 的解析与焊接模拟）。返回 (rows, verdict)。

    readout 是 g1gate 已算好的共享读数：{"peek": obj_peek.peek(...), "parts": part_peek.analyze(...)}。
    给了就只消费，不再重复解析；单独跑 rigfit 时可省略，行为与旧版一致。
    """
    from diagnostics.probes.obj_peek import peek
    from rigcheck_util import (BUDGET_TIERS, BONES_MIN, _ratio_band, RATIO_BAND_DOABLE, RATIO_BAND_HARD_SPLIT,
                               S3_COMPONENT_GATE, S3_WELDED_OK_GATE, face_pressure)

    _ro = readout or {}
    _topo = _ro.get("topo")
    p = _ro.get("peek")
    if p is None:
        p = peek(path)
    tri = p["tri_equiv"]
    rows, worst = [], "OK"

    def row(level, title, detail, action=""):
        nonlocal worst
        rows.append((level, title, detail, action))
        worst = {"OK": worst, "WARN": "BLOCKED" if worst == "BLOCKED" else "WARN",
                 "BLOCKED": "BLOCKED"}[level]

    # ① 面数预算（生成件目标一般是 pc；mobile 顺带报）
    marks = []
    for tier in ("pc", "mobile"):
        lim = BUDGET_TIERS[tier]["tri"]
        marks.append(f"{tier} {lim:,} {'过' if tri <= lim else '超'}")
    lv, note, act = face_pressure(tri, intent)
    row(lv,
        "面数", f"三角≈{tri:,}（面 {p['faces']:,} = 三角 {p['arity'].get('3', 0):,} + 四边 {p['arity'].get('4', 0):,}）｜"
                + " / ".join(marks) + (f"｜{note}" if note else ""),
        act)

    # ② 面骨比预测（骨数还不存在，按目标骨架估；@pc 档目标骨数、@合规下限各报一档）
    bl = (bones,) if bones else (BUDGET_TIERS["pc"]["bones"], BONES_MIN)
    est = "｜".join(f"@{b}骨={_fmt_ratio(tri / b)}（{_ratio_band(tri / b)}）" for b in bl)
    r60 = tri / (bones or BONES_MIN)
    row("BLOCKED" if r60 > RATIO_BAND_HARD_SPLIT else ("WARN" if r60 > RATIO_BAND_DOABLE else "OK"),
        "面骨比", f"预测 {est}",
        "" if r60 <= RATIO_BAND_DOABLE else (f">{RATIO_BAND_HARD_SPLIT:,} 绑不动这块面——先减面" if r60 > RATIO_BAND_HARD_SPLIT
                                else f">{RATIO_BAND_DOABLE:,} 硬分段必现——预算二级骨链或接受 known_limits"))

    # ③ 焊接（连通块 / 重合顶点；焊接模拟已内建在 peek 里）
    if p["components"] > S3_COMPONENT_GATE:
        wc, wb = p["weld_components"], p["weld_boundary_edges"]
        cut = 100 * (1 - wb / p["boundary_edges"]) if p["boundary_edges"] else 0
        if wc <= S3_WELDED_OK_GATE:
            row("BLOCKED", "焊接",
                f"未焊：连通块 {p['components']:,}（<{S3_COMPONENT_GATE} 点碎块 {p['comp_lt_100']} 个）、"
                f"重合顶点 {p['dup_verts']:,}、边界边 {p['boundary_edges']:,}",
                f"先焊：模拟 0.1mm 合并后 {wc} 块、边界边 -{cut:.0f}% → 焊有效；焊完重跑本命令再谈绑骨")
        else:
            row("BLOCKED", "焊接",
                f"未焊且焊不动：连通块 {p['components']:,}，模拟 0.1mm 合并后仍 {wc:,} 块",
                "焊救不了（缝是拓扑不是输出端）——回生成端降件数/重出")
    else:
        row("OK", "焊接", f"连通块 {p['components']}（最大块 {p['largest_comp_pct']}%）、"
                          f"边界边 {p['boundary_edges']:,}、非流形边 {p['nonmanifold_edges']}")

    # ④ UV（决定 S5 走哪条路；岛数闸门 602/106）
    # g1gate 已单独出 UV 行，传 skip_uv=True 可省掉重复 parse + 岛数（大 UV 件约 0.8s）。
    if not _ro.get("skip_uv"):
        if p["uv"] == 0:
            row("WARN", "UV", "0 条 vt（零 UV 生成件）",
                "贴图优先由生成端解决（602/603）；本地只做 AO/修色，反投受岛数闸门（>200 岛不做）")
        else:
            det = f"{p['uv']:,} 条 vt" + ("；mtllib 引用了贴图" if p["mtllib"] else "")
            lvl = "OK"
            try:
                from tools.uv import uv_peek
                from rigcheck_util import UV_ISLAND_GATE, load_obj_faces
                _uv = _ro.get("uv")
                if _uv:
                    isl_raw, isl = _uv["raw"], _uv["weld"]
                else:
                    fv, fvt, vt, n_v, _mtl, _tex = uv_peek.parse_uv(path)
                    isl_raw = uv_peek.uv_island_count(fv, fvt, vt, n_v)
                    # R38-F57：闸门认**焊后**口径（docs/723）——传 0.1mm weld_remap，别拿原始索引
                    # 口径判：未焊件同坐标重复顶点把岛数切碎虚高，会与 uv_peek 的结论相反。
                    try:
                        _weld = _topo.remap if _topo is not None else load_obj_faces(path)[3]
                        isl = uv_peek.uv_island_count(fv, fvt, vt, n_v, weld_remap=_weld)
                    except Exception:
                        isl = isl_raw
                det += f"；UV 岛 {isl:,}" + (f"（焊后；原始 {isl_raw:,}）" if isl != isl_raw else "")
                if isl > UV_ISLAND_GATE:
                    lvl = "WARN"
                    det += f"（> {UV_ISLAND_GATE} 禁采样型取色/反投，AGENTS 岛数闸门）"
            except Exception as e:
                det += f"；岛数判据异常 {type(e).__name__}"
            row(lvl, "UV", det,
                "岛数超闸门：不做岛选拆件/反投烘贴图（602/106）；贴图走生成端 / G2 网页贴图（G2 网页贴图）" if lvl == "WARN" else "")
    # ⑤ 翻面 / 薄片（400/600 的体检项，绑骨摆动时会暴露）
    if p["flip_edges"] or p["sheet_comps"] or p["neg_vol_comps"]:
        row("WARN", "翻面/薄片",
            f"绕向冲突边 {p['flip_edges']}、负体积块 {p['neg_vol_comps']}、零体积薄片块 {p['sheet_comps']}"
            + ("（裙片/发片：单面无厚度，摆动露背面）" if p["sheet_comps"] else ""),
            "焊后仍非流形/翻面的话用 mesh_render --weld 目检")

    # ⑥ 材质外挂
    if p["mtllib"] and not os.path.exists(os.path.join(os.path.dirname(os.path.abspath(path)), p["mtllib"])):
        row("WARN", "材质", f"mtllib 引用的 {p['mtllib']} 不存在",
            "零材质件喂贴图工具没着落（芳乃 400 实测）；重导出时把 MTL+PNG 一起带")

    # ⑦ 朝向（无骨架几何判据：镜像拟合轴 + 前后平侧投票，见 obj_facing.py / docs/183）
    # 2026-12-06：朝向与关节带共用同一份点云，避免同一 OBJ 再各读一遍。
    _cloud = None
    _geom = None
    try:
        from tools.geometry import obj_facing
        _cloud = obj_facing.load_cloud(path, topo=_topo)
        fr = obj_facing.analyze(path, cloud=_cloud, return_geom=True)
        _geom = fr.pop("_geom", None)
        if not fr.get("ok"):
            row("WARN", "朝向", f"判不出：{fr.get('reason')}", "跑 run.py objface --render 出两候选图目检")
        else:
            lv, det, act = _facing_row_plain(fr, path)
            row(lv, "朝向", det, act)
    except Exception as e:  # 判据挂了不该拖垮整张预检表
        row("WARN", "朝向", f"判据异常 {type(e).__name__}: {e}", "")

    # ⑧ 关节带布线（002 §三 的可测化：quad 流连通/密度，见 joint_loops.py）
    try:
        from joint import joint_loops
        jr = joint_loops.analyze(path, cloud=_cloud, geom=_geom)
        if not jr.get("ok"):
            row("WARN", "关节带", f"判不出：{jr.get('reason')}", "")
        else:
            bad = [j for j in jr["joints"] if j["verdict"] == "WARN"]
            det = "｜".join(f"{j['joint']} quad {j.get('quad_ratio', 0):.0%}/"
                            f"密度 {j.get('density_pts_per_pctH', '—')}" for j in jr["joints"][:3])
            row("OK" if not bad else "WARN", "关节带",
                f"全局四边面 {jr['quad_global_pct']}%，最差档 {jr['worst']}｜{det}",
                ("带内 quad 流断裂/过稀：绑骨前先 remesh 或给该关节补二级骨链（173/174）"
                 if bad else "『≥3 圈循环边』的圈数需边环游走才能数，本行只判连通性与密度"))
    except Exception as e:
        row("WARN", "关节带", f"判据异常 {type(e).__name__}: {e}", "")

    # ⑨ 逐件健康（part_peek 已判：薄壳/负体积/碎/开壳/非流形，按件汇总）
    try:
        pa = (readout or {}).get("parts")
        if pa is None:
            from core import part_peek
            pa = part_peek.analyze(path)
        ps = pa.get("parts", [])
        sus = [q for q in ps if q.get("suspect")]
        if sus:
            cats = {}
            for q in sus:
                for w in q["suspect"].split():
                    k = "".join(ch for ch in w if not ch.isdigit() and ch not in "%")
                    cats[k] = cats.get(k, 0) + 1
            detail = f"可疑件 {len(sus)}/{len(ps)}（" + " ".join(f"{k}{v}" for k, v in cats.items()) + "）"
            row("WARN", "逐件健康", detail,
                "裙片/发片薄壳属正常（mesh_render/变体页确认）；结构性开壳/碎件回生成端局部重建")
        else:
            row("OK", "逐件健康", f"{len(ps)} 件全部健康（无可疑件）")
    except Exception as e:
        row("WARN", "逐件健康", f"判据异常 {type(e).__name__}: {e}", "")

    size = p["size_m"]
    return rows, worst, f"{os.path.basename(path)}（{p['mb']} MB）尺寸 span={size}m"


def fit_glb(path: str, tier: str = "pc"):
    """GLB：复用 glb_gate 的解析与结构判定（纯 Python，不开 Blender）。"""
    from tools.glb import glb_gate
    from rigcheck_util import BUDGET_TIERS, _ratio_band, RATIO_BAND_DOABLE, RATIO_BAND_HARD_SPLIT

    g = glb_gate.gate(path)
    tri, joints = g.get("triangles", 0), g.get("joints", 0)
    rows, worst = [], "OK"

    def row(level, title, detail, action=""):
        nonlocal worst
        rows.append((level, title, detail, action))
        worst = {"OK": worst, "WARN": "BLOCKED" if worst == "BLOCKED" else "WARN",
                 "BLOCKED": "BLOCKED"}[level]

    # ① glb_gate 的结构/权重判定直接搬（FAIL→BLOCKED，WARN→WARN）
    for f in g.get("findings", []):
        if f["level"] == "INFO":
            continue
        row("BLOCKED" if f["level"] == "FAIL" else "WARN", f["code"], f["msg"])

    # ② 面骨比（已绑件是实测值，不是预测）
    if joints:
        r = tri / joints
        row("BLOCKED" if r > RATIO_BAND_HARD_SPLIT else ("WARN" if r > RATIO_BAND_DOABLE else "OK"),
            "面骨比", f"实测 {tri:,}/{joints} = {_fmt_ratio(r)}（{_ratio_band(r)}）",
            "" if r <= RATIO_BAND_DOABLE else "硬分段/绑不动——known_limits 或回生成端减面")

    # ③ 预算档位
    lim = BUDGET_TIERS[tier]["tri"]
    blim = BUDGET_TIERS[tier]["bones"]
    over = []
    if tri > lim:
        over.append(f"三角 {tri:,} > {lim:,}")
    if blim and joints and joints < blim:
        over.append(f"骨 {joints} < {blim}")
    row("WARN" if over else "OK", f"预算 tier={tier}",
        "；".join(over) if over else f"三角 {tri:,}/{lim:,} 过，骨 {joints}/{blim or '—'} 过"
        + (f"，表情 {g.get('morph_targets', 0)}" if g.get("morph_targets") else ""))

    # ④ 有权重 → 拓扑冻结（AGENTS 耀星教训，绑前/贴图前都该被提醒）
    if g.get("has_WEIGHTS_0") or g.get("skins"):
        row("OK", "拓扑冻结",
            f"已绑（skin {g.get('skins', 0)} 组 / joints {joints}"
            f" / 权重和异常行 {g.get('weight_sum_bad_rows', 0)}）",
            "注意： 有权重禁止焊/改拓扑（跨壳共位点焊了=撕，耀星实测）；要动拓扑先重刷权重+重测")

    h = g.get("height")
    head = f"{os.path.basename(path)}（{g.get('bytes', 0) / 1048576:.1f} MB）"
    if h:
        head += f"高度≈{h}m｜动画 {len(g.get('animations', []))} 条"
    return rows, worst, head


def fit(path: str, bones: int | None = None, tier: str = "pc", intent: str = "bind",
        readout: dict | None = None):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".obj":
        return fit_obj(path, bones, intent, readout=readout)
    if ext == ".glb":
        return fit_glb(path, tier)
    if ext == ".blend":
        raise SystemExit("blend 走 run.py audit（错绑/硬分段）+ budget（asset.json），rigfit 不开 Blender 读 blend")
    raise SystemExit(f"不认识的类型 {ext}：rigfit 吃 .obj / .glb")


def render(rows, verdict, header):
    lines = [f"== rigfit {header} =="]
    mark = {"OK": "√", "WARN": "!", "BLOCKED": "×"}   # GBK 控制台没有 过注意：，用这几个
    for lv, title, detail, action in rows:
        lines.append(f" {mark[lv]} {title:8s} {detail}")
        if action:
            lines.append(f"     -> {action}")
    n_bad = sum(1 for lv, *_ in rows if lv == "BLOCKED")
    n_warn = sum(1 for lv, *_ in rows if lv == "WARN")
    tail = "可以进绑定" if verdict == "OK" else (
        f"{n_bad} 项必修 / {n_warn} 项提醒——先做 -> 动作再往下走")
    lines.append(f"判定 {verdict}（{tail}）")
    return "\n".join(lines)
