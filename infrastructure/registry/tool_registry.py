# -*- coding: utf-8 -*-
"""tool_registry.py — 新脚本「登记」的带校验动作（2026-12-09）

**为什么有它**：规则 17（toollint `check_scripts_increment`）只罚「基线外新增且没入口」
的根级脚本，但仓库一直没有登记动作——人只能手改 `scripts_root_baseline.py` 的
`FROZEN` 字面量，而手改没人验「到底有没有入口」。2026-12-09 实测：一天新增 16 个根级
脚本，toollint 直接 FAIL，处置全凭记忆。

**判据只有一处**：`toollint.has_entry`（TOOLS 台账 / `test_*` / `viewer_*_check` /
被别的根级脚本 import 或 `"x.py"` 字面量引用，四者任一即「有入口」）。本模块不另写一份，
否则会出现「命令说登记成功、闸门说仍无入口」的对打。

**登记不是免死金牌**：没入口时默认**拒绝**，把三条合法路径摆出来；只有显式
`--freeze --why`（说明为什么这个脚本确实不需要统一入口）才写进旁路名单
`scripts_root_added.txt`，并落一行审计（谁、何时、为什么）到
`reports/checks/tools_register_log.jsonl`。

用法（`run.py tools`）：
    python _rigcheck/run.py tools
    python _rigcheck/run.py tools --register gate_snapshot
    python _rigcheck/run.py tools --register probe_x --freeze --why "一次性探针，只直跑"
"""
from __future__ import annotations

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))

from paths_hash import TOOL_REPO_ROOT  # noqa: E402
import time
from pathlib import Path

from proc_io import append_jsonl  # noqa: E402
from paths_hash import REPO_ROOT, reports_root, tool_repo_root  # noqa: E402  报告根唯一事实源

HERE = TOOL_REPO_ROOT
ADDED = HERE / "scripts_root_added.txt"
LOG = reports_root() / "checks" / "tools_register_log.jsonl"


def _here(root: Path | None = None) -> Path:
    h = tool_repo_root(root) if root else HERE
    return h if h.is_dir() else HERE


def _stems(here: Path) -> tuple[set[str], dict]:
    import rigcheck_tools
    import toollint
    tool_stems = {m["file"][:-3] for m in rigcheck_tools.TOOLS.values()}
    return tool_stems, toollint._script_refs(here)


def entry(here: Path, stem: str) -> tuple[bool, str]:
    """(有入口?, 说明)。说明里给出「被谁引用 / 哪类入口」，便于写入提交说明。"""
    import toollint
    tool_stems, refs = _stems(here)
    if stem in tool_stems:
        return True, "在 rigcheck_tools.TOOLS 台账里"
    if toollint.has_entry(stem, refs, tool_stems):
        if stem.startswith("test_"):
            return True, "test_*：run.py selftest 逐个跑"
        if stem.startswith("viewer_") and stem.endswith("_check"):
            return True, "viewer_*_check：独立 --json CLI"
        srcs = sorted(src for src, ms in refs.items() if src != stem and stem in ms)
        return True, "被 " + "、".join(f"{s}.py" for s in srcs[:3]) + " 引用"
    return False, ""


def status(root: Path | None = None) -> dict:
    import toollint
    here = _here(root)
    return toollint.check_scripts_increment((root or REPO_ROOT), here)


HINTS = """\
没入口。三条合法路径（选一条再登记）：
  1. 收进 rigcheck_tools.TOOLS 台账（runner/entry 写清怎么跑）；
  2. 挂 run.py 子命令，或被任一 `_rigcheck/*.py` import / 以 `"x.py"` 字面量引用（闸门认这个引用）；
  3. test_* 或 viewer_*_check 命名（各自由 run.py selftest / --json CLI 兜底）。
都不适用（真的一次性探针/直跑件）→ 加 --freeze --why "<为什么不需要统一入口>"。
注意：`docs/016` 索引只是给人查的目录，补它**不会**消这条红（判据只认上面三条，见 toollint.has_entry）。
"""


