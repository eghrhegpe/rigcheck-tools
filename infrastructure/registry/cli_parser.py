# -*- coding: utf-8 -*-
"""cli_parser.py — `run.py` CLI 声明单源（build_parser + `_parse_*` 分组）。

从 `run.py` 抽出（2026-12-19，编排收敛第一刀）：run.py 只保留薄 `build_parser()` 兼容门面，
解析器构建与 100+ 子命令/参数声明集中在这里。处理函数通过 `commands` 映射注入，
不在本模块 import run.py，避免循环依赖；`subcommands.py` 直接用 AST 扫描本文件的
`add_parser` / `set_defaults` 作为全仓子命令表唯一事实源。
"""
from __future__ import annotations
import os as _boot_os, sys as _boot_sys  # noqa: E402  path bootstrap
_boot_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _boot_ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _boot_ROOT)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402

import argparse
import os
import sys
import tempfile
from pathlib import Path

HERE = TOOL_REPO_ROOT

from rigcheck_util import BUDGET_TIERS, BONES_MIN, MAIN_REPO_NAME, VOLUME_ASSETS, default_asset_root, get_roots, REPO_ROOT  # noqa: E402
ROOT = REPO_ROOT
from infrastructure.registry.pipeline_spec import DELIVER_STEPS  # noqa: E402


def build_parser(commands):
    """全部子命令的 argparse 定义（从 main 里抽出：1105 行的 main 里 1080 行是这个）。

    纯声明，不含任何执行逻辑；main 只负责 parse + 分派。
    """
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-v", "--verbose", action="store_true", help="打印子进程全部输出")
    common.add_argument("--no-cache", action="store_true",
                        help="关掉判词缓存（工作树没动也强制重跑）")

    ap = argparse.ArgumentParser(prog="run.py", description="3D 资产出库链路编排", parents=[common])
    sub = ap.add_subparsers(dest="cmd", required=True)

    _parse_gate(sub, common, commands)
    _parse_bind(sub, common, commands)
    _parse_skirt(sub, common, commands)
    _parse_tex(sub, common, commands)
    _parse_deliver(sub, common, commands)
    _parse_docs(sub, common, commands)
    _parse_render(sub, common, commands)
    _parse_misc(sub, common, commands)

    return ap


def _add_asset_root(p, help_text):
    """资产根参数统一入口：默认值来自 rigcheck_util.default_asset_root() 单源。"""
    p.add_argument("--root", default=str(default_asset_root()), help=help_text)


def _add_json_file(p, help_text="机读读数写到指定 json"):
    """统一的 --json 落盘参数（dest=json_out，默认不写）。"""
    p.add_argument("--json", dest="json_out", default=None, help=help_text)



