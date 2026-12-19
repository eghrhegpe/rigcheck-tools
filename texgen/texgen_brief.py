# -*- coding: utf-8 -*-
"""texgen_brief.py — 生成《贴图生成任务书》：给外部 AI 桌面代理的上色交接提示词。

用法:
    python _rigcheck/texgen/texgen_brief.py <模型.obj|.glb|.blend> --ref <参考图或目录> [--ref ...]
        [--route auto|tripo|project|figure|zero-uv|ai|patch] [--deliver texture|procedural|either]
        [--res 2048] [--pbr basecolor|pbr] [--target 0.75] [--plan 已有计划.json] [--out 任务书.md]

为什么单独一份任务书（对应 2026-12-19 的「AI 上色」工作流）:
- 把工程文件和参考图扔给外部 AI（Codex / ChatGPT / Claude / DeepSeek 桌面）时，
  最常见翻车是「一上来就改色」：没读清网格/UV/材质球，改坏 UV 或交付程序化节点进 GLB。
- 本任务书强制分四阶段：阶段 0 只分析并回复确认（结构/UV/材质球/参考图/计划），
  用户确认后才进阶段 1 方案、阶段 2 上色、阶段 3 交付自检。
- 明确 2K 默认、只改颜色不改拓扑/UV/权重/骨架、程序化节点必须烘贴图才能进 GLB/VRM、
  还原度目标 6–9 成（默认 7.5 成）且观感由用户目检。
"""
from __future__ import annotations

import argparse
import json
import os as _os
import sys
from pathlib import Path

_R = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
sys.path.insert(0, _R)
sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

import texgen_routes as routes  # noqa: E402
import texgen_plan as planner  # noqa: E402

REV = "texgen_brief=1"
DIGEST = "贴图生成任务书"


def _fmt_facts(ins: dict, refs: list[str]) -> list[str]:
    def yn(v):
        return "未测（阶段 0 让代理读）" if v is None else ("是" if v else "否")
    lines = [
        "| 项 | 读数 |",
        "|---|---|",
        f"| 工程/模型 | `{ins['path']}` |",
        f"| 格式 | {ins['format']} |",
        f"| 面/uv_tri | {ins.get('faces')} |",
        f"| 有 UV | {yn(ins.get('has_uv'))}（vt={ins.get('vt')}） |",
        f"| 焊后 UV 岛 | {ins.get('uv_islands_welded')}（闸门 ≤ {routes.UV_ISLAND_GATE}） |",
        f"| UV 重叠 | {ins.get('uv_overlap')}（闸门 ≤ {routes.UV_OVERLAP_GATE}） |",
        f"| 材质槽数 | {ins.get('materials')} |",
        f"| 已有贴图 | {yn(ins.get('texture_present'))}（{ins.get('texture_images')} 张） |",
        f"| 参考图 | {len(refs)} 个输入 |",
    ]
    return lines