def register(stem: str, freeze: bool = False, why: str = "", *,
             root: Path | None = None, added: Path | None = None,
             log: Path | None = None) -> tuple[bool, str]:
    """登记一个根级脚本。(成功?, 说明)。纯函数式：路径可注入，测试不碰真仓。"""
    here = _here(root)
    if not (here / f"{stem}.py").is_file():
        return False, f"× 没有根级脚本 {stem}.py（登记的是 _rigcheck/ 下的根级 .py）"
    ok, why_entry = entry(here, stem)
    if ok:
        return True, f"· {stem} 已有入口（{why_entry}），不需要登记；若仍报红，红项另有原因"
    if not freeze:
        return False, HINTS
    if not why.strip():
        return False, "× --freeze 必须同时给 --why（登记要能回答「为什么它不需要统一入口」）"

    p = added or ADDED
    cur = []
    if p.is_file():
        cur = [ln.strip() for ln in p.read_text(encoding="utf-8").splitlines()
               if ln.strip() and not ln.lstrip().startswith("#")]
    if stem not in cur:
        cur.append(stem)
    p.write_text("\n".join(sorted(cur)) + "\n", encoding="utf-8")

    lp = log or LOG
    try:
        append_jsonl(lp, {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                          "stem": stem, "why": why.strip(),
                          "by": "run.py tools --register"})
    except OSError as e:                    # 审计写不进去不该吞掉「已登记」这个事实
        return True, f"· {stem} 已写入 {p.name}；但审计行落盘失败：{e}"
    return True, f"· {stem} 已写入 {p.name}（审计行已落 {lp.name}）；重跑 toollint 生效"


def render(root: Path | None = None) -> int:
    """打印增量红项 / 存量 / 掉队。只读。"""
    st = status(root)
    if st.get("error"):
        print("× " + st["error"])
        return 2
    here0 = _here(root)
    n_root = len(list(here0.glob("*.py")))
    n_tests = len(list((here0 / "tests").glob("test_*.py"))) if (here0 / "tests").is_dir() else 0
    print(f"规范脚本 {st['n_scripts']} 个（根级历史件 {n_root} / tests {n_tests}）；新增未收编 {len(st['new_unregistered'])} / "
          f"存量 {len(st['stock_unregistered'])} / 名单掉队 {len(st['dropped'])}")
    if st["new_unregistered"]:
        here = _here(root)
        print("\n新增未收编（硬红，逐条给形态，处置见 docs/738 方案 C）：")
        for s in st["new_unregistered"]:
            kind = (st.get("buckets") or {}).get(s, "?")
            ok, msg = entry(here, s)
            print(f"  × {s}.py  [{kind}]  " + (msg if ok else "无入口 → run.py tools --register " + s))
    if st["dropped"]:
        print("\n名单里但盘上没有（该退役就删条目）：" + "、".join(st["dropped"][:5]))
    return 1 if st["new_unregistered"] else 0


# ---------------------------------------------------------------- 台账草稿（2026-12-11）
def _docstring_first(path: Path) -> str:
    """模块 docstring 首句，去掉「文件名 — 」前缀。取不到就给空串，不编。"""
    import ast
    try:
        t = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return ""
    d = (ast.get_docstring(t) or "").strip()
    if not d:
        # 没有 docstring 就退到「文件头第一条像样的注释」：这仓里不少件把用途写在 `#` 里
        # （chain_cov / shell_scan 就是这样），不取等于白扔。仍然取不到就返回空，绝不编。
        import re
        for ln in path.read_text(encoding="utf-8", errors="replace").splitlines()[:40]:
            m = re.match(r"^#\s*(.+)$", ln)
            if not m:
                continue
            txt = m.group(1).strip()
            if len(txt) < 8 or "noqa" in txt or txt.startswith("AI生成") or "coding" in txt:
                continue
            if not re.search(r"[\u4e00-\u9fff]", txt):
                continue
            d = txt
            break
    if not d:
        return ""
    line = d.splitlines()[0].strip()
    for sep in ("—", "：", ":", " - "):
        head, _, tail = line.partition(sep)
        if tail and head.strip().rstrip(".py") in path.name:
            line = tail.strip()
            break
    if "。" in line:                       # 「首句」按句号切，别把第二句也带进 purpose
        line = line.split("。")[0] + "。"
    return line.replace('"', "＂").replace("\n", " ")[:60]