def _parse_gate(sub, common, commands):
    """gate —— 26 个命令的声明（从 build_parser 按域切出，纯搬家）。"""
    g = sub.add_parser("gate", help="GLB 结构闸门（可选并联形态键探针：--morph-expect）", parents=[common])
    g.add_argument("path", nargs="?", default=".")
    g.add_argument("--out")
    g.add_argument("--morph-expect", default="",
                   help='并联形态键探针：name=key1,key2;name2=key（给了才跑；空=只跑结构闸门）')
    g.set_defaults(func=commands["cmd_gate"])

    u = sub.add_parser("audit", help="权重硬分段/错绑体检", parents=[common])
    u.add_argument("--blend", required=True)
    u.add_argument("--tol", type=float, default=0.08)
    u.add_argument("--out", help="机读读数落盘路径（可选）：两份，<out>.weight.json / <out>.misbind.json（R43-F7）")
    u.set_defaults(func=commands["cmd_audit"])

    na = sub.add_parser("normals", help="布片朝向体检：整片翻面 / 片内局部翻面 / 重复面（docs/780）",
                        parents=[common])
    na.add_argument("--blend", required=True)
    na.add_argument("--out", default=None)
    na.add_argument("--fix-consistency", dest="fix_consistency", action="store_true",
                    help="recalc_face_normals 统一片内绕序（不改整片朝向）")
    na.add_argument("--fix-flip", dest="fix_flip", default=None, help="修复后另存路径")
    na.add_argument("--strict", action="store_true", help="有 FLIPPED/DOUBLE ⇒ 退出码 3")
    na.set_defaults(func=commands["cmd_normals"])

    bs = sub.add_parser("solid", help="广义缠绕数判「骨在皮里」：开口/多层/自交三角汤也成立（docs/778）",
                        parents=[common])
    bs.add_argument("--blend", required=True)
    bs.add_argument("--out", default=None)
    bs.add_argument("--strict", action="store_true", help="有 OUT/THIN ⇒ 退出码 3")
    bs.set_defaults(func=commands["cmd_solid"])

    bc = sub.add_parser("cover", help="骨周围有没有皮：方位分桶数覆盖率（docs/782，能判单层壳）",
                        parents=[common])
    bc.add_argument("--blend", required=True)
    bc.add_argument("--out", default=None)
    bc.add_argument("--bins", type=int, default=0, help="方位桶数（默认 12）")
    bc.add_argument("--radius", type=float, default=None, help="固定半径 mm（默认按骨长自适应）")
    bc.add_argument("--isolate", default=None, help="只判该区间：leg.L / arm.R / hand.L")
    bc.add_argument("--strict", action="store_true",
                    help="有 OUT/THIN ⇒ 退出码 3（R46-F20：help 早已承诺但 parser 没注册、cmd 不下传，"
                         "同族 six 件 inside/weights 都有，补上）")
    bc.set_defaults(func=commands["cmd_cover"])

    vc = sub.add_parser("viewcompare", help="多版对比拼图：参考图顶行 + 每版一行（`view_compare.py` 的唯一入口）",
                        parents=[common])
    vc.add_argument("--models", nargs="*", default=[])
    vc.add_argument("--glob", default="")
    vc.add_argument("--ref-front", default="")
    vc.add_argument("--ref-auto", action="store_true", help="按资产槽位自动选参考：三视图输入源 → 权威源立绘（不读已退役的整件三视图/）")
    vc.add_argument("--ref-back", default="")
    vc.add_argument("--outdir", required=True)
    vc.add_argument("--views", default="front,back,right", help="side 会归一为 right")
    vc.add_argument("--mode", default="tex", choices=["tex", "gray"])
    vc.add_argument("--size", type=int, default=1024, help="单格边长；12-07 统一长边 1024")
    vc.add_argument("--front-axis", default="")
    vc.set_defaults(func=commands["cmd_viewcompare"])

    gd = sub.add_parser("guard", help="仓库级守卫编排：文档/入口/工具/口径（docs/796）",
                        parents=[common])
    gd.add_argument("--fast", action="store_true", help="跳过慢检查（toollint/docslint）")
    gd.add_argument("--only", default=None, help="逗号分隔：entry,spec,docs,tools")
    gd.set_defaults(func=commands["cmd_guard"])

    sp = sub.add_parser("spec", help="判据口径唯一出口：脚本常量 + 权威文档（docs/795）",
                        parents=[common])
    sp.add_argument("--md", action="store_true", help="输出 markdown 表")
    sp.add_argument("--check", action="store_true", help="查非权威文档里的阈值复述 + 常量名错值")
    sp.add_argument("--selfcheck", action="store_true", help="自检：每个判据抽一个阈值 +1，必须被检出")
    sp.set_defaults(func=commands["cmd_spec"])

    sg = sub.add_parser("splitgate", help="拆分形态门禁：绑定件/成品必须部件拆分（权威 docs/793）",
                        parents=[common])
    sg.add_argument("path", help=".blend 或 .glb")
    sg.add_argument("--strict", action="store_true", help="逐件都必须带绑定，不许豁免")
    sg.add_argument("--use-tier", default="full_swap",
                    help="用途档位：full_swap（默认，须部件拆分）/ fixed_outfit（固定服装："
                         "拆件形态 G1–G4/G6 只记录不拦，判词 SPLIT_NA_TIER；G5/拓扑仍硬）")
    sg.add_argument("--out", default=None)
    sg.set_defaults(func=commands["cmd_splitgate"])

    pg = sub.add_parser("bindgate", help="绑定闸门：分件占比/heat 覆盖/死骨/单骨吞权重（docs/1003）",
                        parents=[common])
    pg.add_argument("--blend", required=True)
    pg.add_argument("--json", default=None)
    pg.add_argument("--max-share", dest="max_share", type=float, default=None)
    pg.add_argument("--min-cov", dest="min_cov", type=float, default=None)
    pg.add_argument("--min-move-mm", dest="min_move_mm", type=float, default=None)
    pg.add_argument("--min-moved-verts", dest="min_moved_verts", type=int, default=None)
    pg.add_argument("--max-owner", dest="max_owner", type=float, default=None)
    pg.add_argument("--probe-bones", dest="probe_bones", default=None)
    # G8 真实 clip 逐件参与度（2026-12-07）：默认开；--clip-check 0 关；--clip-pick 指定几段
    pg.add_argument("--clip-check", dest="clip_check", default=None)
    pg.add_argument("--clip-pick", dest="clip_pick", default=None, help="逗号分隔的 action 名")
    pg.add_argument("--clip-step", dest="clip_step", type=int, default=None)
    pg.add_argument("--clip-max", dest="clip_max", type=int, default=None)
    pg.add_argument("--clip-dead", dest="clip_dead", type=float, default=None)
    # 形变模型自报（ADR §二十.11）：bbone（默认，按作者骨架测）/ lbs（折叠 B-Bone 段，等于 glTF/引擎）
    pg.add_argument("--deform-model", dest="deform_model", default=None,
                    choices=["bbone", "lbs"], help="除错口径；lbs 会把 B-Bone 多段骨折成单段再测")
    pg.add_argument("--hair-arm-exempt", dest="hair_arm_exempt", default=None,
                    choices=["auto", "0", "1"],
                    help="G7：长发件与臂骨无权重往来时，手臂格的 hair 变号记为姿势碰撞（默认不启用）")
    pg.add_argument("--probe-empty", dest="probe_empty", default=None,
                    help="G3 资产级豁免：这些探针骨本来就没几何（如半身像无手臂），记 SKIP 不判死")
    pg.add_argument("--g6-shadow-refine", dest="g6_shadow_refine", type=int, default=None,
                    help="G6 影子验证：固定网格外额外补点预算（默认 0 关闭；只写 g6.shadow，不改正式判词）")
    pg.add_argument("--g6-shadow-mode", dest="g6_shadow_mode", default=None,
                    choices=["legacy", "v1", "risk", "v2", "uniform", "sobol", "direct"],
                    help="G6 影子补点策略（默认 risk）")
    pg.add_argument("--torso-skin", dest="torso_skin", default=None, choices=["warn", "fail"],
                    help="G6t 里 skin 越线：warn=打印读数但不影响判词（默认），fail=判红")
    pg.add_argument("--torso-classes", dest="torso_classes", default=None,
                    help="G6t 类别口径（默认 cloth；cloth,skin 时把脊柱弯折下的皮肤也纳入）")
    pg.add_argument("--union", dest="union", default=None, choices=["0", "1", "auto", "all"],
                    help="并集口径：全资产同类件的边合成一套 p99.9/尖刺（拆件前后可比，ADR §二十.24）")
    pg.add_argument("--no-section", dest="no_section", action="store_true",
                    help="判红不自动出横切面图（默认 G6t FAIL 时出 *_section.png）")
    pg.add_argument("--section-matrix", choices=["0", "1"], default=None,
                    help="失败时是否生成切面矩阵；不改变判词或 JSON")
    pg.add_argument("--register", default=None, help="把 verdict/motion_smoke 落进 asset.json 的 checks.bindgate（U3 准入证据）")
    pg.set_defaults(func=commands["cmd_bindgate"])

    se = sub.add_parser("section", help="横切面对比：同一刀切两版权重/骨架，出一张左右对照图（ADR §二十.15）",
                        parents=[common])
    se.add_argument("--a", required=True, help="A 版 blend（通常是作者骨架原样）")
    se.add_argument("--b", required=True, help="B 版 blend（通常是折段/平滑后）")
    se.add_argument("--part", default="cloth_top")
    se.add_argument("--z", type=float, required=True, help="水平切割面高度（世界坐标 z）")
    se.add_argument("--bone", default="", help="摆哪根骨；空=rest")
    se.add_argument("--deg", type=float, default=0.0)
    se.add_argument("--out", required=True, help="输出合成图路径（png）")
    se.add_argument("--label-a", default="A")
    se.add_argument("--label-b", default="B")
    se.add_argument("--collapse-b", action="store_true", help="B 版先把多段 B-Bone 折成单段")
    se.add_argument("--scale", type=float, default=0.34, help="正交相机宽度（米）")
    se.add_argument("--px", type=int, default=620)
    se.add_argument("--hot", action="store_true", help="把 ratio>--hot-thr 的热边描成红线（单张也能看出撕在哪）")
    se.add_argument("--hot-thr", dest="hot_thr", type=float, default=2.5)
    se.set_defaults(func=commands["cmd_section"])

    pv = sub.add_parser("views", help="视觉联审：姿态矩阵×视角×热力 → 一格一标题的对照表（docs/1003）",
                        parents=[common])
    pv.add_argument("--blend", required=True)
    pv.add_argument("--outdir", required=True)
    pv.add_argument("--tag", default="views")
    pv.add_argument("--preset", default="arms", choices=["arms", "probe", "parts"])
    pv.add_argument("--states", default=None,
                    help="自定义姿态：骨名[=标签]:ax:az,...（逗号分隔）。preset 的骨名是硬编码 DEF-*，"
                         "同源带骨件（L_CalfTwist01 一类）用它取不了证")
    pv.add_argument("--views", default="front,side", help="逗号分隔：front/side/back/left/right/q34")
    pv.add_argument("--res", default="1024x1024", help="单格画布；12-07 统一单帧 1024²")
    pv.add_argument("--heat", action="store_true", help="热力着色（口径由 --heat-mode 定）")
    pv.add_argument("--heat-max", dest="heat_max", type=float, default=0.0,
                    help="0=自动（按跨状态峰值向上取整）；给数=固定量程 mm")
    pv.add_argument("--heat-mode", dest="heat_mode", default="stretch",
                    choices=["stretch", "disp"],
                    help="stretch=边长伸长（对刚体免疫，与 glb_probe 的 gt_edge 同口径，默认）；"
                         "disp=旧的相对 rest 位移（恒等于 2L·sin(θ/2)，只作对照）")
    pv.add_argument("--gate-mm", dest="gate_mm", type=float, default=0.0,
                    help="超线阈值；0=按 9mm/1m 身高自动（与 glb_probe 同源）")
    pv.add_argument("--no-sheet", dest="no_sheet", action="store_true")
    pv.add_argument("--bones", default=None,
                    help="骨架示意图：骨名逗号分隔或 all（DEF-*），叠在网格上；真值件请显式点名")
    pv.add_argument("--xray", action="store_true",
                    help="X 光：皮半透 + 骨不透明两遍合成（骨架示意图必开，否则骨被皮挡住）")
    pv.add_argument("--xray-alpha", dest="xray_alpha", type=float, default=0.25)
    pv.add_argument("--isolate", default=None, help="按件名前缀隔离（隐藏其余件）")
    pv.add_argument("--weight-bones", dest="weight_bones", default=None,
                    help="权重归属染色：按主导骨上色（骨名逗号分隔，第 1 个当灰色兜底）；"
                         "回答「这块头发跟哪根骨」，热力图答不了")
    pv.add_argument("--cross-mask", dest="cross_mask", default=None,
                    help="穿插取证染色：\"A前缀,B前缀\"，A=青、B=灰、B 真穿透 A 的顶点标红")
    pv.add_argument("--isolate-bone", dest="isolate_bone", default=None,
                    help="按骨权重切局部网（单件资产唯一可行的隔离），骨名逗号分隔")
    pv.add_argument("--margin", type=float, default=None, help="取景倍数（局部裁切后建议 1.8~2.4）")
    pv.set_defaults(func=commands["cmd_views"])

    stp = sub.add_parser("stretch",
                         help="按判定格出拉伸图（只动一根骨、顶点按最大边比上色；ADR-009 §二十.38）",
                         parents=[common])
    stp.add_argument("--blend", required=True)
    stp.add_argument("--bone", required=True)
    stp.add_argument("--deg", type=float, default=70.0)
    stp.add_argument("--focus", default=None, help="特写框哪一件（默认取顶点最多的那件）")
    stp.add_argument("--out", required=True, help="图片输出目录")
    stp.add_argument("--tag", default=None)
    stp.add_argument("--scale", type=float, default=None, help="特写正交视野（米）")
    stp.set_defaults(func=commands["cmd_stretch"])

    bi = sub.add_parser("inside", help="骨在不在皮里：骨段采样到最近表面的有符号距离（docs/778）",
                        parents=[common])
    bi.add_argument("--blend", required=True)
    bi.add_argument("--skin", type=float, default=2.0, help="贴皮门限（mm），低于它算风险")
    bi.add_argument("--out", default=None)
    bi.add_argument("--strict", action="store_true", help="有 BARE ⇒ 退出码 3")
    bi.set_defaults(func=commands["cmd_inside"])

    lm = sub.add_parser("limits", help="动作可用性体检：关节超限/同相/拉伸（docs/765）",
                         parents=[common])
    lm.add_argument("--blend", required=True)
    lm.add_argument("--clip", default="", help="逗号分隔 action 子串；空=全部")
    lm.add_argument("--out", default=None)
    lm.add_argument("--strict", action="store_true", help="有非 OK ⇒ 退出码 3")
    lm.set_defaults(func=commands["cmd_limits"])

    sy = sub.add_parser("symbols",
                        help="符号反查：_rigcheck 哪个脚本里有这个函数/类/模块（AST，只读；R44-F2）",
                        parents=[common])
    sy.add_argument("pattern", help="名字正则（不合法时按字面量搜）")
    sy.add_argument("--doc", action="store_true", help="docstring 也参与匹配")
    sy.add_argument("--tests", action="store_true", help="含 test_* 脚本")
    sy.add_argument("--limit", type=int, default=40, help="封顶条数，0=全部")
    sy.add_argument("--json", action="store_true", help="机读落 stdout")
    sy.set_defaults(func=commands["cmd_symbols"])

    rf = sub.add_parser("refs",
                        help="引用反查：谁 import / 字符串提到 / 台账登记了这个脚本，哪些 docs 引它（只读；R44-F3）",
                        parents=[common])
    rf.add_argument("target", help="脚本名或词干，如 uv_peek / uv_peek.py")
    rf.add_argument("--json", action="store_true", help="机读落 stdout")
    rf.set_defaults(func=commands["cmd_refs"])

    s3 = sub.add_parser("g1gate",
                        help="G1 白模出口体检总判定：焊接三数+逐件suspect+UV岛闸门+预算一条链，"
                             "pass/fail 进退出码与 --json（目视/参考图对照仍是人工出口，工具点名）",
                        parents=[common])
    s3.add_argument("path", help="生成件 .obj 或 .glb（FBX 先过 tools/part/fbx_to_obj.py，docs/714）")
    s3.add_argument("--json", default=None, help="判定落 JSON（建议 reports/g1gate/<件名>.json）")
    s3.add_argument("--bind-intent", dest="bind_intent", choices=("bind", "static"), default="bind",
                    help="这件要不要绑：bind（默认，超 100 万面关绑定路线）/ static（静态高模，不判绑定死线）")
    s3.add_argument("--require-structure", dest="require_structure", action="store_true",
                    help="结构层（L1）三行无证据即 BLOCKED：S3 出口真闸；缺省只提醒不拦")
    s3.add_argument("--accept-struct", dest="accept_struct", default="",
                    help="逗号分隔的 STRUCT_* 代码：人工签收，签字进 JSON（配合 --require-structure）")
    s3.add_argument("--buried-area-recheck", action="store_true",
                    help="只读复采埋入比例在 [3%%, 5%%) 的件对，不改退出码或正式判词")
    s3.set_defaults(func=commands["cmd_g1gate"])

    of = sub.add_parser("objface",
                        help="白模朝向判据（无骨架 OBJ 进门侧：镜像拟合定左右轴 + 前后平侧投票定符号，纯 Python）",
                        parents=[common])
    of.add_argument("path", help="生成件 .obj（或 .glb）")
    of.add_argument("--json", dest="json_out", action="store_true", help="一行 JSON 机读")
    of.add_argument("--mode", default="strays", choices=("strays", "main_shell", "all"),
                    help="取点口径：剔离群碎屑（默认）/ 只最大壳 / 整云")
    of.add_argument("--render", default=None,
                    help="拉 Blender 沿拟合轴渲两张候选正面到该目录（符号待定时的收口）")
    of.set_defaults(func=commands["cmd_objface"])

    lp = sub.add_parser("loops",
                        help="关节带布线体检（002 §三「≥3 圈循环边」的可测化：quad 流/贯通率/密度，纯 Python）",
                        parents=[common])
    lp.add_argument("path", help="生成件 .obj")
    lp.add_argument("--json", default=None, help="读数落盘（建议 reports/joint_loops/<资产>.json）")
    lp.add_argument("--assume-apose", action="store_true", help="按标准比例取带，不搜截面极小值")
    lp.set_defaults(func=commands["cmd_loops"])

    od = sub.add_parser("objdiff", help="两个 OBJ 版本的体检数对比（焊没焊/碎块/UV/轴向），纯 Python",
                        parents=[common])
    od.add_argument("a")
    od.add_argument("b")
    od.add_argument("--json", default=None, help="Δ 表落 JSON（viewer F2 变体页用；不传=打屏）")
    od.set_defaults(func=commands["cmd_objdiff"])

    sd = sub.add_parser("shotdiff",
                        help="两张同帧 PNG 的数值差报告（均值/p95/超线面积/轮廓 IoU/单点最大+热点框；可出差异红图）",
                        parents=[common])
    sd.add_argument("a", help="改前 PNG")
    sd.add_argument("b", help="改后 PNG")
    sd.add_argument("--json", default=None, help="读数落盘（建议 reports/imgdiff/<名>.json）")
    sd.add_argument("--same-frame-px", type=int, default=1,
                    help="同帧门槛：前景包围盒四边差上限（默认 1px）")
    sd.add_argument("--over", type=int, default=32, help="面积读数阈值（灰阶，默认 32）")
    sd.add_argument("--mask", default=None, help="分区 Laplacian 的稳定 mask（可选）")
    sd.add_argument("--heatmap", default=None, help="差异红图输出 PNG（红=超线，黄=可见未超线）")
    sd.set_defaults(func=commands["cmd_shotdiff"])

    vs = sub.add_parser("viewselfcheck",
                        help="N 视图自洽闸（只读不渲）：正交标定/前背轮廓/左右镜像/连通块/反重复/色域",
                        parents=[common])
    gv = vs.add_mutually_exclusive_group(required=True)
    gv.add_argument("--shots", help="截图目录（自动认 *_front/_back/_left/_right/_side/_q34.png）")
    gv.add_argument("--map", help="显式映射：front=a.png,back=b.png,right=r.png")
    vs.add_argument("--json", default=None, help="读数落盘")
    vs.add_argument("--strict", action="store_true", help="warn 也判红")
    vs.add_argument("--bg-tol", type=int, default=12, help="不透明底背景色差阈值（默认 12）")
    vs.add_argument("--palette-min", type=float, default=None, help="色域 Jaccard 下限（默认 0.45）")
    vs.add_argument("--baseline-store", default=None, help="baseline_edges.json（C2 同帧边缘记录）")
    vs.add_argument("--asset-id", default=None, help="基线库资产键（默认目录名）")
    vs.add_argument("--env-hash", default=None, help="环境指纹（baseline-store 必填，避免错配）")
    vs.set_defaults(func=commands["cmd_viewselfcheck"])

    ck = sub.add_parser("check", help="跑一个「能落盘读数」的检查脚本，读数固定落 reports/checks/<名字>.json",
                        parents=[common])
    ck.add_argument("name", nargs="?", default=None, help="检查名（--list 看全部）")
    ck.add_argument("--list", action="store_true", help="列出全部检查名（含是否需要 serve / 会不会改盘）")
    ck.add_argument("--json-out", default=None, help="读数落点（默认 reports/checks/<名字>.json）")
    ck.add_argument("--args", nargs="*", default=None, help="透传给脚本的额外参数")
    ck.add_argument("--allow-write", action="store_true", help="会改盘的检查必须显式加这个")
    ck.add_argument("--print-cmd", action="store_true", help="只打印将要执行的命令，不跑")
    ck.set_defaults(func=commands["cmd_check"])

    dc = sub.add_parser("doctor", help="提交前体检：串跑 status+layout+docslint+table+toollint+critique+viewer+flowcheck+backup（只读秒级）",
                        parents=[common])
    dc.add_argument("path", nargs="?", default=".", help="仓库根")
    dc.add_argument("--asset", default=None,
                    help="可选：给 flowcheck 指定单资产目录（它是单资产体检，不给则 SKIP）")
    dc.add_argument("--tests", action="store_true",
                    help="把 test_*.py 也串进来跑（约 +26s，会打破 doctor 的「秒级」口径，故默认不跑）")
    dc.add_argument("--public", action="store_true",
                    help="公开 clone 形态：把「二进制/账仓不在盘」造成的结构性红降级为预期缺件（PUBLIC_EXPECTED），未登记的 red 照红")
    dc.add_argument("--write", action="store_true",
                    help="允许体检写盘：刷新 status.json 与 backup_manifest.sha256（默认只读，不写这两本账）")
    dc.set_defaults(func=commands["cmd_doctor"])

    st = sub.add_parser("selftest", help="跑 _rigcheck/test_*.py（cwd 固定主仓根，一次跑全并汇总）",
                        parents=[common])
    st.add_argument("--only", default="", help="只跑名字含此子串的测试件")
    st.add_argument("--probe-strict", action="store_true",
                    help="跑完测试后再以严格模式跑判据变异探针：存在盲区/SKIP/失败即 rc=1（发布前用）")
    st.set_defaults(func=commands["cmd_selftest"])


