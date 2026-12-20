# -*- coding: utf-8 -*-
"""texgen_routes.py — 贴图生成路线表与选路判据（texgen 族判据单源）。

回答「这件资产该走哪条贴图生成路线、为什么、缺什么、产出什么、怎么验收」。
本文件只放判据与路线说明，不读写盘；规划器在 texgen_plan.py，任务书在 texgen_brief.py，
上色后验收在 texgen_check.py。

与既有资料的关系（不另起口径）：
- 路线 A–D 的口径来自 `.agents/skills/3d-asset-pipeline/references/` 的
  g2-texture-first / g2-texture-patch / tutorial-texture-routes 三张卡；
- 路线 E（AI 上色）是 2026-12-19 新增的外部 AI 桌面代理工作流：
  先把工程文件与参考图交给 AI 分析网格/UV/材质球并出方案，确认后再上色，
  可要求程序化节点或烘成贴图；还原度通常为 6–9 成（默认按 7.5 成验收），
  观感仍由用户目检，不写成机器读数；
- 硬闸沿用 AGENTS / rigcheck_util：焊后 UV 岛 > 200 不做采样型取色/投影；
  UV 大面积重叠（>0.5）不做图集烘焙；贴图默认 2K（4K/8K 只走特写或贴图迁移）。
"""
from __future__ import annotations

import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from rigcheck_util import UV_ISLAND_GATE  # noqa: E402  阈值权威常量（不在族内重复定义）

UV_OVERLAP_GATE = 0.5
DEFAULT_RES = 2048
DEFAULT_TARGET = 0.75
TARGET_BAND = (0.6, 0.9)

# 观感三维度（借鉴 MVPainter / AniTex 的评测拆维：不拟合单一「还原度百分比」，交用户分维勾选）
QUALITY_RUBRIC = [
    {"id": "reference_alignment", "name": "参考图对齐", "what": "颜色 / 花纹 / 部件分色与参考图一致"},
    {"id": "geometry_texture_consistency", "name": "几何-贴图一致", "what": "UV 接缝不错位、无跨壳串色、无遮挡轮廓"},
    {"id": "local_quality", "name": "局部质量", "what": "近看清晰不糊、无明显脏斑或漏色"},
]
# 多视图方案的起点视角（借鉴 StableGen / MotionSmith Surface / UltraTex：6 标准视图起步，对角视图按需补）
VIEW_PLAN = {
    "start": 6,
    "canonical": ["front", "back", "left", "right", "top", "bottom"],
    "optional_diagonal": 4,
    "note": "先 6 标准视图；6+4 对角精修按需开；视角越多/分辨率越高不保证烘焙更好",
}

ROUTE_ALIASES = {
    "auto": "auto",
    "tripo": "A_TRIPO_PBR",
    "local-paint": "A_LOCAL_PAINT",
    "project": "B_PROJECT_BAKE",
    "figure": "C_FIGURE_ALIGN",
    "zero-uv": "D_ZERO_UV_BAKE",
    "ai": "ai",  # 由 deliver 决定 E_AI_PROCEDURAL / E_AI_TEXTURE
    "patch": "PATCH_EXISTING",
    "A_TRIPO_PBR": "A_TRIPO_PBR",
    "A_LOCAL_PAINT": "A_LOCAL_PAINT",
    "B_PROJECT_BAKE": "B_PROJECT_BAKE",
    "C_FIGURE_ALIGN": "C_FIGURE_ALIGN",
    "D_ZERO_UV_BAKE": "D_ZERO_UV_BAKE",
    "E_AI_PROCEDURAL": "E_AI_PROCEDURAL",
    "E_AI_TEXTURE": "E_AI_TEXTURE",
    "PATCH_EXISTING": "PATCH_EXISTING",
    "NEEDS_INPUT": "NEEDS_INPUT",
}