def render_brief(plan: dict) -> str:
    ins = plan["inspect"]
    refs = plan["refs"]
    res = plan.get("res", routes.DEFAULT_RES)
    pbr = plan.get("pbr", "basecolor")
    procedural = plan["deliver"] == "procedural"
    target_cheng = float(plan.get("target_fidelity", routes.DEFAULT_TARGET)) * 10
    route_id = plan["route"]
    out = []
    out.append(f"# {DIGEST} · {ins['file']}")
    out.append("")
    out.append("> 这份任务书交给外部 AI 桌面代理（Codex / ChatGPT / Claude / DeepSeek 等）。")
    out.append("> **硬规则：阶段 0 未收到用户明确确认前，不得修改任何颜色、材质、节点或贴图。**")
    out.append("")
    out.append("## 0. 当前读数与目标（本仓规划器给出，阶段 0 仍需你在工程里复核）")
    out.extend(_fmt_facts(ins, refs))
    out.append("")
    out.append(f"- 统筹路线：**{route_id} · {plan['name']}**")
    out.append(f"- 交付形态：**{'程序化材质节点（仅 .blend 生效）' if procedural else '烘成贴图（GLB/VRM 必须）'}**")
    out.append(f"- 贴图规格：**{res // 1024}K（{res}px，2 的幂）**；PBR 档：**{pbr}**")
    out.append(f"- 目标还原度：**6–9 成，计划按 {target_cheng:g} 成验收**（最终由用户四视图目检判定）")
    out.append("- 参考图清单：")
    for i, r in enumerate(refs, 1):
        out.append(f"  {i}. `{r}`")
    if not refs:
        out.append("  （缺参考图！先向用户要参考图，不得凭空猜配色）")
    for w in plan.get("why") or []:
        out.append(f"- 选路理由：{w}")
    if plan.get("blocking"):
        out.append("- ⚠ 规划器提示未过门禁：")
        for g in plan["blocking"]:
            out.append(f"  - {g['label']}：{g['detail']}")
    out.append("")
    out.append("## 1. 阶段 0 · 只分析，不动手（必须先回复用户并等确认）")
    out.append("请打开工程文件后逐项回答，**不要先改色**：")
    out.append("")
    out.append("1. **模型结构**：对象/网格数、面数与顶点数、单位与朝向；是否已绑骨架/蒙皮权重；有哪些独立部件。")
    out.append("2. **UV**：有没有 UV 层、UV 层名；UV 岛数量级、是否重叠/碎片化；现有 UV 能否直接承载贴图。")
    out.append("3. **材质球**：材质槽名称与数量；现有着色器节点结构；已有哪些贴图通道"
               "（BaseColor / Normal / Roughness / Metallic / Emissive / AO）；缺哪些。")
    out.append("4. **参考图**：每张参考图对应哪个视角/服装/细节；哪些颜色和花纹必须还原。")
    out.append("5. **上色方案**：走程序化节点还是烘成贴图？为什么要这样选？准备改哪些材质/节点/文件？"
               "输出文件叫什么？预计几步完成？")
    out.append("")
    out.append("**输出格式**：用简短清单回复以上 5 点，末尾写一句「请确认是否按此方案开始上色」。")
    out.append("")
    out.append("## 2. 阶段 1 · 方案确认后（用户点头才进入）")
    out.append("- 颜色依据必须来自参考图；参考图没给到的部位说明「按现有配色推断」，不要悄悄编。")
    out.append("- 输出另存新文件（如 `<原名>_ai上色.blend` / `<原名>_ai上色.glb`），**不覆盖原件**。")
    out.append("- 列出每个部件的基准色（HEX/RGB）与分区方式；有花纹/渐变/高光时说明用遮罩、UV 分区还是手绘位图。")
    out.append("")
    out.append("## 3. 阶段 2 · 上色实现")
    if procedural:
        out.append("- 在 `.blend` 里为各部件建立/整理材质节点（可用色阶、渐变、噪波、遮罩区分区域），"
                   "节点与材质命名清晰，便于复查。")
        out.append("- **GLB/VRM 导出不支持程序化节点**：若最终要 GLB/VRM，必须把程序化材质烘成 UV 贴图"
                   f"（{res // 1024}K BaseColor，必要时 PBR 四通道），烘焙后 UV/面数保持不变。")
    else:
        out.append("- 输出 UV 贴图（默认 BaseColor；若指定 PBR 则补 Normal/Roughness/Metallic），"
                   f"边长 {res}px、2 的幂、留 ≥16px bleed，贴图打包进工程（禁止外链）。")
        out.append("- 不要改 UV 布局、拓扑、顶点位置、权重、骨架；只在上色相关文件上工作。")
    out.append("- 每轮改完保存并告知改了哪些文件；不要删除面或合并/拆分部件。")
    out.append("")
    out.append("## 4. 阶段 3 · 交付与自检（必须附读数）")
    out.append("- 交付：上色后的 `.blend` / `.glb`（或贴图文件）＋ 改动清单（文件、材质名、贴图尺寸）。")
    out.append("- 机器自检（在仓库根跑）：")
    out.append("```")
    out.append(f"python _rigcheck/texgen/texgen_check.py <上色后.glb> --expect {pbr} --res {res} --json <读数.json>")
    out.append("python _rigcheck/glb/glb_uv_peek.py <上色后.glb> --json <uv读数.json>")
    out.append("python _rigcheck/run.py shots --glb <上色后.glb> --outdir <资产>/.work/shots")
    out.append("```")
    out.append("- 机器判词要满足：`texgen_check` 为 pass / conditional pass；"
               "无 NO_IMAGE / EXTERNAL_IMG / NON_POT / BROKEN_TEXTURE_REF / NO_BASECOLOR；"
               f"若 PBR 档为 pbr，则 PBR 槽位不得缺；UV 岛数/材质数/面数与上色前一致。")
    out.append("- 观感：给用户「参考图 vs 上色后四视图」并排对比，逐项请用户勾选"
               "（接缝错位 / 颜色跑位 / 串色 / 糊 / 四视图一致性）。")
    out.append(f"- 目标还原度 6–9 成（计划 {target_cheng:g} 成）：够不够由用户看四视图判定，不要自行宣布通过。")
    out.append("")
    out.append("## 5. 项目红线（违反即回退）")
    out.append("- **只改颜色/材质/贴图**：不改网格拓扑、顶点位置、UV、权重、骨架；不删面、不合并/拆件。")
    out.append("- 已绑权重的资产 **UV 冻结**；换 UV 会丢弃贴图。")
    out.append(f"- 贴图默认 **2K（{res}px）**；4K/8K 只用于特写或贴图迁移，不默认烧额度。")
    out.append("- 贴图必须 2 的幂、打包进工程（EXTERNAL_IMG=0）；不引用工程外部绝对路径。")
    out.append("- 改 `.blend` 不改 `.glb`；`.glb` 由 Blender 重新导出。")
    out.append("- 没有参考图不猜颜色；观感问题按 [g2-texture-first] 的四视图清单交用户勾选。")
    out.append("")
    out.append("## 6. 参考文档（本仓口径）")
    out.append("- 路线与工具：`_rigcheck/texgen/`（texgen_plan / texgen_brief / texgen_check）")
    out.append("- G2 贴图卡：`.agents/skills/3d-asset-pipeline/references/g2-texture-first.md`")
    out.append("- 贴图路线教程：`.agents/skills/3d-asset-pipeline/references/tutorial-texture-routes.md`")
    out.append("")
    return "\n".join(out)