def _parse_bind(sub, common, commands):
    """bind —— 17 个命令的声明（从 build_parser 按域切出，纯搬家）。"""
    bc = sub.add_parser("bindchain",
                        help="无骨架绑定链：重绑权重 → 裙骨 → torso 空间平滑 → 双闸（ADR-009 §十二）",
                        parents=[common])
    bc.add_argument("src", nargs="?", default=".", help="拆件+间隙后的 .blend（*_geo_parts_gap.blend）")
    bc.add_argument("--out", default=None, help="最终 blend（默认 <stem>_chain.blend）")
    bc.add_argument("--follow", type=float, default=0.18, help="裙轻跟随（默认 0.18）")
    bc.add_argument("--manifest", default="", help="breadth_manifest 目录/文件；给了就按件声明取窄/宽")
    bc.add_argument("--torso-radius", type=float, default=0.05,
                    help="torso 空间平滑半径（米，默认 0.05：步进扫描的膝点，见 ADR §十六）")
    bc.add_argument("--torso-iters", type=int, default=2, help="torso 平滑迭代（默认 2）")
    bc.add_argument("--roles", action="store_true",
                    help="（R8 后已为默认）件白名单走角色推断；保留以兼容旧命令行")
    bc.add_argument("--section-matrix", dest="section_matrix", default="auto",
                    choices=["auto", "0", "1"],
                    help="交付前自检：闸门判红时自动出一行切片矩阵（auto=只有 G6t 覆盖到躯干才出）")
    bc.add_argument("--union", dest="union", default=None, choices=["0", "1", "auto", "all"],
                    help="闸门用并集口径（不分件取百分位）：拆件/改拓扑前后唯一可比的尺")
    bc.add_argument("--fold-bbones", dest="fold_bbones", default="",
                    help="把名字含这些子串的多段 B-Bone 折成单段（逗号分隔；默认不折，只有作者骨架需要）")
    bc.add_argument("--keep-weights", dest="keep_weights", default="auto",
                    choices=["auto", "on", "off"],
                    help="资产已自带蒙皮时沿用权重（不 rebuild），只盖 provenance 戳。"
                         "auto=先探源覆盖率，≥99%% 且源已绑骨则 keep，否则 rebuild（ADR §二十.30）")
    bc.add_argument("--semantic-rig", action="store_true",
                    help="实验：语义骨族与可信侧别（重绑模式；不做无候选回填；自动留 trace）")
    bc.add_argument("--weight-trace", action="store_true",
                    help="旁路诊断：记录重绑选骨和各阶段静态权重契约，不改变动态闸或旧路线")
    bc.add_argument("--no-roles", action="store_true", help="关角色推断，回旧件名表")
    bc.add_argument("--no-manifest", action="store_true",
                    help="关清单覆盖层（默认自动使用 out 目录下的 breadth_*.json）")
    bc.add_argument("--torso-classes", dest="torso_classes", default=None,
                    help="G6t 躯干类别（默认 cloth；测皮肤过渡带要给 cloth,skin）")
    bc.add_argument("--split", default="none", choices=["none", "auto", "zones", "shells"],
                    help="收尾拆件：auto=先试 zonesplit（单壳资产按主导骨族切），被守卫挡回再 partsplit --merge-zones；"
                         "zones/shells=指定手法；none=不拆（ADR §二十.33/34）")
    bc.add_argument("--gate", default="1", help="跑完是否接 bindgate（0 关）")
    # 件内 Laplacian 迭代数。默认 8（ADR §二十.12 实测：unicorn skin 3.88→1.91、cloth LBS 2.58→1.81；
    # card1 1.76 / card2 1.82 / koharu 2.50 全部不变或更好）。0 = 关，用于复现旧读数。
    bc.add_argument("--smooth", type=int, default=8, help="重绑后件内 Laplacian 迭代数（0=关）")
    bc.set_defaults(func=commands["cmd_bindchain"])

    mp = sub.add_parser("multipart", help="原生多部件 GLB/OBJ：L0 结构闸 + 逐件 UV/岛/贴图/POT/小图/draw call（docs/751）",
                        parents=[common])
    mp.add_argument("path", nargs="?", default=".", help="单个 .glb / .obj 文件")
    mp.add_argument("--out", help="机读读数落盘路径（可选）")
    mp.set_defaults(func=commands["cmd_multipart"])

    fk = sub.add_parser("fkwalk", help="非 Rigify 骨架的 FK 走循环：骨名族映射 + 实测摆动轴（2026-12-09）",
                        parents=[common])
    fk.add_argument("--blend", required=True)
    fk.add_argument("--write", default=None, help="另存路径")
    fk.add_argument("--out", default=None, help="JSON 落盘")
    fk.add_argument("--frames", type=int, default=24)
    fk.add_argument("--leg", type=float, default=24.0)
    fk.add_argument("--knee", type=float, default=38.0)
    fk.add_argument("--arm", type=float, default=16.0)
    fk.set_defaults(func=commands["cmd_fkwalk"])

    bs2 = sub.add_parser("split", help="拆没拆件：对象数/材质数/最大连通壳占比（docs/789）",
                         parents=[common])
    bs2.add_argument("--blend", required=True)
    bs2.add_argument("--out", default=None)
    bs2.set_defaults(func=commands["cmd_split"])

    prt = sub.add_parser("retarget",
                         help="权重改派：把被外链骨吃掉的权重按距离场收回指定骨链（扭骨默认不作目标）")
    prt.add_argument("--blend", required=True)
    prt.add_argument("--parts", required=True, help="件名，逗号分隔（如 tripo_part_0）")
    prt.add_argument("--from", dest="from_re", required=True,
                     help="要收走的骨名正则，如 '^(L|R)_(Clavicle|Upperarm|Forearm|Hand)'")
    prt.add_argument("--to", required=True, help="目标骨链，逗号分隔（如 Head,Neck）")
    prt.add_argument("--power", type=float, default=3.0, help="距离场指数（同 weight_arm 口径）")
    prt.add_argument("--top", type=int, default=2, help="每顶点保留的目标骨数")
    prt.add_argument("--out", default=None, help="输出 blend（不给则只打印）")
    prt.add_argument("--report", default=None, help="JSON 报告")
    prt.add_argument("--dry-run", dest="dry_run", action="store_true")
    prt.add_argument("--allow-twist", dest="allow_twist", action="store_true",
                     help="允许把扭骨当改派目标（默认禁止：实测会让发件 0 → 1564）")
    prt.set_defaults(func=commands["cmd_retarget"])

    ps = sub.add_parser("skelbuild", help="无骨架→从网格几何立骨：整副基线 / 单件手臂链（U2 前置）",
                        description="零骨架的资产在这里建骨架；只收裁决过的 builder（见 tools/rig/STANDARD.md）；不等于绑定完成")
    ps.add_argument("--in", dest="inp", required=True, help="T-pose 源件（obj/blend）")
    ps.add_argument("--out", required=True, help="输出 blend")
    ps.add_argument("--builder", default="rig_stub",
                    choices=["rig_stub", "rig_from_obj"],
                    help="rig_stub=整副基线骨（biped/chain）；rig_from_obj=单件手臂链（网格侧兜底）。"
                         "有同源带骨件时先走 joints_from_skeleton，本命令只在没有真值源时用")
    ps.add_argument("--preset", default="auto", choices=["auto", "biped", "chain"], help="rig_stub 专用")
    ps.add_argument("--weight", default="auto", choices=["none", "auto"], help="rig_stub 专用")
    ps.add_argument("--chain-n", dest="chain_n", type=int, default=0, help="rig_stub chain 段数")
    ps.add_argument("--json", default=None, help="rig_stub 关节表落盘")
    ps.add_argument("--render", default=None, help="取证图目录")
    ps.set_defaults(func=commands["cmd_skelbuild"])

    pr = sub.add_parser("repose", help="姿态重生：A 类只拉直骨架（哈希断言网格权重不变）+ B 类重绑（docs/1003）",
                        parents=[common])
    pr.add_argument("--rig", required=True, help="权重源 GLB（交付件）")
    pr.add_argument("--out", required=True, help="输出 .glb（同名 .blend/.manifest.json 一起出）")
    pr.add_argument("--t-obj", dest="t_obj", default=None,
                    help="B 类：生成端无动作 T 姿 OBJ；省略=A 类 skeleton-only")
    pr.add_argument("--rot", default="auto", help="试对齐角度：auto|0|90|-90|180")
    pr.add_argument("--trim-mm", dest="trim_mm", type=float, default=None)
    pr.add_argument("--no-blend", dest="no_blend", action="store_true")
    pr.add_argument("--no-straighten", dest="no_straighten", action="store_true")
    pr.add_argument("--force", action="store_true", help="带动画也允许改 rest（旧 clip 会全错）")
    pr.set_defaults(func=commands["cmd_repose"])

    ps = sub.add_parser("partsplit", help="按连通壳拆部件件（整模→N 件，保留权重/UV/材质/父子；docs/1003）",
                        parents=[common])
    ps.add_argument("--blend", required=True)
    ps.add_argument("--out", required=True, help="拆完落盘的 .blend")
    ps.add_argument("--json", default=None, help="件清单读数")
    ps.add_argument("--hair-bone", dest="hair_bone", default=None,
                    help="把长发整件刚性收回这根骨（如 DEF-spine.006）")
    ps.add_argument("--hair-chain", dest="hair_chain", default=None,
                    help="给长发件建 2 级链骨并挂到这根骨（如 DEF-spine.006）")
    ps.add_argument("--segments", type=int, default=2, help="链骨段数（默认 2）")
    ps.add_argument("--dry-run", dest="dry_run", action="store_true")
    ps.add_argument("--merge-zones", dest="merge_zones", action="store_true",
                    help="按 zone 合并成 ~9 件语义件（拆到 428 件时 G1 无意义）")
    ps.add_argument("--no-rig", dest="no_rig", action="store_true",
                    help="无骨架件：不读顶点组/不做骨名 zone，按高度带+中线判部位（ADR-009 L0）")
    ps.set_defaults(func=commands["cmd_partsplit"])

    zsp = sub.add_parser("zonesplit",
                         help="单壳资产按主导骨族+高度带拆件（破 G1 单件 100%%；ADR-009 §二十.33）",
                         parents=[common])
    zsp.add_argument("--blend", required=True)
    zsp.add_argument("--out", default=None, help="拆完落盘的 .blend（--dry-run 时可省）")
    zsp.add_argument("--json", default=None, help="件清单读数")
    zsp.add_argument("--dry-run", dest="dry_run", action="store_true", help="只报 zone 分布")
    zsp.add_argument("--force", action="store_true", help="关掉「最大壳 ≥50%%」守卫，强切已拆件资产")
    zsp.set_defaults(func=commands["cmd_zonesplit"])

    lp = sub.add_parser("limbprobe", help="肢体件特写探针：只框这段，出静息/摆后/差异三联图（docs/1022）",
                        parents=[common])
    lp.add_argument("path", help=".blend")
    lp.add_argument("--bone", required=True, help="foot.L / shin.R / thigh.L …（控制骨名或形变骨名均可）")
    lp.add_argument("--deg", type=float, default=35.0)
    lp.add_argument("--axis", default="X", choices=["X", "Y", "Z"])
    lp.add_argument("--outdir", default=None)
    lp.add_argument("--tag", default=None)
    lp.add_argument("--no-pair", action="store_true", help="只框这一侧，不并左右腿")
    lp.set_defaults(func=commands["cmd_limbprobe"])

    pb = sub.add_parser("prebind", help="绑前闸门（只读骨架）：臂下垂角 + 手骨→腿骨距 → OK/WARN/FAIL",
                        parents=[common])
    pb.add_argument("paths", nargs="*", help=".blend / .glb（可多个）")
    _add_json_file(pb)
    pb.add_argument("--strict", action="store_true", help="WARN 也算阻塞（默认只挡 FAIL）")
    pb.add_argument("--selftest", action="store_true",
                    help="跑合成骨架自测（bpy、零资产；CI 用）")
    pb.set_defaults(func=commands["cmd_prebind"])

    wp = sub.add_parser("weights", help="动态权重探针：转控制骨，量「谁真的跟着动」（docs/778）",
                        parents=[common])
    wp.add_argument("--blend", required=True)
    wp.add_argument("--chain", default="hand,leg", help="hand/arm/leg，逗号分隔")
    wp.add_argument("--side", default="L,R")
    wp.add_argument("--deg", type=float, default=20.0)
    wp.add_argument("--thr", type=float, default=2.0, help="位移阈值（mm）")
    wp.add_argument("--out", default=None)
    wp.add_argument("--strict", action="store_true", help="有 LEAK/NO_GEOM ⇒ 退出码 3")
    wp.set_defaults(func=commands["cmd_weights"])

    wg = sub.add_parser("walkgen", help="程序化步态：轨迹+数值IK+脚掌压平（docs/766）",
                         parents=[common])
    wg.add_argument("--blend", required=True)
    wg.add_argument("--write", default=None, help="另存路径（不给只算不落盘）")
    wg.add_argument("--stride", type=float, default=300.0)
    wg.add_argument("--lift", type=float, default=60.0)
    wg.add_argument("--frames", type=int, default=60)
    wg.add_argument("--drop-stills", dest="drop_stills", action="store_true",
                    help="把幅度 <5mm 的定格动作改名 still_*")
    wg.add_argument("--out", default=None)
    wg.set_defaults(func=commands["cmd_walkgen"])

    sk = sub.add_parser("skel",
                        help="骨骼读数：蒙皮骨 rest/逐件权重/镜像基线 → reports/skel/*.skel.json"
                             "（重跑逐字一致，改骨挪权重可 diff）",
                        parents=[common])
    sk.add_argument("blend", nargs="?", default="", help="输入 .blend（成品区绑定工程）")
    sk.add_argument("--all", action="store_true", help="遍历 rigcheck-dist 各 asset.json 的 files.blend")
    sk.add_argument("--out", default=None, help="单件输出路径（默认 reports/skel/<stem>.skel.json）")
    sk.set_defaults(func=commands["cmd_skel"])

    rf = sub.add_parser("rigfit", help="绑前适配度预检：面数/面骨比/焊接/UV/网格翻面/材质，逐项判定+动作（OBJ 纯 Python，GLB 复用 glb_gate）",
                        parents=[common])
    rf.add_argument("path", help="生成件 .obj 或交付件 .glb")
    rf.add_argument("--bones", type=int, default=0,
                    help=f"按指定骨数预测面骨比（默认报 @{BUDGET_TIERS['pc']['bones']} 与 @{BONES_MIN} 两档）")
    rf.add_argument("--tier", default="pc", choices=sorted(BUDGET_TIERS), help="GLB 预算档位")
    rf.add_argument("--json", default="", help="机读判定落盘（R41-F2：G1 白模出口体检 / 绑定 U1 入口证据可固化，不再只靠 stdout）")
    rf.set_defaults(func=commands["cmd_rigfit"])

    qc = sub.add_parser("quickcheck",
                        help="单模型零配置体检：结构 + 面/骨预算（不要资产根、不要 asset.json、不要 Blender；装成包后是 `rigcheck quickcheck`）",
                        parents=[common])
    qc.add_argument("model", help="模型文件 .glb / .vrm")
    qc.add_argument("--target", default="pc", choices=sorted(BUDGET_TIERS),
                    help="目标平台预算档（与 budget/rigfit 同一套 BUDGET_TIERS）")
    qc.add_argument("--out", default="", help="报告目录（默认 ./.quickcheck）")
    qc.add_argument("--json", action="store_true", help="机读报告打到 stdout（同时照旧落盘）")
    qc.add_argument("--strict", action="store_true", help="WARN 也算失败（退出码 1，接 CI 用）")
    qc.set_defaults(func=commands["cmd_quickcheck"])

    pk = sub.add_parser("pkgcheck",
                        help="干净环境能装能跑的自检：依赖声明 / console 入口 / 公开样例 / README 命令",
                        parents=[common])
    pk.add_argument("--json", action="store_true", help="机读结果打到 stdout")
    pk.add_argument("--venv", action="store_true",
                    help="真建空 venv + pip install -e 再跑 README 两条命令（需联网，约 1 分钟）")
    pk.set_defaults(func=commands["cmd_pkgcheck"])

    hd = sub.add_parser("hand", help="手部验收一条命令（指数量/蹼比/跨链串/覆盖/动作档）",
                        parents=[common])
    hd.add_argument("--blend", required=True)
    hd.add_argument("--side", default="both")
    hd.add_argument("--expect", type=int, default=5)
    hd.add_argument("--curl", default="20,20,20")
    hd.add_argument("--out")
    hd.add_argument("--hand-mode", default="warn", choices=["warn", "fail"],
                    help="fail=红格阻断（WARN/SKIP 仍不拦）")
    hd.set_defaults(func=commands["cmd_hand"])

    wf = sub.add_parser("wforeign",
                        help="肢体异链权重门禁：D_foreign 数值零 + 本链权重中位下限（码内 §二十.103）",
                        parents=[common])
    wf.add_argument("--blend", required=True)
    wf.add_argument("--region", default="hand", choices=["hand", "foot"])
    wf.add_argument("--cross-mass", type=float, default=None, help="对侧权重质量上限（默认 0.005）")
    wf.add_argument("--limb-mass", type=float, default=None, help="同侧他肢质量上限（默认 0.02）")
    wf.add_argument("--chain-med", type=float, default=None, help="本链权重中位下限（默认 0.80）")
    wf.add_argument("--mode", default="fail", choices=["warn", "fail"])
    wf.add_argument("--out")
    wf.set_defaults(func=commands["cmd_wforeign"])