ROUTES = {
    "A_TRIPO_PBR": {
        "name": "生成端直出 PBR（Tripo 网页/API）",
        "summary": "整模单网格或已封闭拆分件在 Tripo Texture 面板直出底图（+PBR 四通道）；"
                   "贴图与 UV 同源，不受 200 UV 岛闸门限制。",
        "needs": [
            "同一批参考图（四视图/立绘；提交前核对四图同批、面数 HUD、价签）",
            "白模已过 G1 出口体检并本地落盘",
            "明确分辨率档位与 Remove Lighting 开/关（两者与 PBR 是独立开关）",
        ],
        "outputs": [
            "贴图生成（<res>Kpbr）/ BaseColor + Normal + Roughness + Metallic",
            "或 贴图生成（<res>K-基色）/ 仅 BaseColor",
            "导出 GLB/OBJ 与贴图归档，四视图观感复核后进本地精修",
        ],
        "tools": [
            "python _rigcheck/run.py texture <out.glb>",
            "python _rigcheck/tools/glb/glb_texture_peek.py <out.glb> --json <读数.json>",
            "python _rigcheck/tools/glb/glb_uv_peek.py <out.glb> --json <读数.json>",
        ],
        "acceptance": [
            "机器：glb_texture_peek 无 NO_IMAGE / EXTERNAL_IMG / NON_POT / BROKEN_TEXTURE_REF",
            "机器：glb_uv_peek 的 UV 岛数与 UV 件一致",
            "用户：四视图观感五项（接缝错位/颜色跑位/串色/糊/四视图一致性）逐项勾选",
        ],
        "caveats": [
            "2K 直出通常只有一张 BaseColor；要 PBR 四件套需在面板选四件套或另走 PBR 生成",
            "几何有非流形/翻面先回 G1；4K 只会把缺陷放大",
        ],
        "doc": ".agents/skills/3d-asset-pipeline/references/g2-texture-first.md",
    },
    "A_LOCAL_PAINT": {
        "name": "本地生成端直出（Hunyuan3D-Paint 2.1 / ComfyUI UltraTex / StableGen）",
        "summary": "开源本地模型给已有网格上色：Hunyuan3D-Paint 2.1（mesh+参考图直出 PBR，约 21GB 显存）；"
                   "ComfyUI UltraTex（已有 UV 的网格+1 张参考图，6 向 world-normal 引导多视图，烘焙回 UV，输出 PBR GLB）；"
                   "StableGen（相机多视图投影，可见性/法向夹角加权 + 深度/部件护栏防串色，支持 Masked Edit 局部重绘）。",
        "needs": [
            "参考图（1 张正面即可起步；多视图更稳）",
            "已有 UV（UltraTex / StableGen 需要；无 UV 先走 D 或 UV 卡）",
            "本机 / 局域网 ComfyUI 或足够显存（Hunyuan3D-Paint 2.1 纹理推理约 21GB；UltraTex 模板权重合计约 13GB）",
            "确认模型许可（UltraTex 基于 FLUX.2 Klein：非商用许可）",
        ],
        "outputs": [
            "PBR GLB / 贴图（UltraTex 默认 4K，交付前按本仓默认降到 2K）",
            "BaseColor + Roughness + Metallic（及可选 Normal / AO）",
        ],
        "tools": [
            "ComfyUI 模板：UltraTex: Texture a 3D Model（6 向法线渲染 → 参考图引导 → 烘焙回 UV）",
            "StableGen Blender 插件：ComfyUI 后端 + 多相机投影 + Bake（DPPG 防跨部件串色）",
            "Hunyuan3D-Paint 2.1：python3 demo.py（mesh.glb + image.png → textured_mesh.glb）",
        ],
        "acceptance": [
            "机器：texgen_check PASS；glb_uv_peek 的 UV 岛数/材质数与上色前一致",
            "用户：四视图观感三维度（参考图对齐 / 几何-贴图一致 / 局部质量）逐项勾选",
        ],
        "caveats": [
            "显存门槛高：先量显存再决定本地跑还是回 A_TRIPO_PBR",
            "UltraTex 默认 4K 与本仓 2K 默认冲突：交付前降到 2048",
            "多视图增多/分辨率提高不保证烘焙更好；先 6 标准视图，再按需加 4 对角精修",
            "投影类方案（StableGen / B）要检查视角覆盖：未被任何相机看到的表面会落到 fallback 色",
        ],
        "doc": ".agents/skills/3d-asset-pipeline/references/tutorial-texture-routes.md（路线 A 本地延伸）",
    },
    "B_PROJECT_BAKE": {
        "name": "多视图投影 + 本地烘焙",
        "summary": "已有干净 UV 的整模，用四视图/立绘做 Project from View 再烘焙到 UV 图集。",
        "needs": [
            "可用 UV：焊后 UV 岛 ≤ 200 且 uv_overlap ≤ 0.5",
            "四视图/立绘与模型朝向、比例对得齐",
            "视角覆盖表：每个部件由哪些机位覆盖，未覆盖表面写明 fallback 色",
            "UV 未冻结（已绑权重件不改 UV）",
        ],
        "outputs": [
            "BaseColor UV 贴图（2K 默认；烘焙必须留 margin 抗过滤/mipmap 渗边）",
            "可选 Normal/Roughness/Metallic 烘焙通道",
        ],
        "tools": [
            "python _rigcheck/run.py texture <out.glb>",
            "python _rigcheck/tools/glb/glb_texture_peek.py <out.glb> --json <读数.json>",
        ],
        "acceptance": [
            "机器：texgen_check PASS（基色/POT/无外链/尺寸符合）",
            "用户：四视图观感五项逐项勾选",
        ],
        "caveats": [
            "投影式贴图天生有接缝病：视角交界可能错位、正面颜色渗到背面",
            "投影不要只按「看到就采」：按可见性 + 法向夹角加权，并在深度/部件边界加护栏（防手臂肤色溢到裙子）",
            "缓存每视角生成图：调权重/重投影只需重烘，不必重新生成",
            "UV 岛 > 200 时投影/取色不成立，回 UV 卡重展或改走 A/D/E",
        ],
        "doc": ".agents/skills/3d-asset-pipeline/references/tutorial-texture-routes.md",
    },
    "C_FIGURE_ALIGN": {
        "name": "手办图/立绘像素对齐",
        "summary": "二次元平涂、脸与眼睛要清楚时，用正交立绘/手办图与 UV 对齐后投影烘焙。",
        "needs": [
            "UV 岛 ≤ 200，脸部不是碎壳",
            "合规格的正交立绘/四视图（脸区清晰）",
            "二次元平涂风格优先；写实材质不适用",
        ],
        "outputs": [
            "对齐后的 BaseColor 2K/4K 贴图（默认 2K）",
            "脸/眼独立区域可单独提升分辨率",
        ],
        "tools": [
            "python _rigcheck/run.py texture <out.glb>",
            "python _rigcheck/tools/glb/glb_texture_peek.py <out.glb> --json <读数.json>",
        ],
        "acceptance": [
            "机器：texgen_check PASS",
            "用户：四视图观感五项逐项勾选（重点看脸区与花纹）",
        ],
        "caveats": [
            "4K 图集下虹膜也可能只有几十像素，放大图集只换线性提升",
            "输入立绘不清晰时先把输入问题解决，别在采样参数上反复试",
        ],
        "doc": ".agents/skills/3d-asset-pipeline/references/tutorial-texture-routes.md",
    },
    "D_ZERO_UV_BAKE": {
        "name": "零 UV 底色烘焙",
        "summary": "生成件没有 UV、只要大面积底色时，在 Blender 里按语义分区烘焙底图。",
        "needs": [
            "白模无 UV（vt=0）",
            "只需要大片底色，不要求花纹/眼白/高光等细节",
            "参考图（用于定颜色）",
        ],
        "outputs": [
            "自动展开 UV + 2048 底色贴图",
            "烘焙工程与四视图目检图",
        ],
        "tools": [
            "python _rigcheck/run.py shots --glb <烘焙产物>.glb --outdir <资产>/.work/shots",
            "python _rigcheck/texgen/texgen_check.py <烘焙产物>.glb --expect basecolor",
        ],
        "acceptance": [
            "机器：texgen_check PASS（基色存在、POT、无外链）",
            "用户：每轮重渲正面目检，确认色带没有串到别的部位",
        ],
        "caveats": [
            "语义近似档：眼白、高光、花纹、领线仍需手绘/精修",
            "分区按连通块，不按几何盒子（刘海壳与脸区间重叠会串色）",
            "已带 PBR 贴图的件不要重烘，直接用",
        ],
        "doc": ".agents/skills/3d-asset-pipeline/references/tutorial-texture-routes.md",
    },
    "E_AI_TEXTURE": {
        "name": "AI 上色 · 烘成贴图（外部 AI 桌面代理）",
        "summary": "把工程文件与参考图交给外部 AI 桌面代理（Codex/ChatGPT/Claude/DeepSeek 等）："
                   "先让它分析模型结构/UV/材质球并出方案，确认后再上色，最终落成 UV 贴图。",
        "needs": [
            "可用 UV（焊后岛 ≤ 200；超了先回 UV 卡降岛数，或改程序化/生成端直出）",
            "参考图：正/侧/背/特写至少 2 张（越全越稳；标注每张图对应部位）",
            "工程副本 + 检查点：原件不改，输出另存新文件",
            "外部 AI 桌面代理能打开 .blend 或能调用 Blender / MCP 执行脚本",
            "若用 Blender MCP：先读场景摘要（对象/材质/修改器/权重），改完用多视角截图自检",
        ],
        "outputs": [
            "BaseColor 贴图（默认 2048，2 的幂，留 ≥16px bleed）",
            "按需 PBR 四通道（Normal/Roughness/Metallic）",
            "带贴图的 .blend 与 GLB + 改动清单（改了哪些材质/节点/文件）",
        ],
        "tools": [
            "python _rigcheck/texgen/texgen_brief.py <模型> --ref <参考图> --route ai --out <任务书.md>",
            "python _rigcheck/texgen/texgen_check.py <out.glb> --expect basecolor --res 2048 --json <读数.json>",
            "python _rigcheck/run.py shots --glb <out.glb> --outdir <资产>/.work/shots",
        ],
        "acceptance": [
            "机器：texgen_check PASS（有 BaseColor、POT、无外链、尺寸符合预期）",
            "机器：texgen_check --before <上色前> 无 GEOMETRY_CHANGED / UV_CHANGED / MATERIAL_COUNT_CHANGED",
            "用户：参考图 vs 四视图逐项勾选「参考图对齐 / 几何-贴图一致 / 局部质量」三维度；目标 6–9 成（默认约 7.5 成）",
        ],
        "caveats": [
            "AI 上色还原度不如手动（常见 6–9 成），颜色/花纹可能有偏差，需用户目检",
            "参考图没覆盖的背面/内侧 = 推断区：要在方案里显式标注，不要伪装确定",
            "投影/烘焙类方案要有视角覆盖表；未覆盖表面会落到 fallback 色（逐视角可见性+法向夹角加权，深度/部件边界防串色）",
            "程序化节点不能直接进 GLB/VRM，交付前必须烘成贴图",
            "默认 2K；4K/8K 只给特写或贴图迁移，不默认烧额度",
            "已绑权重件 UV 冻结，不改 UV/拓扑；改前先存检查点，只改选中对象/材质",
        ],
        "doc": "texgen_brief.py 生成的《贴图生成任务书》",
    },
    "E_AI_PROCEDURAL": {
        "name": "AI 上色 · 程序化材质（外部 AI 桌面代理）",
        "summary": "外部 AI 在 .blend 里用节点/色阶/渐变/遮罩程序化着色，适合二次元平涂与无 UV 白模；"
                   "交付 GLB/VRM 前必须烘焙成贴图。",
        "needs": [
            "可打开 .blend 的 Blender + 外部 AI 桌面代理（可选 Blender MCP 做实时读场景/截图自检）",
            "参考图（正/侧/背/特写；标注对应部位）",
            "工程副本 + 检查点；只改选中对象/材质",
            "若最终交付 GLB/VRM：烘贴图前需有可用 UV（没有则先展 UV 或改走 D）",
        ],
        "outputs": [
            ".blend 程序化材质节点（节点/材质命名清楚，可复现）",
            "可选：烘焙出的 BaseColor（及 PBR）2K 贴图",
        ],
        "tools": [
            "python _rigcheck/texgen/texgen_brief.py <工程.blend> --ref <参考图> --route ai --deliver procedural --out <任务书.md>",
            "python _rigcheck/run.py shots --blend <工程.blend> --outdir <资产>/.work/shots",
            "python _rigcheck/texgen/texgen_check.py <out.glb> --expect basecolor --res 2048",
        ],
        "acceptance": [
            "机器：GLB 交付时 texgen_check PASS；GLB/VRM 不含程序化节点，必须见贴图",
            "机器：texgen_check --before <上色前> 无 GEOMETRY_CHANGED / UV_CHANGED / MATERIAL_COUNT_CHANGED",
            "用户：四视图与参考图并排，按「参考图对齐 / 几何-贴图一致 / 局部质量」三维度勾选；目标 6–9 成（默认约 7.5 成）",
        ],
        "caveats": [
            "程序化材质只在 Blender 内生效；GLB/VRM/游戏引擎看不到节点，必须烘贴图",
            "无 UV 时程序化可先出效果，但烘贴图前仍需展 UV",
            "不改网格拓扑/UV/权重/骨架，不删面；改前存检查点，可回退",
            "参考图未覆盖的部位标为推断区；三维度观感由用户勾选，不自行宣布通过",
        ],
        "doc": "texgen_brief.py 生成的《贴图生成任务书》",
    },
    "PATCH_EXISTING": {
        "name": "已有贴图 → 审计/本地修补",
        "summary": "已有完整或部分贴图时先审计沿用；缺通道用 texlink 补，观感问题走本地精修，不整件重做。",
        "needs": [
            "现有贴图可读（tex_audit 无新增红项）",
            "明确要补通道、修观感还是重上色（重上色走 E_AI_TEXTURE）",
        ],
        "outputs": [
            "审计读数（tex_audit / glb_texture_peek）",
            "修补后的贴图/材质与对照四视图",
        ],
        "tools": [
            "python _rigcheck/run.py texaudit --root rigcheck-assets --only <资产>",
            "python _rigcheck/tools/glb/glb_texture_peek.py <out.glb> --json <读数.json>",
        ],
        "acceptance": [
            "机器：texgen_check PASS",
            "用户：改前/改后同框四视图确认没有改坏",
        ],
        "caveats": [
            "已有贴图不要无脑重烘/重生成；先审计再决定",
            "贴图与网格版本错配时先修版本，不要拿旧贴图硬套",
        ],
        "doc": ".agents/skills/3d-asset-pipeline/references/g2-texture-patch.md",
    },
    "NEEDS_INPUT": {
        "name": "缺输入 → 先补齐再规划",
        "summary": "缺参考图或模型无法读取时，先补输入；没有颜色依据不猜颜色。",
        "needs": [
            "至少 1 张参考图（立绘/四视图/特写）或已有贴图作颜色源",
            "可读模型：.obj / .glb / .blend",
        ],
        "outputs": ["补齐后的输入清单与重新规划"],
        "tools": [
            "python _rigcheck/texgen/texgen_plan.py <模型> --ref <参考图>",
        ],
        "acceptance": ["输入齐全后重新运行 texgen_plan"],
        "caveats": ["无参考图时不要凭空猜配色，先回 G0 取参考"],
        "doc": "REPO_MAP.md",
    },
}