def build_brief(model=None, refs=(), *, plan_path=None, route="auto", deliver="texture",
                res=routes.DEFAULT_RES, pbr="basecolor", target=routes.DEFAULT_TARGET) -> dict:
    if plan_path:
        p = Path(plan_path).expanduser().resolve()
        if not p.is_file():
            raise FileNotFoundError(f"计划文件不存在: {plan_path}")
        plan = json.loads(p.read_text(encoding="utf-8"))
        # 显式改交付/分辨率时允许覆盖
        if deliver != "texture":
            plan["deliver"] = "procedural" if deliver == "procedural" else "texture"
        return plan
    if not model:
        raise ValueError("需要模型路径，或提供 --plan <计划.json>")
    return planner.build_plan(model, refs, route=route, deliver=deliver, target=target, res=res, pbr=pbr)


def main(argv=None) -> int:
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="生成给外部 AI 桌面代理的《贴图生成任务书》（四阶段，先确认后上色）")
    ap.add_argument("model", nargs="?", help="模型文件：.obj / .glb / .blend（有 --plan 时可省）")
    ap.add_argument("--ref", action="append", default=[], help="参考图文件或目录（可多次）")
    ap.add_argument("--plan", default="", help="读取 texgen_plan.py --json 生成的计划")
    ap.add_argument("--route", default="auto",
                    choices=["auto", "tripo", "project", "figure", "zero-uv", "ai", "patch",
                             *[k for k in routes.ROUTES if k != "NEEDS_INPUT"]])
    ap.add_argument("--deliver", default="texture", choices=["texture", "procedural", "either"])
    ap.add_argument("--res", type=int, default=routes.DEFAULT_RES)
    ap.add_argument("--pbr", default="basecolor", choices=["basecolor", "pbr"])
    ap.add_argument("--target", type=float, default=routes.DEFAULT_TARGET)
    ap.add_argument("--out", default="", help="任务书 Markdown 落盘路径")
    a = ap.parse_args(argv)
    try:
        plan = build_brief(a.model, a.ref, plan_path=a.plan or None, route=a.route,
                           deliver=a.deliver, res=a.res, pbr=a.pbr, target=a.target)
    except (FileNotFoundError, ValueError) as exc:
        print(f"用法/输入错误：{exc}", file=sys.stderr)
        return 2
    text = render_brief(plan)
    print(text)
    if a.out:
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
        print(f"  → {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())