def _parse_skirt(sub, common, commands):
    """skirt —— 4 个命令的声明（从 build_parser 按域切出，纯搬家）。"""
    # 依赖安装提示与 spring/spring_probe.py 的 INSTALL_CMD 同文（源在那边）；这里不再 import
    # spring 领域模块——基础设施只依赖 core（见 architecture.json imports 与 tests/test_dep_direction.py）。
    sp = sub.add_parser("spring", help="VRM SpringBone 探针：链节参数解析 + node 无头垂落/超调测量（docs/1114）",
                        parents=[common],
                        epilog="依赖安装（node_modules 不入库）：mkdir -p .work/spring_node_deps && "
                               "npm --prefix .work/spring_node_deps install three@0.187.0 @pixiv/three-vrm@3.6.1")
    sp.add_argument("path", nargs="?", default=".", help="单个 .glb/.vrm 文件")
    sp.add_argument("--run", action="store_true", help="跑 node 运行时测量（默认只做纯 Python 解析，不开 node）")
    sp.add_argument("--tip", default="", help="tip 节点名（默认首链末节 joint）")
    sp.add_argument("--drive-bone", default="hips", help="阶跃驱动骨（默认 hips）")
    sp.add_argument("--static-frames", type=int, default=60, help="静止帧数（默认 60）")
    sp.add_argument("--step-frames", type=int, default=120, help="阶跃后帧数（默认 120）")
    sp.add_argument("--step-deg", type=float, default=20.0, help="驱动骨绕 Z 阶跃角（默认 20°）")
    sp.add_argument("--dt", type=float, default=1 / 60, help="固定步长秒（默认 1/60）")
    sp.add_argument("--node-modules", default="",
                    help="node_modules 目录（优先于 RIGCHECK_SPRING_NODE_MODULES 与默认 .work 路径）")
    sp.add_argument("--json", dest="json", default="", help="结构化读数落盘 JSON")
    sp.add_argument("--out", default="", help="同 --json（机读读数落盘路径）")
    sp.set_defaults(func=commands["cmd_spring"])

    si = sub.add_parser("springinject", help="注入 VRMC_springBone：发链拓扑反推 + 逐节参数 + 自检（ADR 二十.208）",
                        parents=[common])
    si.add_argument("src", help="已含 VRMC_vrm 的 .vrm.glb")
    si.add_argument("dst", help="输出 .vrm.glb")
    si.add_argument("--preset", default="mid", choices=["soft", "mid", "stiff"],
                    help="刚度预设（默认 mid）")
    si.set_defaults(func=commands["cmd_springinject"])

    cv = sub.add_parser("coverage-lian", help="覆盖表：哪些交付声明真的有判据（GAP 显式列出）",
                        parents=[common])
    cv.add_argument("--blend", default="", help="默认 ship_faithful/LIN_rigged_spring.blend")
    cv.add_argument("--no-pose", action="store_true", help="跳过 9 姿势方向不变量")
    cv.add_argument("--strict", action="store_true", help="GAP 也算失败（rc=3）")
    cv.set_defaults(func=commands["cmd_coverage_lian"])

    rl = sub.add_parser("rebuild-lian",
                        help="旧 LIN 基座重新绑裙并导出弹簧 VRM。莲常服 v24 已绑件重导用 glb_export → vrm_patch",
                        parents=[common])
    rl.add_argument("--base", required=True, help="旧 T-pose 基座 blend，需含 tripo_part_7 和 tripo_part_4")
    rl.add_argument("--out", default="", help="中间件目录（默认临时目录）")
    rl.add_argument("--dest", default=os.environ.get("RIGCHECK_LIAN_DEST", ""),
                    help="安装目标目录（默认取 RIGCHECK_LIAN_DEST，未设为空）")
    rl.add_argument("--install", action="store_true", help="闸 PASS 后安装（默认只跑不装）")
    rl.add_argument("--force", action="store_true", help="覆盖已存在件（先备份到 _work/prev_<时间>）")
    rl.add_argument("--follow", type=float, default=0.18)
    rl.add_argument("--lock", type=float, default=0.12)
    rl.add_argument("--skirt-collider", action="store_true", help="加裙胶囊（默认不加：r=0.12 会把下摆顶塌）")
    rl.add_argument("--skirt-collider-r", type=float, default=0.08)
    rl.add_argument("--no-hair-field", action="store_true",
                    help="跳过发件连续权重场（默认开；关了就是 0/1 硬权重，邻壳会撕 30mm）")
    rl.add_argument("--normals-fix", action="store_true",
                    help="导出前跑 mesh_hygiene 修发件法线（默认关：实测对暗斑只值 0.4pt，翻面有风险）")
    rl.set_defaults(func=commands["cmd_rebuild_lian"])