# 每条路线必须过的门禁 id（与 texgen_plan.evaluate_gates 对齐）
ROUTE_REQUIRED_GATES = {
    "A_TRIPO_PBR": ["references"],
    "A_LOCAL_PAINT": ["references"],
    "B_PROJECT_BAKE": ["references", "uv_present", "uv_islands", "uv_overlap"],
    "C_FIGURE_ALIGN": ["references", "uv_present", "uv_islands"],
    "D_ZERO_UV_BAKE": ["references"],
    "E_AI_TEXTURE": ["references", "uv_present", "uv_islands"],
    "E_AI_PROCEDURAL": ["references"],
    "PATCH_EXISTING": ["texture_present"],
    "NEEDS_INPUT": ["references"],
}


def normalize_route(route: str, deliver: str = "texture") -> str:
    """把用户别名归一成路线 id；'ai' 按 deliver 分到 E_AI_TEXTURE / E_AI_PROCEDURAL。"""
    key = (route or "auto").strip()
    low = key.lower()
    if low in ROUTE_ALIASES:
        key = ROUTE_ALIASES[low]
    elif key in ROUTE_ALIASES:
        key = ROUTE_ALIASES[key]
    else:
        raise ValueError(f"未知路线 {route!r}；可选：{', '.join(sorted(ROUTE_ALIASES))}")
    if key == "ai":
        return "E_AI_PROCEDURAL" if deliver == "procedural" else "E_AI_TEXTURE"
    if key == "auto":
        return "auto"
    return key