def _cmd_owner(here: Path, stem: str) -> str | None:
    """run.py 里哪个 `cmd_*` 函数提到了 `"<stem>.py"` → 映射回子命令名。"""
    import ast
    from infrastructure.registry import subcommands
    p = here / "run.py"
    if not p.is_file():
        return None
    try:
        tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return None
    owner = None
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef):
            continue
        for sub in ast.walk(node):
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str) \
                    and sub.value.endswith(f"{stem}.py"):
                owner = node.name
                break
        if owner:
            break
    if not owner:
        return None
    for name, fn in subcommands.table().items():
        if fn == owner:
            return name
    return None


def _asset_names() -> list[str]:
    try:
        from infrastructure.lint import toollint_rules
        return sorted(toollint_rules.asset_names(HERE), key=len, reverse=True)
    except Exception:                       # noqa: BLE001  账仓缺失 → 判据无从谈起，不抹
        return []


_ASSET_NAMES = _asset_names()


def _script_path(here: Path, stem: str) -> Path:
    """根 → 一级族目录（与 registry.find_script 同口径，这里避免跨模块耦合）。"""
    p = here / f"{stem}.py"
    if p.exists():
        return p
    for d in sorted(here.iterdir()):
        if d.is_dir() and (d / f"{stem}.py").exists():
            return d / f"{stem}.py"
    return p


def draft(here: Path, stems: list[str]) -> list[tuple[str, str]]:
    """给每个未收编脚本生成可直接贴进 `rigcheck_tools.TOOLS` 的一条。

    为什么这么做（2026-12-11 结构性分析 §10.6）：65% 未收编不是「不想登记」，是
    「登记成本 > 写脚本成本」。purpose 直接从 docstring 首句取，runner 由「碰不碰 bpy」
    与是否有 __main__ 推，entry 由「run.py 哪个 cmd_* 提到这个文件」推 —— 人只需扫一眼贴进去。
    推不出来的字段**留 None 并在注释里写明缺什么**，不猜（写错的登记比没有更糟）。
    """
    from infrastructure.registry import subcommands
    import toollint
    out = []
    for stem in stems:
        # 脚本可能已进族目录（head/ uv/ rig/ …）：只拼根路径会在 draft() 里
        # FileNotFoundError，而"未收编"清单恰恰来自 git 跟踪名，族内件一定会在里面。
        f = _script_path(here, stem)
        if not f.exists():
            # git 跟踪名与磁盘不一致（改名 / rm --cached 还没提交）：不出草稿。
            # 猜一份等于把「盘上没有」写成「已收编」，比不写更糟。
            continue
        bpy = toollint._imports_bpy(f)
        src = f.read_text(encoding="utf-8", errors="replace")
        has_main = "__main__" in src
        runner = "blender_script" if bpy else ("py" if has_main else "lib")
        entry = _cmd_owner(here, stem)
        # 只认「子命令名与文件名对应」的那条：像 rebuild-lian 只是**顺带调一下** mesh_hygiene，
        # 把它当 entry 等于说「跑 mesh_hygiene 就 rebuild 一遍」，错得比不写更贵。
        if entry and stem.replace("_", "-") != entry and stem != entry.replace("-", "_"):
            entry = None
        if entry:
            entry_repr = f'"{entry}"'                     # run.py 有专用子命令
        elif runner == "blender_script" or has_main:
            entry_repr = '"raw"'                          # 手跑：blender -b / python 本文件
        else:
            entry_repr = "None"                           # 纯库，run.py 不直接调
        purpose = _docstring_first(f) or "（缺 docstring 首句：补一句再贴）"
        # purpose 也是「代码字面量」：docstring 里带的资产名会踩 toollint/asset-name（改名即静默失效），
        # 生成期就抹成「某资产」，别让人贴进去再被闸门打回来。
        for _nm in _ASSET_NAMES:
            if _nm and _nm in purpose:
                purpose = purpose.replace(_nm, "某资产")
        text = (f'    "{stem}": {{"file": "{stem}.py", "runner": "{runner}", '
                f'"digest": None, "entry": {entry_repr},\n'
                f'        "purpose": "{purpose}"}},')
        out.append((stem, text))
    return out


