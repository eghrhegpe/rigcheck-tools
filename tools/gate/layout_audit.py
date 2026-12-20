"""tools/gate/layout_audit.py — 资产区结构摸底（只读，纯 stdlib，不依赖 Blender）。

存在理由：`status` 判的是「这个资产做到哪一步」，此件判的是「这棵树长得对不对」。
两者的失败方式不同——结构歪了 status 往往还是绿的（指针能解析、文件都在），
但人 / 脚本 / 未来的 AI 都找不到该放哪。所以结构问题单独出一张清单，
code 稳定、可 `--json` 落地，供 skill 或脚本推导改名 / 搬迁计划。

  A1 NO_ASSET_JSON          资产根没有 asset.json（=未入库，status 只能停 S1）
  A2 GEN_SRC_AT_ASSET       生成源 在资产级；已有服装层时应在 服装/生成源（…）/
  A3 NO_OUTFIT_LAYER        没有任何服装层目录（扁平资产）
  B1 BIND_FLAT              绑定件平铺在 资产/绑定成品/（混服装、混生成源线）
  B2 NO_OUTFIT_HINT         多服装资产里既无服装 token 线索、也无 outfits_alias
  B3 BIND_NO_LINE           绑定目录名没有线名括号（分不清 tripo / 混元 哪条线产的）
  B4 BIND_DUP_BASENAME      同一 stem 落在多个绑定目录（谁是准的说不清）
  B5 NO_OUTFIT_TOKEN        多服装资产里有件归属不到任何服装（应进 `_待分线` 或改名）
  B6 OUTFIT_AMBIGUOUS       一个件同时命中两个服装 token（归属歧义，不许猜）
  C1 GEN_SRC_NO_LAYER       生成源 不在任何服装层下
  C2 OUTFIT_NO_GEN          服装层里有绑定件却没有 生成源（不可复现）
  D1 REF_AT_ASSET           参考图 在资产级，而资产已有服装层
  D2 MESH_NAME_CROSS        同一文件名同时出现在 生成源 与 绑定区（易混读）
  E1 STRAY_MESH_AT_ROOT     资产根散落 .obj/.glb/.blend
  E2 WORK_NOT_UNDER_OUTFIT  .work 在资产级（多服装会互相踩）
  E3 NON_ASSET_DIR          资产根下混着非资产目录（认不出的=硬；docs/_rigcheck 等已知元目录=软）

**服装 token 的唯一事实源不是文件名，是 `asset.json` 自己的指针。**
`files.outfits.<服装>.glb` 指向 `congyu_school_v4.glb` —— 这条指针本身就是
「校服 ↔ school」的映射证据。所以本件不要求先手写 `outfits_alias`：
先从指针里抽 token，抽不出才回落到显式 `outfits_alias`，两者都没有才报 B2。
只有**单服装资产**允许「不写 token 也算可归属」—— 一套衣服不存在歧义，
这是推断而非掩盖，落在 json 的 `inferred_outfit` 里可核。

用法（**在工具仓内跑**，槽位名来自 slots.py 单一事实源，不自己写字面量）：
    python _rigcheck\\tools/gate/layout_audit.py D:\\GameDev\\assets-3d-model
    python _rigcheck\\tools/gate/layout_audit.py <根> --json out.json
退出码：0 无硬问题（可能有提醒）；1 有 A/B/C/E 级结构硬问题。
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/gate)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from proc_io import write_json  # noqa: E402

import riglib

import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from infrastructure.registry.slots import DELIVER, GEN_SRC, REF, WORKDIR, deliver_line  # noqa: E402  槽位名单一事实源
from rigcheck_util import LOGICAL_TOOL_PREFIX, ledger_path, auto_bind_root  # noqa: E402  账本权威在 dist（2026-12-03）


def _aj(d: Path) -> Path:
    """本资产的账本落点：资产根优先，读不到跨根认 dist（A1 判据/服装 token 共用）。"""
    return ledger_path(d, auto_bind_root(d.parent))

MESH_EXT = (".obj", ".glb", ".blend", ".fbx")
GEN_PREFIX = GEN_SRC
WORK = WORKDIR
HARD = {"A1", "A2", "B1", "B2", "B5", "B6", "C1", "E1"}
# 资产根里允许存在的元目录（工具副本、动画库、阶段性产物、文档、报告、上游参考）
META_DIRS = {LOGICAL_TOOL_PREFIX, "_animlib", "_stage", "docs", "reports", "upstream"}
# 文件名里的非服装词：生成端 / 阶段词 / 版本号 / 件类词。抽 token 时先剔掉，
# 否则 `congyu_tripo_animated` 会把 tripo、animated 当成「服装 token」认下来。
STOP_TOKENS = {
    "tripo", "tripo3d", "hy3d", "hunyuan", "sym", "arp", "pbr", "tex", "textured",
    "rigged", "rig", "animated", "anim", "atlas", "vrm", "qc", "base", "color",
    "normal", "diffuse", "bake", "walk", "cycle", "overview", "prev", "front",
    "back", "side", "grid", "girl", "boy", "obj", "glb", "blend", "fbx",
}
_RE_TOKEN = re.compile(r"[A-Za-z]{3,}")


def is_deliver(name: str) -> bool:
    """目录名是否交付槽位。带线名的 `绑定工作区（tripo-p2.0）` 也认（前缀命中）。"""
    return any(name == d or name.startswith(d) for d in DELIVER)


def is_gen(name: str) -> bool:
    return name == GEN_PREFIX or name.startswith(GEN_PREFIX)


def line_of(name: str) -> str:
    return deliver_line(name)


def _listing(p: Path):
    out = []
    try:
        for e in os.scandir(p):
            out.append((e.name, e.is_dir(follow_symlinks=False)))
    except OSError:
        pass
    return out


def _ascii_tokens(stem: str) -> set:
    return {t.lower() for t in _RE_TOKEN.findall(stem)}


def _read_json(p):
    return riglib.read_json_or(p, {})


def outfit_tokens(d: Path, outfits) -> dict:
    """{服装: set(token)} —— 先取 asset.json 指针里的文件名，再并显式 outfits_alias。

    指针里同一服装常有两份（.glb/.blend），词面一致，取并集无害。
    多服装时先把**所有服装共有的段**减掉（角色前缀 `congyu`、版本 `v4`），
    剩下的才是区分服装的那一段（`school` / `jindoufu`）。
    """
    data = _read_json(_aj(d))
    files = data.get("files") if isinstance(data.get("files"), dict) else {}
    ptr = files.get("outfits") if isinstance(files.get("outfits"), dict) else {}
    raw = {}
    for name, entry in ptr.items():
        if not isinstance(entry, dict):
            continue
        toks = set()
        for key in ("glb", "blend", "obj", "fbx"):
            v = entry.get(key)
            if isinstance(v, str) and v:
                toks |= _ascii_tokens(Path(v).stem)
        if toks:
            raw[name] = toks
    if len(raw) > 1:
        common = set.intersection(*raw.values())
        raw = {k: v - common for k, v in raw.items()}

    alias = data.get("outfits_alias")
    alias = alias if isinstance(alias, dict) else {}

    out = {}
    for name in outfits:
        toks = {name}                                  # 中文名可直接子串命中
        toks |= {t for t in raw.get(name, set()) if t not in STOP_TOKENS}
        a = alias.get(name)
        if isinstance(a, str) and a:
            toks.add(a.lower())
        out[name] = toks
    return out


def audit_asset(d: Path) -> dict:
    rec = {"asset": d.name, "issues": [], "outfits": [], "bind_files": 0,
           "gen_dirs": 0, "gen_in_outfit": 0, "bind_by_outfit": {},
           "unmatched": [], "inferred_outfit": "", "outfit_tokens": {},
           "default_stems": []}

    def add(code, msg, level="soft"):
        rec["issues"].append({"code": code,
                              "level": "hard" if code in HARD else level,
                              "msg": msg})

    entries = _listing(d)
    dirs = [n for n, isd in entries if isd and not n.startswith((".", "_"))]
    files = [n for n, isd in entries if not isd]

    aj = _aj(d)
    if not aj.is_file():
        add("A1", "资产根与成品区都没有 asset.json（未入库，status 只能停 S1）", "hard")

    # 默认件：files.blend/glb/vrm 指到的就是这套资产对外唯一的交付件。
    # 它天生不挂服装 token（多服装时它代表主服装），搬走会让全部指针失效，
    # 所以不能按 B5 要求它改名/进 _待分线——这一条是判据自身的边界，不是资产的问题。
    ajdoc = _read_json(aj)
    _af = ajdoc.get("files") if isinstance(ajdoc.get("files"), dict) else {}
    _def = {Path(str(v).replace("\\", "/")).stem for v in
            (_af.get("blend"), _af.get("glb"), _af.get("vrm")) if v}
    rec["default_stems"] = sorted(_def)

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

    # 服装归属：token 从 asset.json 指针来，抽不出才回落到 outfits_alias
    if stems:
        toks = outfit_tokens(d, outfits)
        rec["outfit_tokens"] = {k: sorted(v) for k, v in toks.items()}
        hintless = all(v <= {k} for k, v in toks.items())    # 只有中文名，无 ascii 线索
        for stem in sorted(stems):
            hits = [o for o, ts in toks.items() if any(t and t in stem for t in ts)]
            if len(hits) == 1:
                rec["bind_by_outfit"].setdefault(hits[0], []).append(stem)
            elif stem in _def:
                rec.setdefault("default_owned", []).append(stem)   # 默认交付件，不算悬空
            elif len(hits) > 1:
                add("B6", f"{stem} 同时命中 {hits}（归属歧义，须人判，不许脚本猜）", "hard")
            else:
                rec["unmatched"].append(stem)

        if rec["unmatched"] and len(outfits) == 1:
            # 单服装：一套衣服不存在歧义，记为推断而非问题
            rec["inferred_outfit"] = outfits[0]
            rec["bind_by_outfit"][outfits[0]] = sorted(
                rec["bind_by_outfit"].get(outfits[0], []) + rec["unmatched"])
            rec["unmatched"] = []
        elif rec["unmatched"] and len(outfits) > 1:
            if hintless and not rec["bind_by_outfit"]:
                add("B2", f"多服装 {outfits} 但没有任何服装 token 线索"
                          f"（files.outfits 指针与 outfits_alias 都空）："
                          f"{len(rec['unmatched'])} 个件无法归属", "hard")
            else:
                add("B5", f"{len(rec['unmatched'])} 个件归属不到任何服装"
                          f"（多服装 {outfits}，应进 `_待分线（无服装token）` 或改名）："
                          f"{', '.join(rec['unmatched'][:6])}", "hard")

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
    if (d / "说明.md").exists() or _aj(d).exists():   # 账本可能已迁 dist（2026-12-03）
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
    stray_meta = [n for n in stray if n in META_DIRS]           # 已知元目录：容忍但要点出来
    stray_unknown = [n for n in stray if n not in META_DIRS]    # 认不出的目录：真混放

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

    # 归属结果：多服装资产每套归到几件、还有哪些件悬着 —— 改名/搬迁计划的直接输入
    multi = [r for r in recs if len(r["outfits"]) > 1 and r["bind_files"]]
    if multi:
        print("\n== 绑定件服装归属（多服装资产）")
        for r in multi:
            per = "，".join(f"{k} {len(v)}" for k, v in sorted(r["bind_by_outfit"].items())) or "无"
            print(f"  {r['asset']}：{per}"
                  + (f"｜悬空 {len(r['unmatched'])} 件" if r["unmatched"] else ""))
    inferred = [r["asset"] for r in recs if r["inferred_outfit"]]
    if inferred:
        print(f"\n  单服装推断归属（无 token 但唯一服装，不算问题）：{len(inferred)} 个资产")

    hard = sum(n for _c, (n, l) in tally.items() if l == "hard")
    if stray_meta:
        print(f"\nE3  [soft] 资产根有 {len(stray_meta)} 个已知元目录：{'、'.join(stray_meta)}"
              f"（工具副本 / 动画库 / 文档可以放，但别和资产目录混在一层）")
    if stray_unknown:
        print(f"\nE3  [hard] 资产根有 {len(stray_unknown)} 个认不出的目录：{'、'.join(stray_unknown)}"
              f"（既非资产也非已知元目录）")
        hard += 1

    if out:
        write_json(out, {"root": str(root), "assets": recs, "tally": tally,
                         "stray_dirs": stray_meta + stray_unknown}, indent=1)
        print(f"\njson → {out}")

    soft = sum(n for _c, (n, l) in tally.items() if l != "hard")
    print(f"\n硬问题 {hard} 条（A/B/C/E 结构性）；软提醒 {soft} 条")
    return 1 if hard else 0


if __name__ == "__main__":
    raise SystemExit(main())