def evaluate_gates(feat: dict) -> list[dict]:
    """把实测/传入特征变成一组门禁；每项 {id,label,ok,detail}。ok 可以是 None=未测。"""
    gates = []

    def add(gid, label, ok, detail):
        gates.append({"id": gid, "label": label, "ok": ok, "detail": detail})

    refs = feat.get("references") or []
    add("references", "参考图", bool(refs),
        f"{len(refs)} 个参考输入" if refs else "缺参考图：无颜色依据，先回 G0 取参考")

    has_uv = feat.get("has_uv")
    if has_uv is True:
        add("uv_present", "UV 存在", True, f"vt={feat.get('vt')}")
    elif has_uv is False:
        add("uv_present", "UV 存在", False, "零 UV（vt=0）：不能直接贴图/采样；走 D 或先展 UV")
    else:
        add("uv_present", "UV 存在", None, "未测（.blend 需先跑 texprobe / uv_peek 读数）")

    islands = feat.get("uv_islands_welded")
    if islands is None:
        add("uv_islands", f"UV 岛 ≤ {UV_ISLAND_GATE}", None, "未测")
    elif islands <= UV_ISLAND_GATE:
        add("uv_islands", f"UV 岛 ≤ {UV_ISLAND_GATE}", True, f"焊后 {islands} 岛")
    else:
        add("uv_islands", f"UV 岛 ≤ {UV_ISLAND_GATE}", False,
            f"焊后 {islands} 岛 > {UV_ISLAND_GATE}：禁采样型取色/投影；先回 UV 卡降岛数，或走 A/E 程序化")

    overlap = feat.get("uv_overlap")
    if overlap is None:
        add("uv_overlap", "UV 重叠 ≤ 0.5", None, "未测")
    elif overlap <= UV_OVERLAP_GATE:
        add("uv_overlap", "UV 重叠 ≤ 0.5", True, f"uv_overlap={overlap}")
    else:
        add("uv_overlap", "UV 重叠 ≤ 0.5", False,
            f"uv_overlap={overlap} > {UV_OVERLAP_GATE}：图集烘焙会串色，先重排 UV")

    tp = feat.get("texture_present")
    if tp is None:
        add("texture_present", "已有贴图", None, "未测（.blend 需 texprobe / texlink）")
    elif tp:
        add("texture_present", "已有贴图", True,
            f"{feat.get('texture_images', 0)} 张图，通道齐={feat.get('texture_complete')}")
    else:
        add("texture_present", "已有贴图", False, "当前模型未读到贴图")
    return gates