def _parse_tex(sub, common, commands):
    """tex —— 6 个命令的声明（从 build_parser 按域切出，纯搬家）。"""
    tx = sub.add_parser("texture", help="贴图/材质结构检查：PBR 槽位/外链闭合/尺寸·2的幂·材质数（docs/210 第一刀）",
                        parents=[common])
    tx.add_argument("path", nargs="?", default=".", help="单个 .glb 文件")
    tx.add_argument("--out", help="机读读数落盘路径（可选）")
    tx.add_argument("--tex-max", type=int, default=2048,
                    help="贴图边长上限，超过只告警不改退出码（默认 2048 = 交付口径 2K）")
    tx.set_defaults(func=commands["cmd_texture"])

    mo = sub.add_parser("morph", help="GLB 形态键探针：卡片件是否按约定带 target/键名/默认权重为 0（不开 Blender）",
                        parents=[common])
    mo.add_argument("path", nargs="?", default=".", help="单个 .glb 文件")
    mo.add_argument("--expect", default="", help='name=key1,key2;name2=key（例 "eyelid_L=blink;mouth_inner=open,smile"）')
    mo.add_argument("--out", help="机读读数落盘路径（可选）")
    mo.set_defaults(func=commands["cmd_morph"])

    ta = sub.add_parser("texaudit", help="贴图库存审计：版本/分辨率/通道，只认字节不认目录名（不开 Blender）",
                        parents=[common])
    ta.add_argument("path", nargs="?", default=VOLUME_ASSETS, help="资产树根")
    ta.add_argument("--only", default="", help="只审计这些资产（逗号分隔）")
    ta.add_argument("--json", default=str(get_roots(tool_root=HERE).reports_root / "texture" / "textures.json"),
                    help="机读读数落盘（默认账仓 reports/texture/）")
    ta.add_argument("--md", action="store_true", help="同时写同名 .md 可读版")
    ta.add_argument("--quiet", action="store_true", help="只落盘不打印明细")
    ta.add_argument("--verify-pair", nargs=2, metavar=("A", "B"),
                    help="两件网格逐顶点比：判「名字说 A、内容是 B」的身份争议")
    ta.set_defaults(func=commands["cmd_texaudit"])

    ag = sub.add_parser("assetgate", help="资产闸门：texnormalize/toollint/claim_ledger/texaudit 一个入口（不开 Blender）",
                        parents=[common])
    ag.add_argument("--path", default=".", help="主仓根（默认当前目录）")
    ag.set_defaults(func=commands["cmd_assetgate"])

    tn = sub.add_parser("texnormalize", help="贴图存放/命名收敛：plan/apply/check（不开 Blender，docs/901）",
                        parents=[common])
    tn.add_argument("path", nargs="?", default=VOLUME_ASSETS, help="资产树根")
    tn.add_argument("--plan", action="store_true", help="只出账不改盘")
    tn.add_argument("--apply", action="store_true", help="执行并把全量 op 落改名账")
    tn.add_argument("--check", action="store_true", help="只判违规（rc=1 可进闸门）")
    tn.add_argument("--only", default="", help="只处理这些资产（逗号分隔）")
    tn.add_argument("--out", default=None, help="计划 JSON 落盘路径")
    tn.set_defaults(func=commands["cmd_texnormalize"])

    rv = sub.add_parser("partreview", parents=[common],
                          help="GSD 审核工作台 P0/P1：面号保真门 + 只读 proxy（面号即原始 OBJ 面）")
    rv.add_argument("path", help="OBJ（或 proxy.json 配 --check）")
    rv.add_argument("--reconciled", default=None, help="reconciled.json（面→region 唯一来源）")
    rv.add_argument("--audit", action="store_true", help="跑 P0 门（全文件 + 100 面抽样）")
    rv.add_argument("--proxy", default=None, help="生成只读 proxy.json")
    rv.add_argument("--sample", type=int, default=100, help="抽样面数（默认 100）")
    rv.add_argument("--seed", type=int, default=None, help="抽样种子（固定可复现）")
    rv.add_argument("--check", action="store_true", help="校验已有 proxy")
    rv.add_argument("--out", default=None, help="P0 报告落盘")
    rv.set_defaults(func=commands["cmd_partreview"])

    pb = sub.add_parser("partblender", parents=[common],
                         help="GSD P0-b/P2：Blender 逐面核对面号 + 六向正交渲染（region 上色）")
    pb.add_argument("path", help="OBJ")
    pb.add_argument("--manifest", default=None, help="manifest.json（对壳数）")
    pb.add_argument("--reconciled", default=None, help="reconciled.json（渲染用面→region）")
    pb.add_argument("--render", default=None, help="渲染输出目录")
    pb.add_argument("--sample", type=int, default=100, help="抽样面数（默认 100）")
    pb.add_argument("--seed", type=int, default=20261214, help="抽样种子")
    pb.add_argument("--out", default=None, help="报告落盘")
    pb.set_defaults(func=commands["cmd_partblender"])

    pa_ = sub.add_parser("partadjudicate", parents=[common],
                         help="G3.1 人工语义裁决（--queue 看队列 / --decision 落新版本）")
    pa_.add_argument("path", nargs="?", help="reconciled json")
    pa_.add_argument("--queue", action="store_true", help="只打印审核队列")
    pa_.add_argument("--dry-run", dest="dry_run", action="store_true",
                     help="只算不写：应用裁决并跑 G3 契约，打印结果后退出")
    pa_.add_argument("--decision", help="裁决 json")
    pa_.add_argument("--manifest")
    pa_.add_argument("--out", help="新版本输出（已存在则拒写）")
    pa_.add_argument("--history-dir", dest="history_dir", help="旧版留档目录")
    pa_.set_defaults(func=commands["cmd_partadjudicate"])

    ps = sub.add_parser("partseg", parents=[common],
                        help="结构候选切分（折角+连通性，不产出语义名）")
    ps.add_argument("path", help="obj")
    ps.add_argument("--crease", type=float, default=40.0, help="折角阈值（度），默认 40")
    ps.add_argument("--min-faces", dest="min_faces", type=int, default=500,
                    help="小于该面数的块记碎片，不做候选")
    ps.add_argument("--manifest")
    ps.add_argument("--out", help="候选 json 落盘")
    ps.set_defaults(func=commands["cmd_partseg"])

    px = sub.add_parser("partaxis", parents=[common],
                        help="旧 z 轴读数失效闸（VERIFIED 之外一律 INVALIDATED_AXIS_ERROR）")
    px.add_argument("path", help="候选 json 目录或单文件")
    px.add_argument("--out", help="失效台账 json 落盘")
    px.set_defaults(func=commands["cmd_partaxis"])

    pm_ = sub.add_parser("partmeasure", parents=[common],
                         help="身体尺寸读数（腰围/腿长/脚长代理量，不命名）")
    pm_.add_argument("path", help="obj")
    pm_.add_argument("--step", type=float, default=5.0, help="剖面步长 mm，默认 5")
    pm_.add_argument("--waist-band", dest="waist_band", default="0.50,0.75",
                     help="腰段归一化高度区间，默认 0.50,0.75")
    pm_.add_argument("--min-verts", dest="min_verts", type=int, default=30,
                     help="接地块最小顶点数，默认 30")
    pm_.add_argument("--out", help="读数 json 落盘")
    pm_.set_defaults(func=commands["cmd_partmeasure"])

    ps_ = sub.add_parser("partsymmetry", parents=[common],
                        help="左右不对称读数（面积 delta + 镜像形状远点占比）")
    ps_.add_argument("path", help="obj")
    ps_.add_argument("--bands", default="0-15,15-30,30-45,45-60,60-80,80-110",
                     help="高度带 mm，逗号分隔，默认脚部 0–110")
    ps_.add_argument("--flag", type=float, default=None, help="面积 delta 的 FLAG 阈值")
    ps_.add_argument("--out", help="读数 json 落盘")
    ps_.set_defaults(func=commands["cmd_partsymmetry"])

    psm = sub.add_parser("partsymmissing", parents=[common],
                         help="镜像缺失候选（对侧未选面，待人工审查，不认领）")
    psm.add_argument("path", help="obj")
    psm.add_argument("override", help="已选面集 json（含 selected_face_ids）")
    psm.add_argument("--band", default="15-60", help="高度带 mm，默认 15-60")
    psm.add_argument("--tol", type=float, default=3.5, help="候选对应阈值 mm，默认 3.5")
    psm.add_argument("--out", help="候选 json 落盘")
    psm.set_defaults(func=commands["cmd_partsymmissing"])

    pg = sub.add_parser("partbinding", parents=[common],
                        help="G4 硬门禁：绑定计划反查 confirmed region / 面集 / SHA")
    pg.add_argument("path", help="binding plan json")
    pg.add_argument("--reconciled", required=True)
    pg.add_argument("--manifest")
    pg.set_defaults(func=commands["cmd_partbinding"])

    pr = sub.add_parser("partregion", parents=[common],
                         help="GSD 阶段三：region 层 + 人工裁决合并（G3 覆盖/冲突/版本/父子）")
    pr.add_argument("path", help="manifest.json（--check 时给 reconciled.json）")
    pr.add_argument("--overrides", default=None, help="人工标注 manual_override.json（非 --check 时必填）")
    pr.add_argument("--candidates", default=None, help="几何候选 candidates.json（只作证据）")
    pr.add_argument("--manifest", default=None, help="--check 时用于比对的 manifest.json")
    pr.add_argument("--out", default=None, help="reconciled.json 落盘路径")
    pr.add_argument("--check", action="store_true", help="校验 reconciled（G3）")
    pr.set_defaults(func=commands["cmd_partregion"])

    pc = sub.add_parser("partclassify", parents=[common],
                         help="GSD 阶段二：几何候选规则（只提候选不写结论，方向性语义禁止）")
    pc.add_argument("path", help="manifest.json（--check 时给 candidates.json）")
    pc.add_argument("--manifest", default=None, help="--check 时用于比对的 manifest.json")
    pc.add_argument("--out", default=None, help="candidates.json 落盘路径")
    pc.add_argument("--check", action="store_true", help="校验 candidates（G2）")
    pc.set_defaults(func=commands["cmd_partclassify"])

    pm = sub.add_parser("partmanifest", parents=[common],
                        help="GSD 第一阶段面级基线：obj → manifest + G1 覆盖率断言（只读，不开 Blender）")
    pm.add_argument("path", help="obj 路径（配 --check 时给 manifest.json）")
    pm.add_argument("--out", default=None, help="manifest 落盘路径（不给只打印）")
    pm.add_argument("--check", action="store_true", help="把 path 当 manifest 校验 G1（含 STALE 版本绑定）")
    pm.set_defaults(func=commands["cmd_partmanifest"])

    tp = sub.add_parser("texprobe", help="blend 里的贴图还在不在（重导前门禁，docs/808）", parents=[common])
    tp.add_argument("blend")
    tp.add_argument("--json", default=None, help="读数落盘（建议 reports/tex/<件名>.json）")
    tp.set_defaults(func=commands["cmd_texprobe"])

    tl = sub.add_parser("texlink", help="按 tripo「贴图生成*」包给 blend 补 PBR 四通道（默认只报，docs/809）",
                        parents=[common])
    tl.add_argument("--blend", required=True)
    tl.add_argument("--apply", action="store_true", help="真接节点（必须同时给 --out）")
    tl.add_argument("--out", default=None, help="另存路径（不动原 blend）")
    tl.add_argument("--strict", action="store_true", help="找不到贴图包时 rc=1")
    tl.set_defaults(func=commands["cmd_texlink"])

    ts = sub.add_parser("texstamp", help="给 asset.json 补 files.glb_tex（用哪套贴图/分辨率/通道 sha，docs/811）",
                        parents=[common])
    ts.add_argument("--write", action="store_true", help="写回 asset.json（先备份 .bak）")
    ts.add_argument("--json", default=None, help="把建议块落成 JSON 清单")
    ts.set_defaults(func=commands["cmd_texstamp"])

    mt = sub.add_parser("material",
                        help="标素材/摘素材标记（A7，docs/1006 §四）：写/删资产根 素材.json，"
                             "NOT_DELIVERED 黄旗随 status 重算消音",
                        parents=[common])
    mt.add_argument("--asset", required=True, help="资产目录名（仓库根下）")
    mt.add_argument("--path", default=str(ROOT), help="仓库根（默认本仓库）")
    mt.add_argument("--reason", default="", help="为什么按素材收（不填也行，建议写）")
    mt.add_argument("--remove", action="store_true", help="摘掉素材标记，回验收轨")
    mt.set_defaults(func=commands["cmd_material"])


