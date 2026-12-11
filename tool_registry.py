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

import json
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ADDED = HERE / "scripts_root_added.txt"
LOG = HERE / "reports" / "checks" / "tools_register_log.jsonl"


def _here(root: Path | None = None) -> Path:
    h = (root or HERE.parent) / "_rigcheck"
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
    return toollint.check_scripts_increment((root or HERE.parent), here)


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
        lp.parent.mkdir(parents=True, exist_ok=True)
        with lp.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                                 "stem": stem, "why": why.strip(),
                                 "by": "run.py tools --register"}, ensure_ascii=False) + "\n")
    except OSError as e:                    # 审计写不进去不该吞掉「已登记」这个事实
        return True, f"· {stem} 已写入 {p.name}；但审计行落盘失败：{e}"
    return True, f"· {stem} 已写入 {p.name}（审计行已落 {lp.name}）；重跑 toollint 生效"


def render(root: Path | None = None) -> int:
    """打印增量红项 / 存量 / 掉队。只读。"""
    st = status(root)
    if st.get("error"):
        print("× " + st["error"])
        return 2
    print(f"根级脚本 {st['n_scripts']} 个；新增未收编 {len(st['new_unregistered'])} / "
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
    import subcommands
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
        import toollint_rules
        return sorted(toollint_rules.asset_names(HERE), key=len, reverse=True)
    except Exception:                       # noqa: BLE001  账仓缺失 → 判据无从谈起，不抹
        return []


_ASSET_NAMES = _asset_names()


def draft(here: Path, stems: list[str]) -> list[tuple[str, str]]:
    """给每个未收编脚本生成可直接贴进 `rigcheck_tools.TOOLS` 的一条。

    为什么这么做（2026-12-11 结构性分析 §10.6）：65% 未收编不是「不想登记」，是
    「登记成本 > 写脚本成本」。purpose 直接从 docstring 首句取，runner 由「碰不碰 bpy」
    与是否有 __main__ 推，entry 由「run.py 哪个 cmd_* 提到这个文件」推 —— 人只需扫一眼贴进去。
    推不出来的字段**留 None 并在注释里写明缺什么**，不猜（写错的登记比没有更糟）。
    """
    import subcommands
    import toollint
    out = []
    for stem in stems:
        f = here / f"{stem}.py"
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
    print("# 贴进 rigcheck_tools.py 的 TOOLS 字典；entry 为 None 的先确认 run.py 真不直接调它")
    print("TOOLS_PATCH = {")
    for _stem, text in rows:
        print(text)
    print("}")
    return 0