def gate_map(gates: list[dict]) -> dict:
    return {g["id"]: g for g in gates}


def blocking_for(route: str, gates: list[dict]) -> list[dict]:
    """该路线必须过的门禁里不通过/未通过的项；未测(None)也算未过（要补读数）。"""
    gm = gate_map(gates)
    out = []
    for gid in ROUTE_REQUIRED_GATES.get(route, []):
        g = gm.get(gid)
        if g is not None and g["ok"] is not True:
            out.append(g)
    return out


def choose_route(feat: dict, *, route: str = "auto", deliver: str = "texture",
                 target: float = DEFAULT_TARGET) -> dict:
    """选路并给理由/门禁/备选。feat 来自 texgen_plan.inspect_model（或等价 dict）。"""
    if deliver not in ("texture", "procedural", "either"):
        raise ValueError("deliver 只能是 texture / procedural / either")
    if not (TARGET_BAND[0] <= float(target) <= TARGET_BAND[1]):
        raise ValueError(f"target 必须在 {TARGET_BAND[0]}–{TARGET_BAND[1]} 之间（默认 {DEFAULT_TARGET}）")
    # either 按贴图处理（GLB/VRM 交付默认形态）；程序化必须显式要求
    eff_deliver = "texture" if deliver == "either" else deliver
    gates = evaluate_gates(feat)
    gm = gate_map(gates)
    req = normalize_route(route, eff_deliver)
    has_ref = gm["references"]["ok"] is True
    has_uv = feat.get("has_uv")
    islands_ok = gm["uv_islands"]["ok"] is not False
    overlap_ok = gm["uv_overlap"]["ok"] is not False
    tp = feat.get("texture_present")
    complete = bool(feat.get("texture_complete"))

    why = []
    chosen = req
    if req == "auto":
        if tp is True and complete:
            chosen = "PATCH_EXISTING"
            why.append("模型已有完整贴图：先审计沿用，不整件重做")
        elif not has_ref and tp is not True:
            chosen = "NEEDS_INPUT"
            why.append("缺参考图且无既有贴图：没有颜色依据，先补输入")
        elif has_uv is False:
            chosen = "E_AI_PROCEDURAL" if eff_deliver == "procedural" else "D_ZERO_UV_BAKE"
            why.append("零 UV：不能直接投影/贴图 → " + ("程序化材质" if eff_deliver == "procedural" else "零 UV 底色烘焙"))
        elif has_uv is None:
            chosen = "E_AI_PROCEDURAL" if eff_deliver == "procedural" else "E_AI_TEXTURE"
            why.append(".blend 工程未测 UV：按 AI 上色路线，阶段 0 先让代理读材质球/UV 再确认")
        elif not islands_ok or not overlap_ok:
            chosen = "E_AI_PROCEDURAL" if eff_deliver == "procedural" else "A_TRIPO_PBR"
            why.append("UV 岛超 200 或重叠过大：投影/采样不成立 → "
                       + ("程序化材质" if eff_deliver == "procedural" else "生成端直出 PBR（或先回 UV 卡降岛数）"))
        elif eff_deliver == "procedural":
            chosen = "E_AI_PROCEDURAL"
            why.append("已指定程序化交付且 UV 可用")
        else:
            chosen = "A_TRIPO_PBR"
            why.append("有可用 UV 与参考图：首版默认生成端直出；要 AI 上色加 --route ai，要投射加 --route project")
    else:
        chosen = req
        why.append("用户显式指定路线")

    blocking = blocking_for(chosen, gates)
    if chosen == "E_AI_TEXTURE" and has_uv is False:
        why.append("AI 贴图上色需要可用 UV；当前零 UV 会阻塞")
    if chosen == "NEEDS_INPUT":
        why.append("补齐参考图/可读模型后重跑")

    alternatives = []
    for alt in ("A_TRIPO_PBR", "A_LOCAL_PAINT", "B_PROJECT_BAKE", "C_FIGURE_ALIGN", "D_ZERO_UV_BAKE",
                "E_AI_TEXTURE", "E_AI_PROCEDURAL", "PATCH_EXISTING"):
        if alt == chosen:
            continue
        ab = blocking_for(alt, gates)
        if not ab:
            alternatives.append({"route": alt, "name": ROUTES[alt]["name"],
                                 "when": "门禁已满足，可作为备选"})
        elif alt in ("B_PROJECT_BAKE", "C_FIGURE_ALIGN") and not islands_ok:
            alternatives.append({"route": alt, "name": ROUTES[alt]["name"],
                                 "when": "被 UV 岛 >200 闸门挡下，先回 UV 卡"})

    spec = ROUTES[chosen]
    plan = {
        "route": chosen,
        "name": spec["name"],
        "summary": spec["summary"],
        "why": why,
        "deliver": eff_deliver,
        "target_fidelity": float(target),
        "fidelity_band": list(TARGET_BAND),
        "gates": gates,
        "blocking": blocking,
        "alternatives": alternatives,
        "quality_rubric": QUALITY_RUBRIC,
        "view_plan": VIEW_PLAN,
        "spec": {
            "needs": spec["needs"],
            "outputs": spec["outputs"],
            "tools": spec["tools"],
            "acceptance": spec["acceptance"],
            "caveats": spec["caveats"],
            "doc": spec["doc"],
        },
    }
    return plan