def _parse_deliver(sub, common, commands):
    """deliver —— 7 个命令的声明（从 build_parser 按域切出，纯搬家）。"""
    b = sub.add_parser("budget", help="入场预算：面数/骨数/面骨比（不是出库闸门）", parents=[common])
    b.add_argument("path", nargs="?", default=".", help="资产树或单个 asset.json")
    b.add_argument("--tier", default="pc", choices=sorted(BUDGET_TIERS),
                   help="目标档位：quest / vrchat-pc / mobile / pc")
    b.add_argument("--json", default="", help="机读读数落盘（R41-F2：供 manifest/status 固化，不再只靠 stdout）")
    b.set_defaults(func=commands["cmd_budget"])

    l = sub.add_parser("layout", help="存放规范闸门：目录形状/中间件/asset.json 唯一性", parents=[common])
    l.add_argument("path", nargs="?", default=".", help="资产树根或单个资产目录")
    l.add_argument("--json", help="把全部记录写到这个 json")
    l.set_defaults(func=commands["cmd_layout"])

    d = sub.add_parser("deliver", help="结构→绑定→形变→动作→asset.json", parents=[common])
    d.add_argument("--asset", required=True, help="资产 id，如 ch_congyu")
    d.add_argument("--blend", required=True)
    d.add_argument("--glb", required=True)
    d.add_argument("--out", required=True, help="asset.json 路径（放资产目录，不是 模型输出）")
    d.add_argument("--kind", default="character")
    d.add_argument("--source", default="")
    d.add_argument("--outfit", default="",
                   help="多服饰：本次交付写 asset.json 的 files.outfits.<服装>，不覆盖顶层主服装指针")
    d.add_argument("--primary-outfit", default="",
                   help="多服饰：声明顶层 files 属于哪套服装（files.primary_outfit）")
    d.add_argument("--use-tier", default="",
                   help="用途档位（files.use_tier）：full_swap（默认，须部件拆分）/ "
                        "fixed_outfit（固定服装：拆件形态只记录不拦）。缺省沿用台账里的值")
    d.add_argument("--note", action="append", default=[])
    d.add_argument("--gen", action="append", default=[], metavar="K=V",
                   help="生成端信息直通 manifest：vendor=hunyuan model=3.0 topology=triangle")
    d.add_argument("--gen-variant", action="append", default=[], metavar="PATH|VERDICT|NOTE",
                   help="同资产多个生成件（--gen variants），可重复")
    d.add_argument("--deg", type=float, default=45.0)
    d.add_argument("--step", type=int, default=4)
    d.add_argument("--poses", action="store_true",
                   help="形变步追加命名复合姿态（抬臂/步行等），对接 forge 的绑定验收口径")
    d.add_argument("--hand", default="",
                   choices=["auto", "warn", "fail"],
                   help="手部验收（hand_accept）并联进交付链：auto/warn 只记账，fail 用红格阻断")
    d.add_argument("--g1gate", default="",
                   help="可选：g1gate.py --json 报告；透传 manifest 冻结 checks.g1gate。"
                        "填 auto = deliver 自己在交付 GLB 上跑一遍（3–4s，只记录不拦交付）")
    d.add_argument("--defects", choices=("", "auto", "strict"), default="",
                   help="缺陷账：auto=跑 defect_inv 落 _defects.json 并打判词（不拦交付）；"
                        "strict=render 硬线（同件 ≥2mm 自交 0 且翻转 0）不过就拒交付")
    d.add_argument("--shots", choices=("", "auto"), default="",
                   help="复检现状图：auto=固化前渲一份四视图 contact 到 <件目录>/体检图/交付现状/，"
                        "manifest 冻结 checks.shots（图/数分工的图那一半）。失败只落 error.log 不拦交付。"
                        "留空 = 新件（asset.json 尚不存在）默认 auto，老件默认关——老件重交付显式 --shots auto")
    d.add_argument("--shots-size", type=int, default=512,
                   help="--shots auto 的分辨率（默认 512，与截图栈验收档同口径）")
    d.add_argument("--shots-front-axis", default="",
                   help="--shots auto 的正面轴覆盖（-Y 写作 --shots-front-axis=-Y）；"
                        "不给则按骨架自动判，方向判反的件要显式给")
    d.add_argument("--bind-intent", dest="bind_intent", choices=("bind", "static"), default="bind",
                   help="static=静态展示件：跳过绑定/形变/动作三步，asset.json 写 bind=na")
    d.add_argument("--from", dest="from_step", default="", metavar="STEP",
                   choices=("",) + DELIVER_STEPS,
                   help="范围重跑：从这一步起（split/gate/bind/deform/anim）。"
                        "之前的步不跑，读盘上那份旧报告并打印文件名+写盘时间。"
                        "改完 bind 只想重跑 bind 时用 `--from bind`")
    d.add_argument("--to", dest="to_step", default="", metavar="STEP",
                   choices=("",) + DELIVER_STEPS,
                   help="范围重跑：跑到这一步为止，**不固化 asset.json**（半程固化=把没量全的件"
                        "写成已交付）。配合 --from 只跑中间一段")
    d.add_argument("--dry-run", dest="dry_run", action="store_true",
                   help="只打印计划表：哪几步会跑、哪几步复用哪份旧文件（带写盘时间），一行脚本都不跑")
    d.set_defaults(func=commands["cmd_deliver"])

    ex = sub.add_parser("exportassert", help="导出前断言：影响≤4/无PreserveVolume/手单骨/骨长比例（glTF=LBS）",
                        parents=[common])
    ex.add_argument("--blend", required=True)
    ex.add_argument("--tier", default="pc", choices=["pc", "mobile", "vrchat"])
    ex.add_argument("--waiver", default=None, help="受控豁免的断言名，逗号分隔（目前只接受 A4）")
    ex.add_argument("--reason", default=None, help="豁免理由（写进 waiver 记录）")
    ex.add_argument("--trigger", default=None, help="升级触发条件（出现即转必修）")
    ex.set_defaults(func=commands["cmd_exportassert"])

    ge = sub.add_parser("glb_export",
                        help="blend→glb 轻导出（12-04 新政策）：云端拿到 blend 后重建 glb 跑探针，"
                             "不重跑 deliver、不洗 known_limits",
                        parents=[common])
    ge.add_argument("blend", help="输入 .blend（成品区仓 clone 即得）")
    ge.add_argument("--out", default=None, help="输出 .glb（默认 blend 同目录同名）")
    ge.add_argument("--mesh", default=None, help="指定主蒙皮网格名（默认顶点数最多）")
    ge.add_argument("--arm", default=None, help="指定骨架名（默认 DEF- 骨最多）")
    ge.add_argument("--all", dest="all_meshes", action="store_true",
                    help="导出全部蒙皮网格（拆件件多对象交付用；默认只导顶点最多的一件）")
    ge.add_argument("--force", action="store_true", help="允许覆盖同名 glb")
    ge.set_defaults(func=commands["cmd_glb_export"])

    na = sub.add_parser("new-asset",
                        help="一键建资产脚手架（142 E6）：按 138 槽位 + 124 命名规范 mkdir，说明.md 指 G0 参考图；生成件进门再跑 genintake",
                        parents=[common])
    na.add_argument("name", help="资产目录名，如 千恋万花-新角色")
    na.add_argument("--series", default=None)
    na.add_argument("--outfit", default=None)
    na.add_argument("--target", default=None)
    na.add_argument("--format", dest="fmt", default=None)
    na.add_argument("--multi", action="store_true")
    na.add_argument("--plan", default=None)
    na.add_argument("--source", default=None, help="已知生成端-版本：如 tripo3d-p2")
    na.add_argument("--root", default=None,
                    help="资产根（默认自动探测资源区 rigcheck-assets；嵌套 B / 平级 A 都认）")
    na.add_argument("--dry", action="store_true", help="只打印将建什么，不落盘")
    na.set_defaults(func=commands["cmd_newasset"])

    on = sub.add_parser("outfit-new",
                        help="给已有资产新增服装层（S0 收件前）：建槽位 + 归位权威源立绘 + 登记 refs；默认干跑加 --write 落盘",
                        parents=[common])
    on.add_argument("asset", help="资产目录名或路径")
    on.add_argument("outfit", help="新服装名")
    on.add_argument("--art", default=None, help="权威源立绘（相对资产目录或绝对路径）")
    on.add_argument("--extra", action="append", default=[],
                    help="补充参考图（可重复），落 参考图/补充参考/")
    on.add_argument("--root", default=None, help="资产根（默认探测资源区 rigcheck-assets）")
    on.add_argument("--ledger", default=None, help="asset.json 路径（默认自动探测成品区）")
    on.add_argument("--write", action="store_true", help="落盘（默认干跑）")
    on.set_defaults(func=commands["cmd_outfit_new"])

    vm = sub.add_parser("vrm",
                        help="VRM 1.0 骨名映射注入（ADR-001 样板，docs/728）：rigged GLB → 加 VRMC_vrm 扩展，"
                             "不动几何/权重/动画；注入后重跑探针数字应逐毫一致",
                        parents=[common])
    vm.add_argument("glb", help="输入 GLB（已含 DEF-* 骨架，如交付件）")
    vm.add_argument("--out", required=True, help="输出 VRM-ready GLB")
    vm.add_argument("--name", default="", help="VRM meta.name（默认取文件名）")
    vm.add_argument("--author", default=MAIN_REPO_NAME, help="VRM meta.authors[0]")
    vm.set_defaults(func=commands["cmd_vrm"])   # --verbose 走 common（-v）


