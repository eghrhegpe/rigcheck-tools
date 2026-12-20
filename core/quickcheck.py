# -*- coding: utf-8 -*-
"""quickcheck.py — 单模型零配置体检（不要资产根、不要 asset.json、不要 Blender）。

    python core/quickcheck.py model.glb --target quest [--out DIR] [--json]

判什么（全部纯 Python，几秒出结果）：
  · 结构 —— 复用 `glb_gate` 的 FAIL / WARN 判据（带 skin / 权重和 / 骨索引 / 面预算…）
  · 预算 —— 复用 `rigcheck_util.face_pressure` + `BUDGET_TIERS`（单源，不在此抄第二份阈值）

不判什么（需要 Blender 5.x）：
  形变探针（单骨 ±45°）、截图/视觉回归、动作可用性 —— 输出里明示「跳过」，不静默当通过。

退出码：0 = 过；1 = 不过（结构 FAIL 或预算 BLOCKED）；2 = 没体检成（路径/格式/参数）。
这是本命令对 CI 的全部契约：「没过」与「没跑成」不许混成一个 1。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent            # _rigcheck
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
if str(TOOLS / "tools" / "glb") not in sys.path:
    sys.path.insert(0, str(TOOLS / "tools" / "glb"))
from proc_io import write_json  # noqa: E402

from rigcheck_util import (BONES_MIN, BUDGET_TIERS, ensure_utf8_stdio,  # noqa: E402
                           face_pressure)

TOOL_REV = 1
MODEL_SUFFIXES = (".glb", ".vrm")

# 跳过项：写死在这里只为一件事——用户必须看见它们没跑（草案 §3「结果降噪」的反面：
# 不许把「没测」说成「通过」）。
SKIPPED = ("形变探针（单骨 ±45°）：需 Blender",
           "截图 / 视觉回归：需 Blender",
           "动作可用性（IK_FK / 位移）：需 Blender")

# 判词 → 人话 + 下一步。只覆盖会让外部用户一头雾水的硬错误；没登记的 code 原样打印（不吞）。
FRIENDLY = {
    "PARSE": ("文件不是合法 GLB（容器/JSON 块坏了）",
              "确认导出完成、没有截断；从 .blend 重新导出一次"),
    "RIG_NO_SKIN": ("有蒙皮权重，但没有 skin 定义（引擎会当成静态模型）",
                    "回导出步骤勾上「骨架 + 蒙皮」，再重新导出"),
    "RIG_NO_JOINTS": ("有骨权重索引，但 skin 里没有骨",
                      "骨架没跟网格一起导出：重新导出并勾选 armature"),
    "RIG_NO_WEIGHTS": ("有骨架，但顶点没有权重",
                       "模型会原地不动：重新刷权重，或重跑热权重绑定"),
    "UNWEIGHTED_VERTS": ("有顶点完全没被骨骼影响",
                         "这些点会钉在原地：在 Blender 里逐个查权重"),
    "WEIGHT_SUM": ("顶点权重和不是 1",
                   "导出前归一化权重（Normalize All），否则形变会缩"),
    "MAX_INFLUENCES": ("单顶点被超过 4 根骨影响",
                       "引擎只留前 4 根，形变会悄悄变样：先把影响数限到 4"),
    "JOINT_INDEX_OOR": ("骨索引越界（指向不存在的骨）",
                        "骨架和权重不是同一套：重新绑定后再导出"),
    "JOINT_PALETTE": ("skin 的骨表本身不合法",
                      "骨架导出坏了：从 .blend 重导，别手改 GLB"),
    "TRI_BUDGET": ("三角面超出目标平台预算",
                   "降面，或把 --target 换成更高的档"),
    "VERT_BUDGET": ("顶点数超出目标平台预算",
                    "降面，或把 --target 换成更高的档"),
    "TRIANGLES": ("三角面超出目标平台预算",
                  "降面，或把 --target 换成更高的档"),
    "MULTI_SKIN_ANATOMY": ("一件模型里有多套 skin",
                           "多骨架共用一件：导出前合并成一套"),
    "STATIC_ONLY": ("整件是静态模型（没有蒙皮）",
                    "如果要它动，先绑骨再导出"),
    "SPLIT_NOT_ACCEPTED": ("拆件形态没过门禁（G1–G6）",
                           "下摆/头发这类长件先拆开，再进绑定"),
}


def _fmt(n) -> str:
    try:
        return f"{int(n):,}"
    except (TypeError, ValueError):
        return str(n)


def structure_probe(model: Path) -> dict:
    """GLB/VRM → glb_gate 的单件记录。判据不在这里，只换入口。"""
    from glb_gate import gate            # 纯 Python；延迟导入避免 import 期副作用（tools/glb 目录引导）
    return gate(str(model))


def joint_names(model: Path) -> list:
    """骨架里的骨名（只读 JSON 块，不读 bin）。拿不到就回空表，调用方降级。"""
    try:
        from core.glbchunk import parse_strict
        g, _binc, _n = parse_strict(str(model))
    except Exception:                # noqa: BLE001 - 名字读不出=解剖层不可用，不是判词
        return []
    nodes = g.get("nodes", [])
    out = []
    for sk in g.get("skins", [])[:1]:          # 与 glb_gate 一致：只认第一副 skin
        for i in sk.get("joints") or []:
            if 0 <= i < len(nodes):
                out.append(nodes[i].get("name", f"#{i}"))
    return out


def families_present(names: list) -> set:
    """骨架里**真的有骨**的族。没有骨的族不该被说成「这条链不会动」——链根本不存在。"""
    if not names:
        return set()
    try:
        from core.rig_families import classify_all
        cls = classify_all(list(names))
    except Exception:                # noqa: BLE001 - 分类器不在=不做该层降噪
        return set()
    return {fam for fam, _h in cls.values() if fam}


def prune_anatomy(findings: list, families: set) -> tuple:
    """丢掉「族里根本没有骨」的 EMPTY_CHAIN（其余原样保留，不判、不改级）。

    返回 (保留的 findings, 被丢掉的族数)。真资产（Rigify DEF 链）不受影响：
    那些族分类器都认得出来，保留原判；只有「骨架全是自造名」时才整批放掉。
    """
    keep, dropped = [], 0
    for f in findings:
        if f.get("code") == "EMPTY_CHAIN":
            fam = str(f.get("msg", "")).split(" 整族", 1)[0].strip()
            if fam and fam not in families:
                dropped += 1
                continue
        keep.append(f)
    return keep, dropped


def build_report(rec: dict, target: str, model: Path, sha: str = "",
                 families=None) -> dict:
    """记录 + 预算 → 对外报告（人话层与 JSON 层共用这一份，避免两处各算一遍）。

    `families`：骨架里真的有骨的族（None = 不做解剖层降噪，保持闸门原判）。
    降噪只动「链根本不存在」的 EMPTY_CHAIN，不改任何一条真判据的级别；
    原始判词仍在 `raw_findings` 里，专业层随时可查。
    """
    tri = int(rec.get("triangles") or 0)
    bones = int(rec.get("joints") or 0)
    tier = BUDGET_TIERS[target]
    tri_lim, bone_lim = int(tier["tri"]), int(tier["bones"])

    level, detail, action = face_pressure(tri, "bind", target)
    budget = {"tri": tri, "tri_limit": tri_lim, "verdict": level,
              "detail": detail, "action": action,
              "bones": bones, "bones_limit": bone_lim, "bones_verdict": "OK",
              "bones_detail": ""}
    if bone_lim and bones > bone_lim:
        budget["bones_verdict"] = "WARN"
        budget["bones_detail"] = f"骨 {bones} > {target} 档 {bone_lim}（引擎/性能压力）"
    elif bones and bones < BONES_MIN:
        budget["bones_verdict"] = "INFO"
        budget["bones_detail"] = f"骨 {bones} < {BONES_MIN}（合规下限；该补手指链一类的骨）"

    raw = [f for f in rec.get("findings", []) if f.get("level") in ("FAIL", "WARN")]
    findings, dropped = (raw, 0)
    anatomy_note = ""
    if families is not None:
        findings, dropped = prune_anatomy(raw, families)
        if dropped:
            anatomy_note = (f"解剖层跳过 {dropped} 条 EMPTY_CHAIN：骨架里没有这些族的骨"
                            "（自造骨名，分类器认不出）")
    levels = {f.get("level") for f in findings}
    struct_v = "FAIL" if "FAIL" in levels else ("WARN" if "WARN" in levels
                                                else ("WARN" if rec.get("verdict") in ("WARN", "FAIL")
                                                      else "PASS"))
    if struct_v == "FAIL" or budget["verdict"] == "BLOCKED":
        verdict = "FAIL"
    elif struct_v == "WARN" or budget["verdict"] == "WARN" or budget["bones_verdict"] == "WARN":
        verdict = "WARN"
    else:
        verdict = "PASS"

    actions = []
    for f in findings:
        code = f.get("code", "?")
        if code in FRIENDLY:
            actions.append(FRIENDLY[code][1])
    if action:
        actions.append(action)
    if budget["bones_verdict"] == "WARN":
        actions.append("骨数超档：考虑合并末梢骨或换档；绑定前先跑 rigfit 看面骨比")

    return {
        "tool": "quickcheck",
        "tool_rev": TOOL_REV,
        "generated": datetime.now().astimezone().isoformat(timespec="seconds"),
        "target": target,
        "model": {"name": model.name, "path": str(model.resolve()), "sha256": sha,
                  "bytes": rec.get("bytes")},
        "verdict": verdict,
        "structure": {"verdict": struct_v, "findings": findings,
                      "anatomy_note": anatomy_note,
                      "pruned_empty_chain": dropped,
                      "raw_findings": raw},
        "budget": budget,
        "facts": {k: rec.get(k) for k in
                  ("triangles", "vertices", "joints", "skins", "materials",
                   "height", "animations", "skinned") if k in rec},
        "skipped": list(SKIPPED),
        "next_actions": list(dict.fromkeys(actions)),
    }


def render_human(rec: dict, target: str, report_path: Path | None = None,
                 model: Path | None = None, sha: str = "", families=None) -> str:
    model = model or Path(rec.get("file", "model.glb"))
    rep = build_report(rec, target, model, sha, families)
    b = rep["budget"]
    lines = [f"quickcheck  {rep['model']['name']}",
             f"目标        {target}（三角 ≤{_fmt(b['tri_limit'])} / 骨 ≤{_fmt(b['bones_limit']) or '不查'}）",
             f"结论        {rep['verdict']}"]

    over = b["tri"] - b["tri_limit"]
    tri_note = b["detail"] or "OK"
    lines.append(f"面数        {_fmt(b['tri'])} / {_fmt(b['tri_limit'])}  {tri_note}")
    if over > 0 and b["verdict"] in ("WARN", "BLOCKED"):
        lines.append(f"            超 {_fmt(over)}：{b['action']}")
    lines.append(f"骨骼        {_fmt(b['bones'])} / "
                 f"{(_fmt(b['bones_limit']) if b['bones_limit'] else '不查')}  "
                 f"{b['bones_detail'] or 'OK'}")
    lines.append(f"结构        {rep['structure']['verdict']}")
    if rep["structure"]["anatomy_note"]:
        lines.append(f"解剖        {rep['structure']['anatomy_note']}")

    for f in rep["structure"]["findings"]:
        code = f.get("code", "?")
        human, act = FRIENDLY.get(code, (f.get("msg", ""), ""))
        lines.append(f"  [{f.get('level')}] {code}  {human}")
        if act:
            lines.append(f"        → {act}")
    lines.append("跳过        " + "｜".join(SKIPPED))
    if report_path:
        lines.append(f"报告        {report_path}")
    return "\n".join(lines)


def check(model_path, target: str = "pc", out=None, as_json: bool = False,
          strict: bool = False) -> int:
    """体检本体（run.py 子命令与独立 CLI 共用，只有这一份实现）。"""
    model = Path(model_path)
    if not model.is_file():
        print(f"× 找不到模型：{model}", file=sys.stderr)
        return 2
    if model.suffix.lower() not in MODEL_SUFFIXES:
        print(f"× v1 只支持 {'/'.join(MODEL_SUFFIXES)}；OBJ 请走 run.py rigfit", file=sys.stderr)
        return 2

    try:
        rec = structure_probe(model)
    except Exception as e:                       # noqa: BLE001 - 探针崩了=没体检成，不是「没过」
        print(f"× 结构探针崩溃：{type(e).__name__}: {e}", file=sys.stderr)
        return 2

    sha = rec.get("src_sha256", "")
    fams = families_present(joint_names(model)) if rec.get("skins") else set()
    rep = build_report(rec, target, model, sha, fams)

    out_dir = Path(out) if out else (Path.cwd() / ".quickcheck")
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        report_path = out_dir / "quickcheck.json"
        payload = dict(rep, source_record=rec)
        write_json(report_path, payload, indent=1)
    except OSError as e:
        print(f"× 报告写不出：{e}", file=sys.stderr)
        return 2

    if as_json:
        print(json.dumps(rep, ensure_ascii=False, indent=1))
    else:
        print(render_human(rec, target, report_path=report_path, model=model, sha=sha,
                           families=fams))
        if rep["next_actions"]:
            print("下一步")
            for act in rep["next_actions"]:
                print(f"  · {act}")

    bad = rep["verdict"] == "FAIL" or (strict and rep["verdict"] == "WARN")
    return 1 if bad else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="quickcheck",
        description="单模型零配置体检：结构 + 面/骨预算（不需要资产根，不需要 Blender）")
    ap.add_argument("model", help="模型文件（.glb / .vrm）")
    ap.add_argument("--target", default="pc", choices=sorted(BUDGET_TIERS),
                    help="目标平台预算档（默认 pc）")
    ap.add_argument("--out", help="报告目录（默认当前目录/.quickcheck）")
    ap.add_argument("--json", action="store_true", help="把机器可读报告打到 stdout")
    ap.add_argument("--strict", action="store_true", help="WARN 也算失败（退出码 1）")
    a = ap.parse_args(argv)
    return check(a.model, a.target, a.out, a.json, a.strict)


if __name__ == "__main__":
    ensure_utf8_stdio()
    sys.exit(main())