def draft_all(root: Path | None = None) -> int:
    """打印全部未收编脚本的台账草稿（只读，不改文件）。"""
    here = _here(root)
    st = status(root)
    if st.get("error"):
        print("× " + st["error"])
        return 2
    stems = list(st.get("new_unregistered") or []) + list(st.get("stock_unregistered") or [])
    if not stems:
        print("· 没有未收编的根级脚本")
        return 0
    rows = draft(here, stems)
    print(f"# 台账草稿 {len(rows)} 条（未收编 {len(st.get('new_unregistered') or [])} 新 + "
          f"{len(st.get('stock_unregistered') or [])} 存量）")
    print("# 贴进 ledger_appended.py 的 apply(T) 末尾（2026-12-11 起追加区在那边，"
          "# 别再往 rigcheck_tools.py 的字面量区塞）；entry 为 None 的先确认 run.py 真不直接调它")
    print("TOOLS_PATCH = {")
    for _stem, text in rows:
        print(text)
    print("}")
    return 0


# ---------------------------------------------------------------- 分类树（2026-12-11）
# 动机：根目录上千个 .py，`ls` 之后没法回答「这堆东西分几类、我该去哪儿找」。
# 只做**只读视图**：不搬文件（搬一次要动 300+ 个测试里的 __file__ 路径假设，风险不对称），
# 但族名、判据、件数一次说清；新件按族命名即可导航。
# 判据用「词干分词」而不是子串：`snapshot` 里的 `shot` 不算截图件（旧版就是这么误伤的）。
_ENTRY = {"run", "rigcheck_tools", "tool_registry", "rigcheck_util", "blender_path", "blender_shim",
          "bl_bridge", "artifact_paths"}
