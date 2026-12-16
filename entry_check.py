# -*- coding: utf-8 -*-
"""entry_check.py — 入口收敛守卫：AGENTS 只许是红线（docs/1020）

    python _rigcheck/run.py entrycheck / python _rigcheck/entry_check.py [--selftest]

三层：skill=操作唯一事实源、docs=证据库、AGENTS=≤70 行红线。
判据 E1–E23 见 docs/1020、820–834；每码必须有独立红例（覆盖率断言）。
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
from blender_path import WORKSPACE_RUNTIME_DIR  # noqa: E402

ENTRY_REV = 18
MAX_AGENTS_LINES = 70
SKILLS_DIR = Path(".agents/skills")
MAIN_SKILL = SKILLS_DIR / "3d-asset-pipeline" / "SKILL.md"
DESC_BUDGET, DESC_MAX_ENUM = 220, 14
DESC_BAN = ("禁止", "不要", "不许", "别读", "不含")
NEG_RE = re.compile(r"(?<!要)禁止|(?<!要)不要(?!求)|不许|不得|切勿|别(?=[把当绕直预混复])")
NEG_BASELINE = NEG_REF_BASELINE = 0   # 正文/引用层禁令已清零；新增先抬线并写理由
BUDGET_ECHO = ("PC 150", "≤8 万面", "150/移动 90", "Quest 75")
DEAD_END_MAX = 180
DESC_BRANCHES = {"3d-asset-pipeline": ("S0", "S1", "S2", "S3", "S4a", "S4b", "S5", "S6"),
                 "rig-binding": ("U1", "U2", "U3", "S6"),
                 "scope-grill": ("D1", "D2", "D3", "D4", "D5")}
MD_LINK = re.compile(r"\]\(([^)#]+\.md)\)")
LINK_RE = re.compile(r"\]\(([^)]+?\.md)(?:#[^)]*)?\)|`([^`\s]+?\.md)`")
# E17 豁免（2026-12-09 扩）：可达性只对「正式文档」成立。
#   .work/              交接件与实验草稿（会被清理，不是文档，按可达性计必假红）
#   _rigcheck/reports/  数据/读数目录（docs/README 规矩：只放 json/png，不放文档）
#   _rigcheck/archive/  _rigcheck/baselines/  冻结读数与基线快照（料，不是知识）
#   docs/freeze/        冻结快照（时间点读数，不进阅读路径）
UNREACHABLE_EXEMPT = ("rigcheck-assets/", "rigcheck-binding/", "rigcheck-dist/",
                      ".work/", "_rigcheck/.work/", ".zcode/",
                      "_rigcheck/reports/", "_rigcheck/archive/",
                      "_rigcheck/baselines/", "docs/freeze/",
                      # 2026-12-12 修：原写 "_archive/"，但 rel 是相对仓库根的路径
                      # （`docs/_archive/700-….md`），前缀根本匹配不上——退役归档一直被
                      # 当成「服役却没人读」。07/701/703 移进 _archive 后才暴露。
                      "_archive/", "docs/_archive/",
                      "docs/claims/", "docs/known_limits/")  # 账与登记表，不是知识文档（同 docs/freeze）


_TEXT_CACHE: dict[Path, str] = {}


def _rd(p: Path) -> str:
    """读 md 带缓存：一条 rows() 里同一份文件被 E11/E12/E13/E17 反复读 4~6 次。"""
    hit = _TEXT_CACHE.get(p)
    if hit is None:
        hit = p.read_text(encoding="utf-8") if p.exists() else ""
        _TEXT_CACHE[p] = hit
    return hit


def _key(p) -> str:
    """词法绝对路径（不碰文件系统）：resolve() 每次要 lstat 整条链，本机 ~2ms/次。"""
    return os.path.normcase(os.path.normpath(os.path.abspath(str(p))))


TREE_SKIP = ("rigcheck-assets", "rigcheck-binding", "rigcheck-dist", "node_modules",
             "__pycache__", "legacy", "papers", "upstream", "vendor")


def _md_list(root: Path) -> list[Path]:
    """列项目文档，剪掉字节仓及工作区根下的本地运行环境。

    pathlib.rglob 在这台机上要 27s（全树 3227 个条目 × 每次 lstat ~2ms）；os.scandir
    只读 dirent、剪掉字节仓后只剩 ~500 个条目，实测 0.2s。
    """
    out: list[Path] = []
    root = Path(root)
    stack = [root]
    while stack:
        d = stack.pop()
        try:
            it = os.scandir(d)
        except OSError:
            continue
        with it:
            for e in it:
                if e.is_dir(follow_symlinks=False):
                    if e.name in TREE_SKIP or e.name == ".git":
                        continue
                    child = Path(e.path)
                    if d == root and (e.name == WORKSPACE_RUNTIME_DIR or (
                            e.name.startswith(".venv") and (child / "pyvenv.cfg").is_file())):
                        continue
                    stack.append(child)
                elif e.name.endswith(".md"):
                    out.append(Path(e.path))
    return sorted(out)


def _reachable(root: Path, known: set[str] | None = None) -> set[str]:
    """从 AGENTS/README/ACTIVE/各 SKILL.md 出发沿 md 链接走，返回可达文件的词法 key。"""
    known = known or {_key(p) for p in _md_list(root)}
    seen: set[str] = set()
    seeds = [root / "AGENTS.md", root / "README.md", root / "ACTIVE.md"] + list((root / SKILLS_DIR).glob("*/SKILL.md"))
    stack = [_key(e) for e in seeds]
    while stack:
        cur = stack.pop()
        if cur in seen or cur not in known:
            continue
        seen.add(cur)
        for m in LINK_RE.finditer(_rd(Path(cur))):
            tgt = (m.group(1) or m.group(2) or "").strip()
            if not tgt or tgt.startswith("http"):
                continue
            for cand in (Path(cur).parent / tgt, root / tgt):
                k = _key(cand)
                if k in known and k not in seen:
                    stack.append(k)
    return seen


def _desc(p: Path) -> str:
    m = re.search(r"^description:\s*(.+)$", _rd(p), re.M)
    return m.group(1).strip() if m else ""


def _negs(text: str, strip: tuple[str, ...] = ()) -> list[str]:
    for s in strip:
        text = text.replace(s, "")
    return [ln for ln in text.splitlines() if NEG_RE.search(ln)]


def _tool_count() -> int | None:
    """工具仓 HEAD 里的 .py 数（docs/016 的 auto:tool-count 认这个口径）。"""
    env = os.environ.get("ENTRY_TOOLCOUNT")          # 仅 --selftest 用
    if env:
        return int(env)
    try:
        cp = subprocess.run(["git", "-C", str(Path(__file__).resolve().parent),
                             "ls-tree", "-r", "HEAD", "--name-only"],
                            capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    if cp.returncode != 0:
        return None
    # 只数根级 .py：与 docgen._tool_counts 同口径（子目录件不算「clone 工具仓看到几件」）
    return sum(1 for ln in cp.stdout.splitlines() if ln.endswith(".py") and "/" not in ln)


def rows(root: Path = Path(".")) -> list[tuple[str, str, bool, str]]:
    """返回 [(码, 名, 通过?, 说明)]。纯读取，不写盘。"""
    out: list[tuple[str, str, bool, str]] = []
    A = out.append
    S = sorted((root / SKILLS_DIR).glob("*/SKILL.md"))
    R = sorted((root / SKILLS_DIR).glob("*/references/*.md"))
    bodies = {p: _rd(p) for p in S}
    descs = {p.parent.name: _desc(p) for p in S}
    ag = _rd(root / "AGENTS.md")
    n = len(ag.splitlines()) if ag else 10**6
    A(("E1", "AGENTS 行数", n <= MAX_AGENTS_LINES, f"{n} 行（上限 {MAX_AGENTS_LINES}）"))
    main = _rd(root / MAIN_SKILL)
    A(("E2", "主 skill 与事实源声明", "三层事实源" in main and bool(main),
       "存在且声明" if "三层事实源" in main and main else "缺文件或缺声明"))
    miss = []
    for p, b in bodies.items():
        for l in MD_LINK.findall(b):
            if l.startswith("http") or "*" in l:
                continue                      # 通配链接是族指针，不是具体文件
            if not (p.parent / l).resolve().exists():
                miss.append(f"{p.parent.name}→{l}")
        if not (p.parent / "references").is_dir():
            miss.append(f"{p.parent.name}/references/（目录缺失）")
    for l in set(re.findall(r"`([^`]*?/[^`]*?\.md)`", ag)):
        if l.startswith("http") or "*" in l:
            continue
        if not (root / l).exists():
            miss.append(f"AGENTS→{l}")
    A(("E3", "references 链接闭合", not miss, "全部命中" if not miss else f"缺 {len(miss)}：{miss[:3]}"))
    f = ag.count("```") // 2
    A(("E4", "AGENTS 无操作代码块", f <= 1, f"{f} 个围栏（上限 1）"))
    for name, d in descs.items():
        if not d:
            A(("E5", f"{name} description", False, "frontmatter 无 description"))
            continue
        A(("E5", f"{name} description 预算", len(d) <= DESC_BUDGET, f"{len(d)} 字（上限 {DESC_BUDGET}）"))
        if DESC_BRANCHES.get(name):
            m = [b for b in DESC_BRANCHES[name] if b not in d]
            A(("E6", f"{name} 分支触发齐全", not m, "全在" if not m else f"缺 {m}"))
        hit = [w for w in DESC_BAN if w in d]
        A(("E7", f"{name} 描述正向表述", not hit, "无禁令词" if not hit else f"禁令词 {hit}"))
        k = d.count("、") + d.count("；")
        A(("E8", f"{name} 描述不堆同义词", k <= DESC_MAX_ENUM, f"顿号/分号 {k} 项（上限 {DESC_MAX_ENUM}）"))
    owners: dict[str, list[str]] = {}
    for name, d in descs.items():
        for q in re.findall(r"「([^」]+)」", d):
            owners.setdefault(q, []).append(name)
    clash = {q: v for q, v in owners.items() if len(v) > 1}
    A(("E9", "描述口语触发不撞车", not clash, "无重复" if not clash else f"重复 {list(clash)[:3]}"))
    det = [f"{p.parent.name} {k}" for p, b in bodies.items()
           for k in [len(_negs(b.split("---", 2)[-1], ("§禁止句",)))] if k]
    tot = sum(int(x.rsplit(" ", 1)[1]) for x in det)
    A(("E10", "正文禁令句", tot <= NEG_BASELINE,
       f"{tot} 句（基线 {NEG_BASELINE}）" + (f"：{'、'.join(det)}" if det else "")))
    linked = set()
    for p in list(S) + R:
        for l in MD_LINK.findall(_rd(p)):
            if not l.startswith("http"):
                linked.add(_key(p.parent / l))
    orphan = [p.name for p in R if _key(p) not in linked]
    A(("E11", "引用层无孤儿", not orphan, "全部被引用" if not orphan else f"没人读 {len(orphan)}：{orphan[:3]}"))
    det2 = [f"{p.name}+{k}" for p in R
            for k in [len(_negs(_rd(p), ("§口径句", "§禁止句")))] if k]
    rt = sum(int(x.rsplit("+", 1)[1]) for x in det2)
    A(("E12", "引用层禁令句", rt <= NEG_REF_BASELINE,
       f"{rt} 句（基线 {NEG_REF_BASELINE}）" + (f"：{'、'.join(det2[:3])}" if det2 else "")))
    echo = [f"{md.name}→{pat}" for md in sorted((root / SKILLS_DIR).rglob("*.md"))
            for ln in _rd(md).splitlines() if "--bones" not in ln
            for pat in BUDGET_ECHO if pat in ln]
    A(("E13", "预算阈值单源", not echo, "包内无抄写" if not echo else f"抄了 {len(echo)} 处：{echo[:3]}"))
    seen: dict[str, list[str]] = {}
    for p in R:
        for m in re.finditer(r"```[a-zA-Z]*\n(.*?)```", _rd(p), re.S):
            norm = "\n".join(x.strip() for x in m.group(1).splitlines() if x.strip())
            if "\n" in norm:
                seen.setdefault(norm, []).append(f"{p.parent.parent.name}/{p.name}")
    dup = {k: v for k, v in seen.items() if len(set(v)) > 1}
    A(("E14", "命令块不跨文件抄写", not dup,
       "无重复块" if not dup else f"{len(dup)} 块重复：{next(iter(dup.values()))[:2]}"))
    body = _rd(root / SKILLS_DIR / "3d-asset-pipeline" / "references" / "hard-rules.md")
    items = []
    if "## 死路表" in body:
        cur = None
        for ln in body.split("## 死路表", 1)[1].split("\n## ", 1)[0].splitlines():
            if ln.startswith("- "):
                if cur:
                    items.append(cur)
                cur = ln
            elif cur and ln.startswith("#"):
                items.append(cur)
                cur = None
            elif cur and ln.strip():
                cur += "\n" + ln
        if cur:
            items.append(cur)
    flat = [i.replace("\n", "") for i in items]
    over = [f"{i[2:14]}…{len(i)}字" for i in flat if len(i) > DEAD_END_MAX]
    A(("E15", "死路表单条长度", not over,
       f"{len(flat)} 条，最长 {max(map(len, flat), default=0)} 字（上限 {DEAD_END_MAX}）"
       + (f"：{'、'.join(over[:2])}" if over else "")))
    ag_echo = [p for ln in ag.splitlines() for p in BUDGET_ECHO if p in ln]
    ag_neg = len(_negs(ag))
    A(("E16", "AGENTS 红线层口径", ag_neg == 0 and not ag_echo,
       f"禁令 {ag_neg} 句、阈值抄写 {len(ag_echo)} 处" + (f"：{ag_echo[:2]}" if ag_echo else "")))
    g = _rd(root / SKILLS_DIR / "scope-grill" / "SKILL.md")
    qs = {m for m in re.findall(r"^- \*\*Q([1-4])[^*]*\*\*.*?答不上来：\S", g, re.M)}
    A(("E18", "立项四问带处置", len(qs) == 4,
       f"四问 {len(qs)}/4 带处置" + ("" if len(qs) == 4 else f"：缺 Q{sorted({"1", "2", "3", "4"} - qs)}")))
    gl = _rd(root / SKILLS_DIR / "scope-grill" / "SKILL.md")
    sec = gl.split("## 反问", 1)[1].split("\n## ", 1)[0] if "## 反问" in gl else ""
    OWN = ("跑命令能答", "仓库能查", "只能问用户")
    own = [k for k in OWN if k in sec]
    nb = len([ln for ln in sec.splitlines() if ln.startswith("- ")])
    A(("E19", "反问归属三类齐备", len(own) == 3 and nb >= 3,
       f"{len(own)}/3 类归属、{nb} 条" + ("" if len(own) == 3 else f"：缺 {[k for k in OWN if k not in own]}")))
    all_md = _md_list(root)
    reach = _reachable(root, {_key(p) for p in all_md})
    base = _key(root)
    bad = []
    for p in all_md:
        rel = os.path.relpath(_key(p), base).replace(os.sep, "/")
        if rel.startswith(UNREACHABLE_EXEMPT) or _key(p) in reach:
            continue
        bad.append(rel)
    A(("E17", "无不可达文档", not bad, "全部可达" if not bad else f"{len(bad)} 份没人读：{bad[:3]}"))
    nt = _tool_count()
    p16 = next(iter(sorted((root / "docs").glob("016-*.md"))), None)
    # 只比「脚本总数」：docgen 的行文是「N 个脚本 / M 入库 + K 临时」，M 是入库数
    # （交付件/临时不计），拿 M 去比工具仓 HEAD 会必然差 1（2026-12-09 实测 593/592 恒红）。
    nums = {int(x) for x in re.findall(r"(\d+) 个脚本", _rd(p16) if p16 else "")}
    # 2026-12-11：并行会话高频增件（实测 10 分钟 1026→1030），逐字相等必然恒红。
    # 口径：工具仓只增不减 → 文档**滞后 ≤8 件**算同步；文档数 > HEAD 是吹牛，仍判红。
    _lag = (nt - max(nums)) if (nt is not None and nums) else 0
    _ok20 = nt is None or not nums or (0 <= _lag <= 8)
    A(("E20", "工具计数与工具仓同步", _ok20,
       f"文档 {sorted(nums) or '—'} / 工具仓 HEAD {nt if nt is not None else '—'}"
       + ("" if _ok20 else f"（滞后 {_lag} 件，上限 8）")))
    act = _rd(root / "ACTIVE.md")
    alinks = re.findall(r"\]\(([^)#\s]+\.md)\)", act)
    amiss = [l for l in alinks if not (root / l).exists()]
    aentries = sum(1 for ln in act.splitlines() if ln.strip().startswith("- ["))
    aptr = act.count("当前指针")
    ok21 = bool(act) and aentries <= 15 and not amiss and aptr == 1
    A(("E21", "活性层入口", ok21,
       "缺 ACTIVE.md" if not act else
       f"必读 {aentries} 条（上限 15）/ 断链 {len(amiss)} / 指针 {aptr} 处"
       + (f"：{amiss[:2]}" if amiss else "")))
    # E22：同一事实只有一个住所——ACTIVE 内链接不重复；阶段表「最新证据」列每行 ≤1 条。
    all_links = re.findall(r"\]\(([^)]+?\.md)\)", act)
    dup_links = sorted({l for l in all_links if all_links.count(l) > 1})
    multi = []
    in_tbl = False
    for ln in act.splitlines():
        if ln.startswith("|") and "最新证据" in ln:
            in_tbl = True
            continue
        if in_tbl and ln.startswith("|---"):
            continue
        if in_tbl and not ln.startswith("|"):
            in_tbl = False
            continue
        if in_tbl:
            cells = ln.strip().strip("|").split("|")
            refs = re.findall(r"docs/[0-9]{3,4}|docs/[^\s`)]+?\.md", cells[-1]) if cells else []
            if len(refs) > 1:
                multi.append(f"{cells[0].strip()}×{len(refs)}")
    # E23：单向断言——ACTIVE 点名的必读必须是「现役」；反向不约束（证据里藏着现役不报）。
    arefs = set(re.findall(r"\]\((docs/[^)]+?\.md)\)", act)) | set(re.findall(r"`(docs/[^`]+?\.md)`", act))
    not_act = []
    for r in sorted(arefs):
        pth = root / r
        if Path(r).name == "README.md" or not pth.exists():
            continue
        m = re.search(r"(?m)^>\s*服役\s*[：:]\s*(.+)$", _rd(pth))
        if not m or not m.group(1).strip().startswith("现役"):
            not_act.append(f"{Path(r).name}={m.group(1).strip() if m else '缺头'}")
    A(("E23", "活性必读=现役", not not_act,
       f"引用 {len(arefs)} 条，非现役 {len(not_act)}" + (f"：{not_act[:2]}" if not_act else "")))

    A(("E22", "活性证据唯一", not dup_links and not multi,
       f"重复链接 {len(dup_links)} / 并列证据 {len(multi)}"
       + (f"：{dup_links[:2]}" if dup_links else "") + (f"：{multi[:2]}" if multi else "")))
    return sorted(out, key=lambda r: int(r[0][1:]))   # 码序输出：插块不改变阅读顺序


check = rows          # run.py 的调用名（`cmd_entrycheck` 取 check(Path("."))）


GOOD = ("本项目生成侧入口：S0 接手 → S1 参考图 → S2 生成 → S3 白模体检 → "
        "S4a 整模 UV / S4b 拆分 → S5 贴图 → S6 入库。")
BLOCK = "```cmd\npython _rigcheck/run.py shots --glb x.glb\npython _rigcheck/run.py raw x.glb\n```\n"


def _fixtures() -> list[tuple[str, set[str], dict]]:
    """(名, 期望红码, 装置)：每码一个只触发它的最小装置。"""
    return [
        ("合规", set(), dict(desc=GOOD)),
        ("违规描述", {"E5", "E6", "E7", "E8"}, dict(desc="禁止" + "、" * 20 + "x" * 250)),
        ("口语撞车", {"E9"}, dict(desc=GOOD + "用户说「走路像僵尸」也从这里进。",
                                 second="U1 → U2 → U3/U4 → S6。用户说「走路像僵尸」也走这里。")),
        ("正文禁令", {"E10"}, dict(desc=GOOD, body="\n禁止焊拓扑。\n")),
        ("引用孤儿", {"E11", "E12"}, dict(desc=GOOD, refs={"orphan.md": "# 孤儿\n\n禁止焊拓扑。\n"})),
        ("阈值抄写", {"E13"}, dict(desc=GOOD + "面数 PC ≤8 万面。")),
        ("不要求豁免", set(), dict(desc=GOOD, refs={"ok.md": "# 读数\n\nB 拆分不要求 UV 读数。\n"}, link=True)),
        ("命令块重复", {"E14"}, dict(desc=GOOD, refs={"a.md": "# a\n\n" + BLOCK, "b.md": "# b\n\n" + BLOCK},
                                     link=True)),
        ("死路表超长", {"E15"}, dict(desc=GOOD, refs={"hard-rules.md":
                                                    "# 硬规矩\n\n## 死路表（踩过）\n\n- " + "某条经验" * 60
                                                    + "（`docs/1`）。\n\n## 别节\n"})),
        ("AGENTS 禁令", {"E16"}, dict(desc=GOOD, agents="# 红线\n\n1. 禁止焊拓扑。\n")),
        ("AGENTS 超行", {"E1"}, dict(desc=GOOD, agents="# 红线\n" + "\n".join(f"- 行 {i}" for i in range(80)))),
        ("缺三层声明", {"E2"}, dict(desc=GOOD, no_three=True)),
        ("链接指空", {"E3"}, dict(desc=GOOD, body="\n三层事实源见 [没这份](references/nope.md)。\n")),
        ("AGENTS 双围栏", {"E4"}, dict(desc=GOOD, agents="# 红线\n\n```\na\n```\n\n```\nb\n```\n")),
        ("docs 孤儿", {"E17"}, dict(desc=GOOD, docs={"orphan.md": "# 没人链我\n"})),
        # 交接件/读数目录不是文档：同一份没人链，放在 .work/ 不应触发 E17（2026-12-09 实测 28 份假红）
        ("工作区交接件豁免", set(), dict(desc=GOOD, docs={".work/handoff/x.md": "# 交接\n"})),
        ("工作区本地运行环境", set(), dict(desc=GOOD, docs={
            ".rigcheck-runtime/blender/README.md": "# 第三方说明",
            ".venv/pyvenv.cfg": "home = /tmp/python",
            ".venv/lib/README.md": "# 依赖说明",
            ".venv-bpy/pyvenv.cfg": "home = /tmp/python3",
            ".venv-bpy/lib/README.md": "# 依赖说明",
        })),
        ("环境目录同名非豁免", {"E17"}, dict(desc=GOOD, docs={
            ".venv/README.md": "# 无 pyvenv.cfg 的项目文档",
        })),
        ("四问缺一", {"E18"}, dict(desc=GOOD, grill=True)),
        ("反问缺类", {"E19"}, dict(desc=GOOD, grill="noask")),
        ("计数不同步", {"E20"}, dict(desc=GOOD, docs={"016-tool-index.md": "Σ 9 个脚本 / 9 入库\n"}, toolcount="8")),
        ("活性层超载", {"E21"}, dict(desc=GOOD, docs={"x.md": "# x\n"},
                                     active="# ACTIVE\n\n> 当前指针：S0\n\n"
                                     + "\n".join(f"- [x](docs/x.md)" for _ in range(20)) + "\n")),
        ("活性必读非现役", {"E23"}, dict(desc=GOOD,
                                     docs={"x.md": "# x\n\n> 一句话：x\n> 服役：证据\n> 来源：—\n> 状态：—\n"},
                                     active="# ACTIVE\n\n> 当前指针：S0\n\n- [x](docs/x.md)\n")),
        ("活性证据并列", {"E22"}, dict(desc=GOOD, docs={"x.md": "# x\n"},
                                     active="# ACTIVE\n\n> 当前指针：S0\n\n"
                                     "- [x](docs/x.md)\n\n- [x](docs/x.md)\n")),
    ]


def _selftest() -> int:
    import tempfile
    covered: set[str] = set()
    log = []
    for name, want, spec in _fixtures():
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            d = root / SKILLS_DIR / "3d-asset-pipeline"
            d.mkdir(parents=True)
            (d / "SKILL.md").write_text(
                f"---\nname: 3d-asset-pipeline\ndescription: {spec['desc']}\n---\n"
                +                 ("" if spec.get("no_three") else "三层事实源见 docs。\n") + spec.get("body", ""),
                encoding="utf-8")
            if spec.get("second"):
                s2 = root / SKILLS_DIR / "rig-binding"
                s2.mkdir()
                (s2 / "SKILL.md").write_text(f"---\nname: rig-binding\ndescription: {spec['second']}\n---\n",
                                             encoding="utf-8")
            refs = spec.get("refs") or {}
            (d / "references").mkdir(exist_ok=True)
            if refs:
                for fn, txt in refs.items():
                    (d / "references" / fn).write_text(txt, encoding="utf-8")
            if spec.get("link"):
                with open(d / "SKILL.md", "a", encoding="utf-8") as fh:
                    fh.write("\n" + " ".join(f"[{k}](references/{k})" for k in refs) + "\n")
            g = root / SKILLS_DIR / "scope-grill"
            (g / "references").mkdir(parents=True)
            n = 3 if spec.get("grill") else 4         # grill=True：只写三问，缺 Q4 → E18
            ask = ("## 反问\n\n- 跑命令能答的：自己跑。\n- 仓库能查的：查台账。\n"
                   + ("" if spec.get("grill") == "noask" else "- 只能问用户的：一次问全给选项。\n"))
            (g / "SKILL.md").write_text(
                "---\nname: scope-grill\ndescription: D1 D2 D3 D4 D5 四问\n---\n"
                + "".join(f"- **Q{i} 问题{i}**：说明 → 答不上来：处置。\n" for i in range(1, n + 1)) + ask,
                encoding="utf-8")
            (root / "AGENTS.md").write_text(spec.get("agents", "# 红线\n"), encoding="utf-8")
            (root / "ACTIVE.md").write_text(spec.get("active", "# ACTIVE\n\n> 当前指针：S0\n"), encoding="utf-8")
            for sub, files in (spec.get("docs") or {}).items():
                # 嵌套路径（如 `.work/handoff/x.md`）按相对根的写法展开，别只塞进 docs/
                pth = root / (sub if sub.startswith(".") else "docs/" + sub)
                pth.parent.mkdir(parents=True, exist_ok=True)
                pth.write_text(files, encoding="utf-8")
            got = {r[0] for r in rows(root) if not r[2]}
            covered |= got
            log.append(f"{name}{sorted(got)}")
            if not want <= got:
                print(f"  [FAIL] {name}：期望 {sorted(want)} 实际 {sorted(got)}")
                return 1
            if not want and got:
                print(f"  [FAIL] {name}：应全绿，实际 {sorted(got)}")
                return 1
    codes = {r[0] for r in rows(Path(__file__).resolve().parents[1])}   # 覆盖率按仓库根算，与 cwd 无关
    uncovered = sorted(codes - covered)
    print(f"  [{'OK' if not uncovered else 'FAIL'}] selftest：{len(_fixtures())} 例；"
          f"覆盖率 {len(codes & covered)}/{len(codes)} 码有红例" + (f"，缺：{uncovered}" if uncovered else ""))
    return 0 if not uncovered else 1


def main() -> int:
    ensure_utf8_stdio()
    if "--selftest" in sys.argv[1:]:
        return _selftest()
    print(f"== 入口收敛守卫 (rev {ENTRY_REV}) ==")
    bad = 0
    for code, name, ok, msg in rows(Path(".")):
        print(f"  [{'OK' if ok else 'FAIL'}] {code} {name}：{msg}")
        bad += 0 if ok else 1
    print(f"  判词: {'ENTRY_OK' if not bad else 'ENTRY_DRIFT'}")
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