def _parse_docs(sub, common, commands):
    """docs —— 22 个命令的声明（从 build_parser 按域切出，纯搬家）。"""
    cr = sub.add_parser("criteria", help="判据外置层：show / check / eval / delta（阈值进 JSON）",
                        parents=[common])
    cr.add_argument("rest", nargs=argparse.REMAINDER, help="show PATH / check PATH / eval --criteria … --metrics …")
    cr.set_defaults(func=commands["cmd_criteria"])

    dj = sub.add_parser("dojo", help="资产修模练习场：程序化缺陷件 + 100 分制评分（PASS≥95）",
                        parents=[common])
    dj.add_argument("rest", nargs=argparse.REMAINDER, help="setup --dir … / grade --dir … [--candidate …]")
    dj.set_defaults(func=commands["cmd_dojo"])

    sn = sub.add_parser("skillnum", help="绑定技能包里是否残留旧阶段号 S2/S3/S4/S5（docs/816）", parents=[common])
    sn.add_argument("--strict", action="store_true", help="有残留时 rc=1（有违规；2 只用于「没判成」）")
    sn.set_defaults(func=commands["cmd_skillnum"])

    st = sub.add_parser("stages", help="绑定阶段单源表；--check 校验 SKILL/792 与它一致（docs/817）", parents=[common])
    st.add_argument("--check", action="store_true", help="校验各文档阶段表述，不一致 rc=1（有违规；2 只用于「没判成」）")
    st.set_defaults(func=commands["cmd_stages"])

    sx = sub.add_parser("skillxref", help="技能卡↔执行层对账：子命令/判词/证据位/交付闸（docs/818）", parents=[common])
    sx.set_defaults(func=commands["cmd_skillxref"])

    ld = sub.add_parser("ledgerdrift", help="账本 verdict 与首屏 verdict 的方向性偏差（docs/819，只读）", parents=[common])
    ld.set_defaults(func=commands["cmd_ledgerdrift"])

    fe = sub.add_parser("forensics", help="形变超线边归因（GLB 直读，不开 Blender）", parents=[common])
    fe.add_argument("--glb", required=True)
    fe.add_argument("--bone", default=None, help="只测名字含该子串的骨")
    fe.add_argument("--deg", type=float, default=45.0)
    fe.add_argument("--top", type=int, default=15)
    fe.add_argument("--max-poses", type=int, default=None)
    fe.add_argument("--rows", action="store_true", help="JSON 保留全部姿态明细")
    fe.add_argument("--out", default=None)
    fe.set_defaults(func=commands["cmd_forensics"])

    br = sub.add_parser("brief", help="单资产简报：阶段指针/known_limits 全文/该读文档/.work 清单（只读，不开 Blender）",
                        parents=[common])
    br.add_argument("path", nargs="?", default=".", help="资产树根")
    br.add_argument("--asset", default="", help="资产目录名子串，如 芦花 / luhua")
    br.set_defaults(func=commands["cmd_brief"])

    dl = sub.add_parser("docslint", help="文档层一致性：README 收录双向/docs 互引悬空/STAGE_DOCS 分发指向存在性/清单条目链接形态",
                        parents=[common])
    dl.add_argument("path", nargs="?", default=".", help="仓库根")
    dl.add_argument("--fix", action="store_true",
                    help="把全量清单首列裸文件名 `NNN-xxx.md` 就地转成真链接 [x](x)（只动清单章节，先修后查）")
    dl.set_defaults(func=commands["cmd_docslint"])

    de = sub.add_parser("dead-evidence", help="死证据指针存量债清单（219 料出库后 docs 里的死链，销账用）",
                        parents=[common])
    de.add_argument("path", nargs="?", default=".", help="仓库根")
    de.add_argument("--json", action="store_true", help="机读输出")
    de.set_defaults(func=commands["cmd_dead_evidence"])

    tl = sub.add_parser("toollint", help="工具索引覆盖率：_rigcheck/*.py 是否都在 docs/016 挂过一行",
                        parents=[common])
    tl.add_argument("path", nargs="?", default=".", help="仓库根")
    tl.add_argument("--provenance-out", default=None, help="把结论 + 输入来源指纹落成 json")
    tl.add_argument("--read-mode", default="worktree", choices=("worktree", "index", "committed"),
                    help="声明本次实际读的是哪棵树（CI 用 committed）")
    tl.set_defaults(func=commands["cmd_toollint"])

    tb = sub.add_parser("table", help="文档生成块：机器可导出片段的生成/校验（--write 重写 / 默认只报）",
                        parents=[common])
    tb.add_argument("path", nargs="?", default=".", help="仓库根")
    # --write 与 --check 互斥：前者改盘、后者只比对（CI 走 --check）。
    # 默认（两个都不给）本来就等于 --check，但 docs 里到处写的是 `table --check`，
    # 而 argparse 之前根本不认这个旗标——照文档敲命令会直接 usage 报错。
    tb_g = tb.add_mutually_exclusive_group()
    tb_g.add_argument("--write", action="store_true", help="按现算结果重写所有 <!-- auto:xxx --> 块")
    tb_g.add_argument("--check", action="store_true",
                      help="只比对不写（CI 用；默认行为，显式给出便于流水线自证）")
    tb.add_argument("--allow-shrink", action="store_true",
                    help="允许「数据行数掉一半以上/真源不在盘」的覆盖（仅资产退役时用，默认拒写）")
    # 增量：只重算指定块（可重复）。213s 的全量 --write 里 tool-index 56s / docs-index 8.8s，
    # 改一行文档头时只该付那 8.8s，不该陪跑全树扫描。
    tb.add_argument("--only", action="append", default=None, metavar="BLOCK",
                    help="只重算指定生成块（如 --only docs-index，可重复）")
    # 指针重写实测 122s 且通常 0 处改动；块重写与指针修正是两件事，给个显式退出口。
    tb.add_argument("--skip-pointer", action="store_true",
                    help="跳过散文里的旧脚本名重写（实测常 0 处，122s）")
    tb.add_argument("--staged", action="store_true",
                    help="以 git index 暂存快照为准（新文档与 INDEX 同提交：先 add 文档，再 table --write --staged，add INDEX）")
    tb.set_defaults(func=commands["cmd_table"])

    hl = sub.add_parser("health", help="入口网格健康检查（只读）：3F/V、重复顶点率、连通岛中位；只建议 weld 不执行（docs/1071）",
                        parents=[common])
    hl.add_argument("src", help="blend 或 glb 路径")
    _add_json_file(hl)
    hl.add_argument("--dup", type=float, default=None, help="重复顶点判定距离（默认 1e-4）")
    hl.set_defaults(func=commands["cmd_health"])

    st = sub.add_parser("step", help="块界/件界位移阶跃（只读）：4 个极端姿态下的位移比、绝对 mm、按间距分桶",
                        parents=[common])
    st.add_argument("blend", help="已绑权重的 blend")
    _add_json_file(st)
    st.set_defaults(func=commands["cmd_step"])

    mg = sub.add_parser("magnitude",
                        help="形变量级报告项：峰值mm / 超线边 / 每千面 + 同资产回归（docs/738 方案 B；只报不改判）",
                        parents=[common])
    mg.add_argument("--asset", default=None, help="只报名字含此子串的资产（默认全树）")
    _add_json_file(mg)
    mg.set_defaults(func=commands["cmd_magnitude"])

    dd = sub.add_parser("docdup", help="文档近重复检测：同一结论带数字养在 N 处（与 docgen「数字只活在一处」互补）",
                        parents=[common])
    dd.add_argument("path", nargs="?", default=".", help="仓库根")
    dd.add_argument("--include-notes", action="store_true",
                    help="把资产 说明.md 也纳入扫描（默认排除：手写阶段指针样板会误报）")
    dd.add_argument("--contain-pct", type=float, default=40.0,
                    help="文件对包含率阈值（%%，默认 40：较小文件的 40%% 片段在另一个里）")
    dd.add_argument("--min-sent", type=int, default=24,
                    help="跨文件逐字同句的最短长度（默认 24 字，越低误报越多）")
    dd.set_defaults(func=commands["cmd_docdup"])

    du = sub.add_parser("dedup", help="统一查重：一条命令聚合三层（文件重复/文档结论/接手悬空），只读不阻断",
                        parents=[common])
    du.add_argument("path", nargs="?", default=".", help="仓库根")
    du.add_argument("--min-size-kb", type=int, default=1, help="重复文件检测的最小文件 KB（默认 1）")
    du.add_argument("--top", type=int, default=10, help="每层最多列几条明细（默认 10）")
    du.add_argument("--include-notes", action="store_true", help="文档层把资产 说明.md 也纳入（默认排除）")
    du.add_argument("--skip-docs", action="store_true", help="跳过第②层文档结论查重")
    du.add_argument("--refresh-status", action="store_true", help="第③层前先重跑 status（会写 status.json；默认读现成）")
    du.add_argument("--json", dest="json_out", default=None,
                    help="把文件级读数写到指定 json（默认 _rigcheck/reports/dedup_files.json）")
    du.set_defaults(func=commands["cmd_dedup"])

    tf = sub.add_parser("topofl",
                        help="布线规则度：四边面翻转/奇异点连片/相邻面积比/边长CV（只读，不开 Blender）",
                        parents=[common])
    tf.add_argument("mesh", nargs="*", help="一个或多个 .obj（源件/成品件都行）")
    tf.add_argument("--tree", default=None, help="扫这棵树下的全部 *.obj")
    tf.add_argument("--json", dest="json_out", default=None, help="读数落盘到指定 json")
    tf.add_argument("--ref", default=None, help="参考件 obj：测双向表面偏差并判是否同源")
    tf.set_defaults(func=commands["cmd_topoflow"])

    cr = sub.add_parser("critique", help="锐评结论台账校验：预先声明的主题域 + 三档 + 证据必挂 + 落地必填",
                        parents=[common])
    cr.add_argument("path", nargs="?", default=".", help="仓库根")
    cr.add_argument("--provenance-out", default=None, help="把本次结论 + 来源指纹落成 json")
    cr.add_argument("--read-mode", default="worktree", choices=("worktree", "index", "committed"),
                    help="声明本次实际读的是哪棵树（不许猜）")
    cr.add_argument("--baseline", default=None,
                    help="棘轮基线 json：来源指纹不一致/缺失则拒绝采纳（退出码 3）")
    cr.set_defaults(func=commands["cmd_critique"])

    fc = sub.add_parser("flowcheck", help="单资产流程完整性体检（旧 S0–S6 阶段序号，历史工具；抓漏步骤/带病前进；全树请逐个资产跑）",
                        parents=[common])
    fc.add_argument("asset", help="资产目录（单资产：取件策略会抓目录内第一个 OBJ + 绑定成品 DEC 指针 GLB）")
    fc.add_argument("--json", dest="json_out", default=None,
                   help="机读读数落盘到指定 json（R46-F22：此前 run.py 入口截断了 flowcheck.py 的 --json，透传后接得进闸门）")
    fc.set_defaults(func=commands["cmd_flowcheck"])

    sn = sub.add_parser("snapshot",
                        help="闸门读数快照 + 差集（只读归因：哪项变了、落在谁的域；不重跑慢闸门）",
                        parents=[common])
    sn.add_argument("--dry-run", action="store_true", help="现算并比，不写盘")
    sn.add_argument("--show", action="store_true", help="只读盘上最新快照，不现算")
    sn.add_argument("--json-out", default=None,
                    help="快照落点（默认 reports/checks/snapshot.json）")
    sn.set_defaults(func=commands["cmd_snapshot"])

    lg = sub.add_parser("ledger",
                       help="账仓健康读数：脏件分类 / 已跟踪却不在盘的件 / 判词（D11）",
                       parents=[common])
    lg.add_argument("--check", action="store_true", help="只判词：RED 退出 1（pre-commit/doctor 用）")
    lg.add_argument("--json-out", default=None, help="落盘 json（默认不写）")
    lg.add_argument("--list-missing", action="store_true", help="逐件列出已跟踪却不在盘的件")
    lg.add_argument("--growth", action="store_true", help="近 N 天新增件按二级目录聚类（D13）")
    lg.add_argument("--days", type=int, default=7, help="growth 窗口天数（默认 7）")
    lg.add_argument("--top", type=int, default=12, help="growth 只列前 N 个目录")
    lg.set_defaults(func=commands["cmd_ledger"])

    fz = sub.add_parser("freeze",
                        help="冻结名单体检：缺项率判失真 / --prune 删已失效条目（D12）",
                        parents=[common])
    fz.add_argument("--check", action="store_true", help="只报数与失真判词（缺项率 >80%% 红、>50%% 黄）")
    fz.add_argument("--prune", action="store_true", help="删失效条目（默认 dry-run）")
    fz.add_argument("--write", action="store_true", help="配合 --prune：真改 baseline 文件")
    fz.add_argument("--json-out", default=None, help="三份名单读数落盘 json")
    fz.set_defaults(func=commands["cmd_freeze"])

    tl2 = sub.add_parser("tools",
                         help="脚本登记（规则 17 执行端）：增量未收编清单 / --register 先验入口再写名单",
                         parents=[common])
    tl2.add_argument("--register", default=None, metavar="STEM",
                     help="登记 _rigcheck/<STEM>.py；没入口默认拒绝")
    tl2.add_argument("--freeze", action="store_true",
                     help="没入口但确属一次性/直跑件：写进 scripts_root_added.txt 旁路名单")
    tl2.add_argument("--why", default="", help="--freeze 必须给理由（写进审计行）")
    tl2.add_argument("--tree", action="store_true",
                     help="按职能族列出全部脚本（默认给族×件数×样例；配 --family 展开一族）")
    tl2.add_argument("--family", default="", help="配合 --tree：只列这一族（族名见 --tree 表）")
    tl2.add_argument("--draft", action="store_true",
                     help="给全部未收编脚本生成 TOOLS 台账草稿（purpose 取 docstring 首句，只读）")
    tl2.set_defaults(func=commands["cmd_tools"])


def _parse_render(sub, common, commands):
    """render —— 9 个命令的声明（从 build_parser 按域切出，纯搬家）。"""
    ep = sub.add_parser("eyeprobe", help="眼部 UV 岛准入探针：眼睛是独立件还是画在脸贴图上（docs/778）",
                        parents=[common])
    ep.add_argument("path", nargs="?", default=".", help="单个 .glb 文件")
    ep.add_argument("--out", help="机读读数落盘路径（可选）")
    ep.add_argument("--strict", action="store_true", help="EYE_PAINTED_NO_ISLAND 时退出码 2（默认只报告）")
    ep.set_defaults(func=commands["cmd_eyeprobe"])

    rs = sub.add_parser("response", help="件×骨响应体检：该动的件动了没有（docs/1067 §六点十二）",
                        parents=[common])
    rs.add_argument("--blend", required=True)
    rs.add_argument("--deg", type=float, default=90.0, help="摆骨角度（默认 90°）")
    rs.add_argument("--rmin", type=float, default=0.5, help="响应率合格线 R = p95 位移/骨弧长")
    rs.add_argument("--anchor-top", type=int, default=2, help="每件取票数前 N 的骨当候选")
    rs.add_argument("--out", help="机读读数落盘（JSON）")
    rs.add_argument("--quiet", action="store_true")
    rs.set_defaults(func=commands["cmd_response"])

    w = sub.add_parser("where", help="指定骨/轴/角度，定位最坏的边", parents=[common])
    w.add_argument("--blend", required=True)
    w.add_argument("--bone", default="chest")
    w.add_argument("--axis", default="X")
    w.add_argument("--deg", type=float, default=15.0)
    w.add_argument("--top", type=int, default=6)
    w.add_argument("--out", help="机读读数落盘路径（可选）")
    w.add_argument("--pure-weights", dest="pure_weights", action="store_true",
                   help="静音约束只量权重（约束驱动的 DEF 骨摆不动时用，docs/762）")
    w.add_argument("--via-controls", dest="via_controls", action="store_true",
                   help="摆驱动控制骨（DEF-x → x_fk，必要时切 IK_FK=1），交付姿态口径（docs/762）")
    w.set_defaults(func=commands["cmd_where"])

    cs = sub.add_parser("controls", help="控制骨口径形变复测：摆驱动骨跑整轮姿态（docs/763）",
                        parents=[common])
    cs.add_argument("--blend", required=True)
    cs.add_argument("--out", required=True, help="机读读数落盘（JSON）")
    cs.add_argument("--deg", type=float, default=45.0)
    cs.add_argument("--bones", default="", help="只测这些骨（逗号分隔子串）")
    cs.add_argument("--top", type=int, default=8)
    cs.set_defaults(func=commands["cmd_controls"])

    pb = sub.add_parser("playback", help="动作播后体检：腿/臂/脚摆 + IK_FK/slot 修复（docs/764）",
                        parents=[common])
    pb.add_argument("--blend", required=True)
    pb.add_argument("--clip", default="idle,walk_cycle", help="逗号分隔的 action 子串")
    pb.add_argument("--out", default=None, help="机读读数落盘（JSON）")
    pb.add_argument("--fix", action="store_true", help="IK_FK→1.0 + slot 改名")
    pb.add_argument("--write", default=None, help="--fix 的另存路径（必须显式给，不原地覆盖）")
    pb.add_argument("--strict", action="store_true", help="有非 PLAYS 的 clip ⇒ 退出码 3")
    pb.set_defaults(func=commands["cmd_playback"])

    ed = sub.add_parser("eyediag", help="眼部闭合件诊断：深度/骨通道/标注图（docs/842）",
                        parents=[common])
    ed.add_argument("--blend", default="", help="读 .blend（--selftest 时可空）")
    ed.add_argument("--head", default="")
    ed.add_argument("--parts", default="")
    ed.add_argument("--armature", default="")
    ed.add_argument("--pose-deg", dest="pose_deg", type=float, default=20.0)
    ed.add_argument("--shift-mm", dest="shift_mm", type=float, default=4.5)
    ed.add_argument("--ortho", type=float, default=0.28)
    ed.add_argument("--res", default="1024x1024", help="12-07 统一单帧 1024²")
    ed.add_argument("--z", type=float, default=0.895)
    ed.add_argument("--out", default=None, help="读数 json 路径")
    ed.add_argument("--sheet", default=None, help="标注图路径（给了才渲+画）")
    ed.add_argument("--sweep", default="-3,-1.5,0,1.5,3,4.5,6", help="逐档行程渲染（mm，逗号分隔）")
    ed.add_argument("--selftest", action="store_true")
    ed.set_defaults(func=commands["cmd_eyediag"])

    sh = sub.add_parser("shots", help="标准验收三视图：正交 front/side/back + 三联拼图 → reports/shots_*；同址落 <stem>_facing.json（逐件正面轴，供 UV 热区投影选平面）。三档：默认 EEVEE / --fast 灰模 / --cel 迭代预览",
                        parents=[common])
    sh.add_argument("--glb", default="")
    sh.add_argument("--obj", default="")
    sh.add_argument("--blend", default="")
    sh.add_argument("--outdir", default="", help="默认 _rigcheck/reports/shots/<文件名>/（--cel 落 shots_cel_<文件名>/）")
    sh.add_argument("--size", type=int, default=1024)
    sh.add_argument("--fast", action="store_true",
                    help="Workbench 灰模（结构目检约 5s；观感/贴图裁定仍用 EEVEE）")
    sh.add_argument("--cel", action="store_true",
                    help="cel 迭代预览（四阶硬色阶+rim；不判验收，manifest acceptance=false，整体跳过 view_selfcheck）")
    sh.add_argument("--cel-hair", action="store_true",
                    help="cel 额外开 hair 三件套（Z 渐变/竖丝/天使环）；默认关")
    sh.add_argument("--diff-prev", default="",
                    help="与上次同结构截图目录逐张比（改前=上次、改后=本次）：打印读数并落 shotdiff.json + diff/ 红图")
    sh.add_argument("--baseline-store", default=None, help="baseline_edges.json（C2 同帧边缘记录）")
    sh.add_argument("--asset-id", default=None, help="基线库资产键（默认 outdir 名）")
    sh.add_argument("--env-hash", default=None, help="环境指纹（baseline-store 必填）")
    sh.add_argument("--pose-mode", choices=["as-saved", "rest"], default="as-saved",
                    help="as-saved=源文件当前动作/帧；rest=临时切骨架 REST（不改源件）")
    sh.add_argument("--front-axis", default="",
                    help="人工正面轴覆盖（+X/-X/+Y/-Y 或 [x,y,z]）；只走 legacy，落 <stem>_facing.json 后可在后续运行复用")
    sh.set_defaults(func=commands["cmd_shots"])

    ov = sub.add_parser("overlay", help="设定图正视图叠模型正视图：轮廓 IoU/分带/长宽比 + 反自欺对照（辅助尺子，不进闸门）",
                        parents=[common])
    ov.add_argument("--glb", default="", help="模型文件（交付 GLB 或白模 OBJ；不给就用 --asset 的当前指针件）")
    ov.add_argument("--view", default="front", choices=["front", "back"],
                    help="对照视角：front=立绘正面（默认）；back=白模背板对照，需 --ref 配 views/back.png（docs/223）")
    ov.add_argument("--front", default="", choices=["", "+X", "-X", "+Y", "-Y"],
                    help="手工登记模型正面轴（白模几何判据低置信时的入口；按生成线成族，docs/184）")
    ov.add_argument("--asset", default="", help="资产目录或 asset.json → 自动取当前指针件")
    ov.add_argument("--ref", default="", help="单张竖版立绘/设定图 PNG（不给就取 asset.json 的 refs.character_art）")
    ov.add_argument("--outfit", default="",
                    help="多服饰资产：取 refs.outfits.<服装>.character_art 作基准（单资产/单件模式）")
    ov.add_argument("--all", action="store_true",
                    help="全树刷一遍：登记了基准立绘的件都重测，并标出读数已过期的")
    ov.add_argument("--check", action="store_true",
                    help="只查新鲜度（不渲）：现有读数是否还作废（交付件/立绘/工具换没换）")
    ov.add_argument("--outdir", default="", help="默认 _rigcheck/reports/")
    ov.set_defaults(func=commands["cmd_overlay"])

    sv = sub.add_parser("serve", help="启动资产控制台（defect_viewer，本机回环）", parents=[common])
    sv.add_argument("--port", type=int, default=8123)
    sv.add_argument("--log", default=None,
                    help="操作日记落盘路径（155）；默认 reports/serve.log，传 none 关闭")
    sv.set_defaults(func=commands["cmd_serve"])