_FAMILIES = [
    ("入口/编排", set(),
     "run.py 与台账/工具链/Blender 桥本身"),
    ("测试", {"test"}, "单元/回归（run.py selftest 全跑）"),
    ("闸门/校验", {"gate", "guard", "check", "lint", "assert", "verify", "audit", "policy",
                   "contract", "contracts", "sanity", "rule", "rules", "freeze"}, "红线：判 PASS/FAIL 的"),
    ("探针/量具", {"probe", "scan", "diag", "measure", "meter", "metrology", "readout", "survey",
                   "forensic", "census", "stat", "stats", "bench"}, "只出读数、不判红"),
    ("身体/比例", {"body", "anthropometry", "clayqa", "clay", "cel", "shader", "proportion", "proportions", "breadth", "shape", "size",
                   "scale", "bust", "waist", "height", "silhouette"}, "三围/体块/比例尺"),
    ("权重/蒙皮", {"weight", "weights", "skin", "skinning", "wgrad", "wprofile", "weld", "remap",
                   "rigid", "deform", "influence", "influences"}, "权重生成/审计/扩带/刚体化"),
    ("UV/贴图", {"uv", "tex", "texture", "atlas", "material", "materials", "normal", "pbr",
                 "xatlas", "pack"}, "UV 岛/图集/贴图/材质"),
    ("网格/拓扑", {"mesh", "topo", "topology", "loop", "loops", "shell", "island", "islands", "quad",
                   "seam", "poly", "decimate", "retopo", "clean", "weld", "hole", "nrm", "normalize"},
     "网格清理/拓扑/接缝"),
    ("切件/分件", {"part", "parts", "split", "zone", "zones", "piece", "pieces", "separate", "multipart",
                   "component", "components"}, "拆件/分区/件级判据"),
    ("骨架", {"rig", "bone", "bones", "skel", "skeleton", "chain", "chains", "joint", "joints",
              "spine", "shoulder", "hip", "hips", "toe", "toes", "foot", "hand", "hands", "ankle",
              "knee", "head", "neck", "arm", "leg", "clavicle", "twist", "ik"}, "建骨/骨链/命名/骨位"),
    ("动作", {"anim", "animation", "pose", "poses", "fk", "walk", "turn", "idle", "jump", "stance",
              "clip", "clips", "spring", "bounce", "retarget", "keyframe", "retime"}, "clip/姿态/弹簧/动作"),
    ("发型", {"hair", "strand", "strands", "bang", "bangs", "ponytail"}, "发束/发链/发型网格"),
    ("渲染/比对", {"shot", "shots", "render", "view", "views", "overlay", "vrt", "compare", "diff",
                   "montage", "contact", "preview", "bake", "page", "card", "sheet"}, "截图/四视图/VRT 比对/图版"),
    ("资产/流程", {"asset", "status", "ledger", "brief", "deliver", "intake", "doc", "docs", "flow",
                   "stage", "stages", "variant", "variants", "archive", "backup", "manifest", "relink",
                   "genintake", "registry", "catalog", "index", "where", "task", "spec"}, "台账/状态/流程闸/文档"),
    ("绑定/整链", {"bind", "binding", "bindlab", "heat", "clav", "clavicle", "yoke", "attach", "graft",
                   "arp", "bbone", "blame", "boundary", "chain_gap"}, "绑定链/肩锁骨/整链对照"),
    ("导出/打包", {"glb", "export", "compact", "pack", "deliver", "gltf", "vrm"}, "GLB/VRM 导出与结构瘦身"),
    ("文档/注释治理", {"comment", "doc", "docs", "claim", "spec", "catalog", "index", "prune"},
     "注释预算/文档去重/索引"),
    ("实验/对照", {"ab", "sweep", "trial", "lab", "exp", "experiment", "baseline", "compare_ab",
                   "patch"}, "A/B、扫掠、第三方对照实验"),
]
_FAMILY_OTHER = ("其他/未归类", "族判据没覆盖到的：这份清单本身就是「命名待规范」待办")


def _tokens(stem: str) -> list[str]:
    s = stem.lower().lstrip("_")
    for ch in "-.":
        s = s.replace(ch, "_")
    return [t for t in s.split("_") if t]


# 名字不带域信息时，退到 docstring 前 1200 字里的中文/英文领域词（顺序即优先级）。
_DOC_HINTS = [
    ("权重/蒙皮", ("权重", "蒙皮", "skinning", "weight")),
    ("UV/贴图", ("UV", "贴图", "图集", "材质", "texture")),
    ("发型", ("发束", "发链", "头发", "发型", "hair")),
    ("切件/分件", ("拆件", "分件", "分区", "件级", "split", "part")),
    ("渲染/比对", ("截图", "四视图", "渲染", "比对", "render", "shot")),
    ("动作", ("动作", "clip", "姿态", "弹簧", "walk")),
    ("网格/拓扑", ("拓扑", "网格", "接缝", "岛", "mesh", "topo")),
    ("骨架", ("骨架", "骨骼", "骨链", "骨位", "rig", "bone")),
    ("闸门/校验", ("闸门", "判词", "红线", "契约", "gate", "lint")),
    ("探针/量具", ("探针", "读数", "量具", "probe", "scan")),
    ("资产/流程", ("台账", "资产", "流程", "状态", "交付", "asset", "status")),
    ("身体/比例", ("三围", "体块", "比例", "身材", "body")),
]


