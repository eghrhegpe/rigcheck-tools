"""layout_audit.py — 资产区结构摸底（只读，纯 stdlib，不依赖 Blender）。

存在理由：`status` 判的是「这个资产做到哪一步」，此件判的是「这棵树长得对不对」。
两者的失败方式不同——结构歪了 status 往往还是绿的（指针能解析、文件都在），
但人 / 脚本 / 未来的 AI 都找不到该放哪。所以结构问题单独出一张清单，
code 稳定、可 `--json` 落地，供 skill 或脚本推导改名 / 搬迁计划。

  A1 NO_ASSET_JSON          资产根没有 asset.json（=未入库，status 停在 S1）
  A2 GEN_SRC_AT_ASSET       生成源 在资产级；已有服装层时应在 服装/生成源（…）/
  A3 NO_OUTFIT_LAYER        没有任何服装层目录（扁平资产）
  B1 BIND_FLAT              绑定件平铺在 资产/绑定成品/（混服装、混生成源线）
  B2 BIND_NO_OUTFIT_TOKEN   绑定件名对不上任何服装名（缺 outfits_alias 映射）
  B3 BIND_NO_LINE           绑定目录名没有线名括号（分不清 tripo / 混元 哪条线产的）
  B4 BIND_DUP_BASENAME      同一 stem 落在多个绑定目录（谁是准的说不清）
  C1 GEN_SRC_NO_LAYER       生成源 不在任何服装层下
  C2 OUTFIT_NO_GEN          服装层里有绑定件却没有 生成源（不可复现）
  D1 REF_AT_ASSET           参考图 在资产级，而资产已有服装层
  D2 MESH_NAME_CROSS        同一文件名同时出现在 生成源 与 绑定区（易混读）
  E1 STRAY_MESH_AT_ROOT     资产根散落 .obj/.glb/.blend
  E2 WORK_NOT_UNDER_OUTFIT  .work 在资产级（多服装会互相踩）
  E3 NON_ASSET_DIR          资产根下混着非资产目录（认不出的=硬；docs/_rigcheck 等已知元目录=软）

用法：
    python layout_audit.py D:\\GameDev\\assets-3d-model
    python layout_audit.py <根> --json out.json
退出码：0 无硬问题（可能有提醒）；1 有 A/B/C/E 级结构硬问题。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

MESH_EXT = (".obj", ".glb", ".blend", ".fbx")
# 与 slots.py 同一口径（此件要能单独拷走跑，故不 import，避免路径耦合）
DELIVER = ("绑定成品", "绑定工作区")
GEN_PREFIX = "生成源"
REF = "参考图"
WORK = ".work"
HARD = {"A1", "A2", "B1", "C1", "E1"}
# 资产根里允许存在的元目录（工具副本、动画库、阶段性产物、文档、报告、上游参考）
META_DIRS = {"_rigcheck", "_animlib", "_stage", "docs", "reports", "upstream"}


def is_deliver(name: str) -> bool:
    return any(name == d or name.startswith(d) for d in DELIVER)


def is_gen(name: str) -> bool:
    return name == GEN_PREFIX or name.startswith(GEN_PREFIX)


def line_of(name: str) -> str:
    if "（" in name and name.endswith("）"):
        return name[name.index("（") + 1:-1]
    return ""


def _listing(p: Path):
    out = []
    try:
        for e in os.scandir(p):
            out.append((e.name, e.is_dir(follow_symlinks=False)))
    except OSError:
        pass
    return out


def _load_alias(d: Path) -> dict:
    """asset.json 里可选的 outfits_alias：{服装中文名: 文件名里的罗马字 token}。

    服装叫「校服」，文件叫 congyu_school_v4 —— 没有映射就只能人肉对，
    脚本与未来的 AI 都推不出来，所以这条映射本身就是资产区必须补的元数据。
    """
    aj = d / "asset.json"
    if not aj.is_file():
        return {}
    try:
        data = json.loads(aj.read_text(encoding="utf-8"))
    except Exception:
        return {}
    m = data.get("outfits_alias")
    return {k: v for k, v in m.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(m, dict) else {}


def audit_asset(d: Path) -> dict:
    rec = {"asset": d.name, "issues": [], "outfits": [], "bind_files": 0,
           "gen_dirs": 0, "gen_in_outfit": 0}

    def add(code, msg, level="soft"):
        rec["issues"].append({"code": code,
                              "level": "hard" if code in HARD else level,
                              "msg": msg})

    entries = _listing(d)
    dirs = [n for n, isd in entries if isd and not n.startswith((".", "_"))]
    files = [n for n, isd in entries if not isd]

    if not (d / "asset.json").is_file():
        add("A1", "资产根没有 asset.json（未入库，status 只能停 S1）", "hard")

    # 服装层：含 参考图 / 生成源 / 绑定 子项的一级目录
    outfits = []
    for n in dirs:
        if n in (REF, WORK) or is_gen(n) or is_deliver(n):
            continue
        sub = _listing(d / n)
        if any(isd and (x == REF or is_gen(x) or is_deliver(x) or x.endswith("三视图"))
               for x, isd in sub):
            outfits.append(n)
    rec["outfits"] = outfits

    if dirs and not outfits:
        add("A3", "没有任何服装层目录（扁平资产）")

    # 生成源位置
    gen_at_asset = [n for n in dirs if is_gen(n)]
    rec["gen_dirs"] = len(gen_at_asset)
    rec["gen_in_outfit"] = sum(1 for o in outfits
                               for x, isd in _listing(d / o) if isd and is_gen(x))
    if gen_at_asset:
        where = "、".join(gen_at_asset)
        if outfits:
            add("A2", f"生成源在资产级（{where}），而资产已有服装层 {outfits}："
                      f"应落到 服装/生成源（…）/", "hard")
        else:
            add("C1", f"生成源不在任何服装层下（{where}），无服装归属", "hard")

    if REF in dirs and outfits:
        add("D1", f"参考图在资产级，而资产已有服装层 {outfits}：参考图应跟随服装", "hard")

    if WORK in dirs and outfits:
        add("E2", ".work 在资产级：多服装共用一份工作区会互相踩")

    stray = [f for f in files if f.lower().endswith(MESH_EXT)]
    if stray:
        add("E1", f"资产根散落 {len(stray)} 个模型件：{', '.join(stray[:4])}", "hard")

    # 绑定件：资产级平铺 + 服装级
    bind_dirs = [(None, d / n, n) for n in dirs if is_deliver(n)]
    for o in outfits:
        for x, isd in _listing(d / o):
            if isd and is_deliver(x):
                bind_dirs.append((o, d / o / x, x))

    stems = {}
    for outfit, p, name in bind_dirs:
        if outfit is None:
            n_files = len([1 for f, i in _listing(p) if not i])
            add("B1", f"{name}/ 在资产级：{n_files} 个文件混服装、混生成源线", "hard")
        if not line_of(name):
            add("B3", f"{name}/ 目录名没有线名（应为 绑定工作区（tripo-p2.0）这类）")
        for f, isd in _listing(p):
            if isd or f.lower().endswith((".blend1", ".log")):
                continue
            rec["bind_files"] += 1
            stems.setdefault(Path(f).stem, set()).add(str(p))

    if stems:
        rec["alias_map"] = _load_alias(d)
        toks = set(outfits) | set(rec["alias_map"].values())
        unmapped = [s for s in sorted(stems) if not any(t and t in s for t in toks)]
        if unmapped:
            hint = ("已声明 outfits_alias，仍有件对不上" if rec["alias_map"]
                    else "服装名中文、文件名罗马字，asset.json 无 outfits_alias 映射")
            add("B2", f"{len(unmapped)} 个绑定件名对不上任何服装名 {outfits}——{hint}："
                      f"{', '.join(unmapped[:5])}", "hard")
        # 同一目录里 x.blend + x.glb 同 stem 是正常成对件，只有跨目录才算歧义
        dups = {s: v for s, v in stems.items() if len(v) > 1}
        if dups:
            add("B4", f"{len(dups)} 个 stem 重复出现在多个绑定目录："
                      f"{', '.join(sorted(dups)[:3])}", "hard")

    for o in outfits:
        has_gen = any(isd and is_gen(x) for x, isd in _listing(d / o))
        has_bind = any(isd and is_deliver(x) for x, isd in _listing(d / o))
        if has_bind and not has_gen:
            add("C2", f"服装 {o} 有绑定件但没有生成源（不可复现）", "hard")

    gen_names = set()
    for base in [d] + [d / o for o in outfits]:
        for x, isd in _listing(base):
            if isd and is_gen(x):
                for _dp, _dn, fns in os.walk(base / x):
                    gen_names.update(Path(fn).stem for fn in fns)   # 与 stems 同口径（去扩展名）
    both = sorted(gen_names & set(stems))   # 同名同 stem 才是「易混读」
    if both:
        add("D2", f"{len(both)} 个同名件同时在生成源与绑定区：{', '.join(both[:3])}")

    rec["issues"].sort(key=lambda x: x["code"])
    return rec


def _is_asset_dir(d: Path) -> bool:
    """判「这是不是一个资产目录」。

    三类都算：① 有 asset.json / 说明.md；② 顶层就有 参考图 / 生成源 / 绑定 槽位；
    ③ 顶层是服装层（子项里有 参考图 / 生成源 / 绑定 / 三视图）——③ 不能漏：
    未入库的资产（无 asset.json）本来就只剩服装层可认，漏了 A1 就永远报不出来。
    """
    if any((d / m).exists() for m in ("asset.json", "说明.md")):
        return True
    if any(isd and (is_gen(n) or n == REF or is_deliver(n)) for n, isd in _listing(d)):
        return True
    return any(isd and not n.startswith((".", "_"))
               for n, isd in _listing(d)
               for x, xd in _listing(d / n)
               if xd and (x == REF or is_gen(x) or is_deliver(x) or x.endswith("三视图")))


def main(argv=None) -> int:
    try:  # 工具仓内跑时用统一 UTF-8 stdio（docs/143 修复 #6）；单独拷走跑则跳过
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from rigcheck_util import ensure_utf8_stdio
        ensure_utf8_stdio()
    except Exception:
        pass

    argv = list(sys.argv[1:] if argv is None else argv)
    root = Path(argv[0]) if argv and not argv[0].startswith("--") else Path(".")
    out = Path(argv[argv.index("--json") + 1]) if "--json" in argv else None

    recs = [audit_asset(d) for d in sorted(root.iterdir())
            if d.is_dir() and not d.name.startswith((".", "_")) and _is_asset_dir(d)]

    scanned = {r["asset"] for r in recs}
    stray = [p.name for p in sorted(root.iterdir())
             if p.is_dir() and not p.name.startswith(".") and p.name not in scanned]
    stray_meta = [n for n in stray if n in META_DIRS]     # 已知元目录：容忍但要点出来
    stray_unknown = [n for n in stray if n not in META_DIRS]   # 认不出的目录：真混放

    tally = {}
    for r in recs:
        for i in r["issues"]:
            tally.setdefault(i["code"], [0, i["level"]])[0] += 1

    print(f"结构摸底 layout_audit（root={root}）｜资产 {len(recs)}")
    print(f"{'资产':28}{'服装':6}{'绑定':6}{'源@服装':9}{'源@资产':9}问题")
    for r in recs:
        codes = " ".join(i["code"] for i in r["issues"]) or "—"
        print(f"{r['asset']:28}{len(r['outfits']):<6}{r['bind_files']:<6}"
              f"{r['gen_in_outfit']:<9}{r['gen_dirs']:<9}{codes}")

    print("\n== 问题分布（code | 级 | 命中资产数 | 说明示例）")
    for code, (n, lvl) in sorted(tally.items(), key=lambda kv: (-kv[1][0], kv[0])):
        sample = next(i["msg"] for r in recs for i in r["issues"] if i["code"] == code)
        print(f"  {code}  [{lvl}]  {n:>2}  {sample[:78]}")

    hard = sum(n for _c, (n, l) in tally.items() if l == "hard")
    if stray_meta:
        print(f"\nE3  [soft] 资产根有 {len(stray_meta)} 个已知元目录：{'、'.join(stray_meta)}"
              f"（工具副本 / 动画库 / 文档可以放，但别和资产目录混在一层）")
    if stray_unknown:
        print(f"\nE3  [hard] 资产根有 {len(stray_unknown)} 个认不出的目录：{'、'.join(stray_unknown)}"
              f"（既非资产也非已知元目录）")
        hard += 1

    if out:
        out.write_text(json.dumps({"root": str(root), "assets": recs, "tally": tally,
                                   "stray_dirs": stray_meta + stray_unknown},
                                  ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\njson → {out}")

    soft = sum(n for _c, (n, l) in tally.items() if l != "hard")
    print(f"\n硬问题 {hard} 条（A/B/C/E 结构性）；软提醒 {soft} 条")
    return 1 if hard else 0


if __name__ == "__main__":
    raise SystemExit(main())