def _parse_misc(sub, common, commands):
    """misc —— 11 个命令的声明（从 build_parser 按域切出，纯搬家）。"""
    g = sub.add_parser("hooks", help="六仓 pre-commit 闸体检：进库≠生效（--fix 设 core.hooksPath）",
                       parents=[common])
    g.add_argument("--root", default="", help="六仓共同的父目录，默认工具仓上一级")
    g.add_argument("--fix", action="store_true", help="把 hooksPath 设成 .githooks 并补执行位，修完重读")
    g.add_argument("--out", default="", help="读数落 JSON")
    g.set_defaults(func=commands["cmd_hooks"])

    up = sub.add_parser("unpack", help="meshopt/draco 压缩 glb → 纯字节可读 glb（下游渲染器与探针前置）",
                        parents=[common])
    up.add_argument("path", nargs="?", default=".", help="单个 .glb 文件")
    up.add_argument("--out", default=None, help="输出路径（默认 <stem>_plain.glb）")
    up.set_defaults(func=commands["cmd_unpack"])

    rt = sub.add_parser("route", help="裙骨级联读数诊断：failure_class → 推荐/禁走路线（不开 Blender）",
                        parents=[common])
    rt.add_argument("cascade", help="skirt_cascade_probe.py 输出的 JSON")
    rt.add_argument("--leaves", type=int, default=3, help="当前裙骨层数（默认 3）")
    rt.add_argument("--out", help="机读读数落盘路径（可选）")
    rt.set_defaults(func=commands["cmd_route"])

    s = sub.add_parser("status", help="全树状态刷新：阶段指针/版本链/悬空指针/待重生成清单（只读，不开 Blender）",
                       parents=[common])
    s.add_argument("path", nargs="?", default=".", help="资产树根")
    s.add_argument("--layer", choices=["auto", "invar", "full"], default="auto",
                   help="分层：auto=仓根有 .invar-only 即按不变量层（交付件不在本层）；"
                        "invar/full 强制。不变量层只豁免交付指针，生成源丢了照样红")
    s.add_argument("--binding-root", default="",
                   help="绑定件所在的另一个根（分层：资产与交付件物理分居）。"
                        "指针解析追加 <bind>/<指针> 与 <bind>/<资产名>/<指针> 两个候选；"
                        "也可用环境变量 RIGCHECK_BINDING")
    s.add_argument("--json", help="状态 json 输出位置（默认 _rigcheck/reports/status.json）")
    s.set_defaults(func=commands["cmd_status"])

    tk = sub.add_parser("task", help="任务卡：现在哪个阶段、卡在哪、下一步跑什么（docs/792）",
                        parents=[common])
    tk.add_argument("asset", nargs="?", default=None, help="资产目录（rigcheck-dist/xxx）")
    tk.add_argument("--all", action="store_true", help="全部资产各出一张")
    tk.set_defaults(func=commands["cmd_task"])

    ec = sub.add_parser("entrycheck", help="入口收敛守卫：AGENTS 只许是红线、skill 是操作事实源（docs/1020）",
                        parents=[common])
    ec.set_defaults(func=commands["cmd_entrycheck"])

    ar = sub.add_parser("archive", help="归档候选与退役动作：--list 只读，给 stem 才移动（docs/797）",
                        parents=[common])
    ar.add_argument("--list", action="store_true")
    ar.add_argument("stems", nargs="*")
    ar.set_defaults(func=commands["cmd_archive"])

    rp = sub.add_parser("raw", help="通用启动器：按 TOOLS 台账跑「没有独立子命令」的直跑件（docs/804）",
                        parents=[common])
    rp.add_argument("tool", help="TOOLS 里的名字（如 bone_extent / part_peek）")
    rp.add_argument("--blend", default=None, help="blender_file 类的场景文件（blender_script 可省）")
    rp.add_argument("rest", nargs=argparse.REMAINDER, help="`--` 之后的参数原样透传")
    rp.set_defaults(func=commands["cmd_raw"])

    lp = sub.add_parser("relink", help="账 vs 盘：asset.json 的 glb 缺失时，报能否从 .blend 重导（docs/806）",
                        parents=[common])
    lp.add_argument("--write", action="store_true", help="真重导（默认只报；不自动改 asset.json）")
    lp.add_argument("--strict", action="store_true", help="有不可重导项时 rc=1（默认只读恒 0）")
    lp.add_argument("--out-dir", default=os.path.join(tempfile.gettempdir(), "relink_out"),
                    help="--write 的三段链产物落点（默认系统临时目录/relink_out，不动资产）")
    lp.add_argument("--inplace", action="store_true",
                    help="落回账里 files.glb 指的真实路径（默认落 --out-dir）")
    lp.add_argument("--stamp", action="store_true",
                    help="用盘上现有 GLB 更新账里 glb_sha/glb_mb/sha_src（备份 .bak）")
    lp.set_defaults(func=commands["cmd_relink"])

    gi = sub.add_parser("genintake",
                        help="生成批登记一次过（705）：zip/模型 → 规范改名入库 → 逐件体检+两两Δ → 刷 status/变体页 → 出可贴 `说明.md` 的表（119 §五）",
                        parents=[common])
    gi.add_argument("asset", help="资产目录名（仓库根下）")
    gi.add_argument("--zip", dest="zips", nargs="+", required=True,
                    help="下载包/模型文件/目录/通配，可多个（121：包名会骗人，按扩展名重命名；"
                         "FBX 为权威源，入库自动转焊后 OBJ，docs/714）")
    gi.add_argument("--dst", default=None, help="入库子目录（默认 生成源（tripo3d-p2）/智能网格）")
    gi.add_argument("--force", action="store_true", help="允许覆盖同名异内容件")
    _add_asset_root(gi, "资产根（默认自动探测资源区 rigcheck-assets：嵌套 B / 平级 A 都认；"
                        "生成源放错仓会被落点自检拦下，显式传则覆盖，docs/740）")
    gi.set_defaults(func=commands["cmd_genintake"])

    fs = sub.add_parser("fbxsunset",
                        help="FBX→OBJ 覆盖只读扫描（714）：逐件比对 FBX 与同 stem OBJ，提示可移除 FBX / 保留带骨件 / 待转换件；不删不改",
                        parents=[common])
    fs.add_argument("--root", default=str(default_asset_root()),
                    help="资产根（默认 rigcheck-assets）")
    fs.add_argument("--refresh-meta", action="store_true",
                    help="忽略 size+mtime 缓存，用 Blender 重探全部 FBX")
    fs.add_argument("--json", dest="json_out", default=None,
                    help="机读报告落盘路径（可选；不传则不写文件）")
    fs.add_argument("--quiet", action="store_true", help="不打印 Blender 探测进度")
    fs.add_argument("--list-limit", type=int, default=20,
                    help="终端每类最多列几条（默认 20；0=全部）")
    fs.set_defaults(func=commands["cmd_fbxsunset"])

    ss = sub.add_parser("sheetsunset",
                        help="四视图拼图/多视图只读扫描：三视图输入源已有可用单图（front+≥1其他视角）时，提醒删除整件三视图/ 拼图；不删不改",
                        parents=[common])
    ss.add_argument("--root", default=str(default_asset_root()),
                    help="资产根（默认 rigcheck-assets）")
    ss.add_argument("--json", dest="json_out", default=None,
                    help="机读报告落盘路径（可选；不传则不写文件）")
    ss.add_argument("--list-limit", type=int, default=20,
                    help="终端每类最多列几个服装层（默认 20；0=全部）")
    ss.set_defaults(func=commands["cmd_sheetsunset"])

    it = sub.add_parser("intake",
                        help="下载目录进门分析（122）：散件/zip 待认领时快速层；已知资产+批变体走 genintake",
                        parents=[common])
    it.add_argument("--dir", default=None, help="监听目录（默认 ~/Downloads）")
    it.add_argument("--file", default=None, help="只分析这一个文件/zip")
    it.add_argument("--state", default=None, help="增量状态 JSON（默认 reports/intake_state.json）")
    it.add_argument("--loop", type=int, default=0, metavar="SEC", help="常驻轮询秒数（与 cron 二选一）")
    it.set_defaults(func=commands["cmd_intake"])

    ri = sub.add_parser("refintake",
                        help="参考图入库收口（2026-12-18 根治槽位覆盖事故）：multiview/upscaled → 服装层三视图输入源，"
                             "落盘前强制槽位冲突 + 服装归属双硬闸；拼图/读数自动，说明.md/refs 仍手工",
                        parents=[common])
    ri.add_argument("asset", help="资产目录名（资源区 rigcheck-assets 下）")
    ri.add_argument("--outfit", default=None, help="服装层名（必传；不传列出已知服装层）")
    ri.add_argument("--zip", dest="zips", nargs="+", required=True,
                    help="图/目录/通配，可多个；multiview_N 按官方键序 0–3=前/左/后/右，upscaled_* 当 T-pose")
    ri.add_argument("--force", action="store_true",
                    help="覆盖已提交槽位（篡改已入库台账，需人工签收）")
    ri.add_argument("--accept-mismatch", action="store_true", help="放行疑似串槽（记录进读数）")
    _add_asset_root(ri, "资产根（默认自动探测资源区 rigcheck-assets；参考图放错仓会被落点自检拦下）")
    ri.set_defaults(func=commands["cmd_refintake"])