def _doc_text(path: Path, limit: int = 240) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:limit]
    except Exception:
        return ""


def _family_by_doc(stem: str, here: Path) -> str:
    txt = _doc_text(here / f"{stem}.py")
    if not txt:
        return ""
    for name, words in _DOC_HINTS:
        if any(w in txt for w in words):
            return name
    return ""


def _family_by_name(stem: str) -> str:
    """只按文件名判族；判不出来返回空串（给 tree 标注「doc 兜底」用）。"""
    if stem in _ENTRY:
        return "入口/编排"
    toks = _tokens(stem)
    if not toks:
        return ""
    for name, keys, _ in _FAMILIES:
        if keys and toks[0] in keys:
            return name
    for name, keys, _ in _FAMILIES:
        if keys and any(t in keys for t in toks[1:]):
            return name
    return ""


def _family(stem: str) -> str:
    """强判在前：显式入口件 → 首词命中 → 任意词命中。首词优先是刻意的，
    `anim_ik_run` 属动作而不属编排，`hair_wind_test` 属发型而不属测试。"""
    if stem in _ENTRY:
        return "入口/编排"
    toks = _tokens(stem)
    if not toks:
        return _FAMILY_OTHER[0]
    for name, keys, _ in _FAMILIES:
        if keys and toks[0] in keys:
            return name
    for name, keys, _ in _FAMILIES:
        if keys and any(t in keys for t in toks[1:]):
            return name
    hit = _family_by_doc(stem, _here(None))
    return hit or _FAMILY_OTHER[0]


def tree(family: str = "", verbose: bool = False) -> int:
    """按职能族列脚本。只读，不改文件。"""
    here = _here(None)
    try:
        import registry
        paths = registry.script_paths(here)
    except Exception:  # noqa: BLE001
        paths = sorted(here.glob("*.py"))
    by_stem = {p.stem: p for p in paths}
    roots = sorted(by_stem)
    tests = sorted(p.stem for p in (here / "tests").glob("test_*.py"))
    buckets: dict[str, list[str]] = {}
    for s in roots:
        buckets.setdefault(_family(s), []).append(s)
    buckets.setdefault("测试", [])
    buckets["测试"] += tests

    desc = {n: d for n, _, d in _FAMILIES}
    desc[_FAMILY_OTHER[0]] = _FAMILY_OTHER[1]
    order = [n for n, _, _ in _FAMILIES] + [_FAMILY_OTHER[0]]
    if family:
        if family not in buckets:
            print("× 没有这一族：" + family + "（可选：" + "、".join(order) + "）")
            return 2
        rows = buckets[family]
        print(f"── {family}：{len(rows)} 件 · {desc.get(family, '')} ──")
        for s in rows:
            f = by_stem.get(s) or (here / f"{s}.py")
            first = _docstring_first(f) if f.exists() else ""
            mark = "" if _family_by_name(s) else "  (按 docstring 兜底)"
            print(f"  {s:38s} {first[:70]}{mark}")
        return 0

    print(f"规范脚本 {len(roots)} 个 · tests/ {len(tests)} 个 · 合计 {len(roots)+len(tests)}")
    print(f"{'族':14s}{'件数':>6s}   说明")
    for name in order:
        rows = buckets.get(name, [])
        print(f"{name:14s}{len(rows):>6d}   {desc.get(name, '')}")
    print("\n示例（--family <族> 展开全族）：")
    for name in order:
        rows = buckets.get(name, [])
        if rows:
            print(f"  {name:14s} " + "、".join(rows[:4]) + ("…" if len(rows) > 4 else ""))
    return 0
