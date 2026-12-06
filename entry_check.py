# -*- coding: utf-8 -*-
"""entry_check.py — 入口收敛守卫：AGENTS 只许是红线，不许再长回操作手册（docs/1020）

    python _rigcheck/run.py entrycheck
    python _rigcheck/entry_check.py

为什么要（2026-12-05 收敛）：AGENTS.md 曾长到 196 行，与 skill 的阶段卡、硬规矩三处各写一份，
改一条要同步三处，新人还是找不到规范。收敛后定死三层：skill=操作唯一事实源、docs=证据库、
AGENTS=≤70 行红线。没有守卫就会慢慢长回去。

判据（任一不满足即退 1）：
  E1 AGENTS.md 行数 ≤ 70
  E2 `.agents/skills/3d-asset-pipeline/SKILL.md` 存在，且含「三层事实源」声明行
  E3 每个 skill 的 `references/*.md` 都存在；SKILL.md 里 `references/xxx.md` 链接目标齐全
  E4 AGENTS.md 里不出现成段命令围栏（``` 块 ≤ 1），防止操作表回迁
  E5 每个 skill 的 `description` ≤ 220 字（skill 描述是每轮都占上下文的指针，docs/820）
  E6 声明过的每个分支在 description 里各有触发词（一分支一触发）
  E7 description 不出现禁令词（禁令把被禁行为拉进上下文，改写成正向目标）
  E8 description 的顿号/分号项 ≤ 14（同义词堆叠会把真正区分分支的词淹掉）
  E9 两张卡的口语触发词不重复（同一句症状挂两处 = 路由二义）
  E10 正文禁令句数 = 0（禁令把被禁行为拉进上下文；要加先抬 NEG_BASELINE 并在 docs 说明）
  E11 每份 references/*.md 至少被一处引用（写了没人读 = 等于不存在）
  E12 引用层禁令句总数 ≤ 冻结基线（新增即红，逐卡清理时下调基线）
  E13 预算阈值不抄进技能包（真源 `rigcheck_util.BUDGET_TIERS`，包内只写档名）

输出一行一判据，便于挂 CI。`--selftest` 证明 E5–E8 真能检出（防恒空检查器）。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

ENTRY_REV = 12
MAX_AGENTS_LINES = 70
SKILLS_DIR = Path(".agents/skills")
MAIN_SKILL = SKILLS_DIR / "3d-asset-pipeline" / "SKILL.md"

# ---- 描述指针（docs/820）----
# 依据：skill 的 description 是每轮都占上下文的指针，"措辞"决定触发率；
# 一个分支只留一个触发词，同义词堆叠等于同一分支写 N 遍，把真区分的词淹掉。
DESC_BUDGET = 220          # 字（含标点）
DESC_MAX_ENUM = 14         # 顿号 + 分号项上限
DESC_BAN = ("禁止", "不要", "不许", "别读", "不含")
# 正文禁令句：只认祈使性的「禁止/不许/不要/不得/切勿/别X」。
# 非禁令形态（不算）：「要不要」疑问、「不要求」是陈述要求有无、「不算/不判」是判词。
NEG_RE = re.compile(r"(?<!要)禁止|(?<!要)不要(?!求)|不许|不得|切勿|别(?=[把当绕直预混复])")
NEG_BASELINE = 0          # 2026-12-06 正文已清零（docs/822）；新增禁令先抬线并写理由
# 引用层禁令句按文件冻结（docs/824）：清一份就把该份下调，新增即红。
# 只记条数不记内容——清单本身也是缓存，改了数量记得改这里。
# 预算阈值的已知抄写形态（2026-12-06 清掉 3 处）。命令行示例（含 --bones）豁免。
BUDGET_ECHO = ("PC 150", "≤8 万面", "150/移动 90", "Quest 75")
DEAD_END_MAX = 180        # 死路表单条字数上限（2026-12-06 压完最长 180）
# 引用层禁令句（2026-12-06 清到底，docs/827）：每份跑过逐句改写，基线归零。
# 以后新增一句就红——要么改写，要么在 docs 里写明为什么这句必须留着。
NEG_REF_BASELINE = 0
DESC_BRANCHES = {          # 一分支一触发：改分支先改这里，检查器会跟着红
    "3d-asset-pipeline": ("S0", "S1", "S2", "S3", "S4a", "S4b", "S5", "S6"),
    "rig-binding": ("U1", "U2", "U3", "S6"),
}


def _description(skill_md: Path) -> str:
    text = skill_md.read_text(encoding="utf-8") if skill_md.exists() else ""
    m = re.search(r"^description:\s*(.+)$", text, re.M)
    return m.group(1).strip() if m else ""


def desc_rows(root: Path = Path(".")) -> list[tuple[str, str, bool, str]]:
    """E5–E8：描述指针的预算 / 分支覆盖 / 正向表述 / 同义词堆叠。"""
    out = []
    for sk in sorted((root / SKILLS_DIR).glob("*/SKILL.md")):
        name = sk.parent.name
        desc = _description(sk)
        if not desc:
            out.append(("E5", f"{name} description", False, "frontmatter 无 description"))
            continue
        out.append(("E5", f"{name} description 预算",
                    len(desc) <= DESC_BUDGET, f"{len(desc)} 字（上限 {DESC_BUDGET}）"))
        branches = DESC_BRANCHES.get(name)
        if branches:
            miss = [b for b in branches if b not in desc]
            out.append(("E6", f"{name} 分支触发齐全", not miss,
                        "全在" if not miss else f"缺 {miss}"))
        hit = [w for w in DESC_BAN if w in desc]
        out.append(("E7", f"{name} 描述正向表述", not hit,
                    "无禁令词" if not hit else f"禁令词 {hit}"))
        n = desc.count("、") + desc.count("；")
        out.append(("E8", f"{name} 描述不堆同义词", n <= DESC_MAX_ENUM,
                    f"顿号/分号 {n} 项（上限 {DESC_MAX_ENUM}）"))
    # E9：同一句口语症状不能同时挂在两张卡上，否则路由二义
    owners: dict[str, list[str]] = {}
    for sk in sorted((root / SKILLS_DIR).glob("*/SKILL.md")):
        for q in re.findall(r"「([^」]+)」", _description(sk)):
            owners.setdefault(q, []).append(sk.parent.name)
    clash = {q: v for q, v in owners.items() if len(v) > 1}
    out.append(("E9", "描述口语触发不撞车", not clash,
                "无重复" if not clash else f"重复 {list(clash)[:3]}"))
    # E10：正文禁令句（`§禁止句` 是指向小节名的指针，剔除后再数）
    total, detail = 0, []
    for sk in sorted((root / SKILLS_DIR).glob("*/SKILL.md")):
        body = sk.read_text(encoding="utf-8").split("---", 2)[-1].replace("§禁止句", "")
        n = len([ln for ln in body.splitlines() if NEG_RE.search(ln)])
        total += n
        if n:
            detail.append(f"{sk.parent.name} {n}")
    out.append(("E10", "正文禁令句", total <= NEG_BASELINE,
                f"{total} 句（基线 {NEG_BASELINE}）" + (f"：{'、'.join(detail)}" if detail else "")))

    # E11：引用层孤儿（写了没人读）——链接图按相对路径解析
    skills_root = root / SKILLS_DIR
    refs = sorted(skills_root.glob("*/references/*.md"))
    linked = set()
    for md in list(skills_root.glob("*/SKILL.md")) + refs:
        for link in re.findall(r"\]\(([^)#]+\.md)\)", md.read_text(encoding="utf-8")):
            if link.startswith("http"):
                continue
            linked.add((md.parent / link).resolve())
    orphan = [p.name for p in refs if p.resolve() not in linked]
    out.append(("E11", "引用层无孤儿", not orphan,
                "全部被引用" if not orphan else f"没人读 {len(orphan)}：{orphan[:3]}"))

    # E12：引用层禁令句（2026-12-06 清零后按单一基线守；命中就报是哪份）
    ref_total, detail2 = 0, []
    for p in refs:
        body = p.read_text(encoding="utf-8").replace("§口径句", "").replace("§禁止句", "")
        n = len([ln for ln in body.splitlines() if NEG_RE.search(ln)])
        ref_total += n
        if n:
            detail2.append(f"{p.name}+{n}")
    out.append(("E12", "引用层禁令句", ref_total <= NEG_REF_BASELINE,
                f"{ref_total} 句（基线 {NEG_REF_BASELINE}）" + (f"：{'、'.join(detail2[:3])}" if detail2 else "")))

    # E13：预算阈值只住 rigcheck_util.BUDGET_TIERS，技能包内只写档名
    echo = []
    for md in sorted(skills_root.rglob("*.md")):
        for ln in md.read_text(encoding="utf-8").splitlines():
            if "--bones" in ln:          # 命令行示例里的 --bones 150 是用法，不是阈值
                continue
            for pat in BUDGET_ECHO:
                if pat in ln:
                    echo.append(f"{md.name}→{pat}")
    out.append(("E13", "预算阈值单源", not echo,
                "包内无抄写" if not echo else f"抄了 {len(echo)} 处：{echo[:3]}"))

    # E14：多行命令块只住一处（2026-12-06 查出 viewcompare 的 4 行块被抄了 4 份）
    # 判据取「去掉空行与首尾缩进后完全相同」，且正文 ≥2 行——单行调用（shots 等）按用法各写。
    seen: dict[str, list[str]] = {}
    for p in sorted((root / SKILLS_DIR).glob("*/references/*.md")):
        body = p.read_text(encoding="utf-8")
        for m in re.finditer(r"```[a-zA-Z]*\n(.*?)```", body, re.S):
            norm = "\n".join(x.strip() for x in m.group(1).splitlines() if x.strip())
            if norm.count("\n") >= 1:
                seen.setdefault(norm, []).append(f"{p.parent.parent.name}/{p.name}")
    dup = {k: v for k, v in seen.items() if len(set(v)) > 1}
    first = next(iter(dup.values()), [])
    out.append(("E14", "命令块不跨文件抄写", not dup,
                "无重复块" if not dup else f"{len(dup)} 块重复：{first[:2]}"))

    # E15：死路表每条 ≤ DEAD_END_MAX 字（触发器 + 处置 + 指针；证据下沉 docs）
    # 依据：这张表是「进任何阶段都先扫一眼」的，一条 200 字就是一次扫读失败（2026-12-06 压到 666 字 / 7 条）。
    dead = root / SKILLS_DIR / "3d-asset-pipeline" / "references" / "hard-rules.md"
    worst, over, cnt = 0, [], 0
    if dead.exists():
        body = dead.read_text(encoding="utf-8")
        if "## 死路表" in body:
            seg = body.split("## 死路表", 1)[1].split("\n## ", 1)[0]
            cur = None
            for ln in seg.splitlines():
                if ln.startswith("- "):
                    if cur is not None:
                        cnt += 1
                        n = len(cur.replace("\n", ""))
                        worst = max(worst, n)
                        if n > DEAD_END_MAX:
                            over.append(f"{cur[2:14]}…{n}字")
                    cur = ln
                elif cur is not None and ln.strip() and not ln.startswith("#"):
                    cur += "\n" + ln
                elif ln.startswith("#"):
                    if cur is not None:
                        cnt += 1
                        worst = max(worst, len(cur.replace("\n", "")))
                        cur = None
            if cur is not None:
                cnt += 1
                n = len(cur.replace("\n", ""))
                worst = max(worst, n)
                if n > DEAD_END_MAX:
                    over.append(f"{cur[2:14]}…{n}字")
    out.append(("E15", "死路表单条长度", not over,
                f"{cnt} 条，最长 {worst} 字（上限 {DEAD_END_MAX}）" + (f"：{'、'.join(over[:2])}" if over else "")))
    # E16：AGENTS 是每轮都读的红线层，同样按禁令/阈值口径守（2026-12-06 补，此前只扫 skills 目录）
    ag = root / "AGENTS.md"
    ag_body = ag.read_text(encoding="utf-8") if ag.exists() else ""
    ag_neg = len([ln for ln in ag_body.splitlines() if NEG_RE.search(ln)])
    ag_echo = [p for ln in ag_body.splitlines() for p in BUDGET_ECHO if p in ln]
    out.append(("E16", "AGENTS 红线层口径", ag_neg == 0 and not ag_echo,
                f"禁令 {ag_neg} 句、阈值抄写 {len(ag_echo)} 处"
                + (f"：{ag_echo[:2]}" if ag_echo else "")))
    # E17：入口不可达的 .md（写了没人读 = 要么是鸡肋，要么是规则藏在读不到的地方）
    seen_md = _reachable(root)
    orphan_md = []
    for md in sorted(root.rglob("*.md")):
        if ".git" in md.parts:
            continue
        rel = md.resolve().relative_to(root.resolve()).as_posix() if True else ""
        if any(rel.startswith(x) for x in UNREACHABLE_EXEMPT):
            continue
        if md.resolve() not in seen_md:
            orphan_md.append(rel)
    out.append(("E17", "无不可达文档", not orphan_md,
                "全部可达" if not orphan_md else f"{len(orphan_md)} 份没人读：{orphan_md[:3]}"))

    return out



LINK_RE = re.compile(r"\]\(([^)]+?\.md)(?:#[^)]*)?\)|`([^`\s]+?\.md)`")
UNREACHABLE_EXEMPT = ("rigcheck-assets/", "rigcheck-binding/", "rigcheck-dist/")


def _reachable(root: Path) -> set[Path]:
    """从入口（AGENTS / README / 各 SKILL.md）沿 md 链接与反引号路径走一遍，返回可达的 .md。"""
    entries = [root / "AGENTS.md", root / "README.md"] + list((root / SKILLS_DIR).glob("*/SKILL.md"))
    seen: set[Path] = set()
    stack = [e.resolve() for e in entries if e.exists()]
    while stack:
        cur = stack.pop()
        if cur in seen or not cur.exists() or cur.suffix != ".md":
            continue
        seen.add(cur)
        try:
            body = cur.read_text(encoding="utf-8")
        except OSError:
            continue
        for m in LINK_RE.finditer(body):
            tgt = (m.group(1) or m.group(2) or "").strip()
            if not tgt or tgt.startswith("http"):
                continue
            for cand in (cur.parent / tgt, root / tgt):
                try:
                    c = cand.resolve()
                except OSError:
                    continue
                if c.exists() and c.suffix == ".md" and c not in seen:
                    stack.append(c)
    return seen


def check(root: Path = Path(".")) -> list[tuple[str, str, bool, str]]:
    """返回 [(码, 名, 通过?, 说明)]。纯函数式读取，不写盘。"""
    out = []
    agents = root / "AGENTS.md"
    n = len(agents.read_text(encoding="utf-8").splitlines()) if agents.exists() else 10**6
    out.append(("E1", "AGENTS 行数", n <= MAX_AGENTS_LINES, f"{n} 行（上限 {MAX_AGENTS_LINES}）"))

    skill = root / MAIN_SKILL
    text = skill.read_text(encoding="utf-8") if skill.exists() else ""
    out.append(("E2", "主 skill 与事实源声明",
                bool(text) and "三层事实源" in text,
                "存在且声明" if text and "三层事实源" in text else "缺文件或缺声明"))

    missing = []
    for sk in sorted((root / SKILLS_DIR).glob("*/SKILL.md")):
        body = sk.read_text(encoding="utf-8")
        for link in re.findall(r"\]\(([^)#]+\.md)\)", body):
            if link.startswith("http") or "*" in link:
                continue          # 通配链接是叙述用的族指针，不是具体文件
            if not (sk.parent / link).resolve().exists():
                missing.append(f"{sk.parent.name}→{link}")
        if not (sk.parent / "references").is_dir():
            missing.append(f"{sk.parent.name}/references/（目录缺失）")
    # AGENTS 是每轮都读的路由表，指针指空等于把入口指进墙里（2026-12-06 查出 gates.md）
    agents_text = agents.read_text(encoding="utf-8") if agents.exists() else ""
    for link in set(re.findall(r"`([^`]*?/[^`]*?\.md)`", agents_text)):
        if link.startswith("http") or "*" in link:
            continue
        if not (root / link).exists():
            missing.append(f"AGENTS→{link}")
    out.append(("E3", "references 链接闭合", not missing,
                "全部命中" if not missing else f"缺 {len(missing)}：{missing[:3]}"))

    fences = agents.read_text(encoding="utf-8").count("```") // 2 if agents.exists() else 0
    out.append(("E4", "AGENTS 无操作代码块", fences <= 1, f"{fences} 个围栏（上限 1）"))
    out.extend(desc_rows(root))
    return out


def _write_skill(root: Path, name: str, desc: str) -> None:
    d = root / SKILLS_DIR / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {desc}\n---\n", encoding="utf-8")


def _selftest() -> int:
    """证明每个码都会红：每个 E 码一个只触发它的最小装置；出码无红例即失败。"""
    import tempfile

    good = ("本项目生成侧入口：S0 接手 → S1 参考图 → S2 生成 → S3 白模体检 → "
            "S4a 整模 UV / S4b 拆分 → S5 贴图 → S6 入库。")
    bad = "禁止" + "、" * 20 + "x" * 250
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        _write_skill(root, "3d-asset-pipeline", good)
        green = [r[0] for r in desc_rows(root) if not r[2]]
    with tempfile.TemporaryDirectory() as t2:
        root2 = Path(t2)
        _write_skill(root2, "3d-asset-pipeline", bad)
        red = {r[0] for r in desc_rows(root2) if not r[2]}
    with tempfile.TemporaryDirectory() as t3:      # E9：同一句口语挂两张卡
        root3 = Path(t3)
        _write_skill(root3, "3d-asset-pipeline", good + "用户说「走路像僵尸」也从这里进。")
        _write_skill(root3, "rig-binding", "U1 → U2 → U3/U4 → S6。用户说「走路像僵尸」也走这里。")
        red9 = {r[0] for r in desc_rows(root3) if not r[2]}
    with tempfile.TemporaryDirectory() as t4:      # E10：正文写禁令句
        root4 = Path(t4)
        _write_skill(root4, "3d-asset-pipeline", good)
        body = root4 / SKILLS_DIR / "3d-asset-pipeline" / "SKILL.md"
        body.write_text(body.read_text(encoding="utf-8") + "\n禁止焊拓扑。\n", encoding="utf-8")
        red10 = {r[0] for r in desc_rows(root4) if not r[2]}
    with tempfile.TemporaryDirectory() as t5:      # E11 孤儿引用 + E12 引用层禁令
        root5 = Path(t5)
        _write_skill(root5, "3d-asset-pipeline", good)
        refdir = root5 / SKILLS_DIR / "3d-asset-pipeline" / "references"
        refdir.mkdir(parents=True)
        (refdir / "orphan.md").write_text("# 孤儿\n\n禁止焊拓扑。\n", encoding="utf-8")
        red5 = {r[0] for r in desc_rows(root5) if not r[2]}
    with tempfile.TemporaryDirectory() as t6:      # E13：阈值抄进技能包
        root6 = Path(t6)
        _write_skill(root6, "3d-asset-pipeline", good + "面数 PC ≤8 万面。")
        red6 = {r[0] for r in desc_rows(root6) if not r[2]}
    with tempfile.TemporaryDirectory() as t7:      # E12 假红：「不要求」是陈述，不是禁令
        root7 = Path(t7)
        _write_skill(root7, "3d-asset-pipeline", good)
        ref7 = root7 / SKILLS_DIR / "3d-asset-pipeline" / "references"
        ref7.mkdir(parents=True)
        (ref7 / "ok.md").write_text("# 读数\n\nB 拆分不要求 UV 读数。\n", encoding="utf-8")
        body7 = root7 / SKILLS_DIR / "3d-asset-pipeline" / "SKILL.md"
        body7.write_text(body7.read_text(encoding="utf-8") + "\n见 [ok](references/ok.md)。\n", encoding="utf-8")
        red7 = {r[0] for r in desc_rows(root7) if not r[2]}
    with tempfile.TemporaryDirectory() as t8:      # E14：同一段多行命令块抄进两份
        root8 = Path(t8)
        _write_skill(root8, "3d-asset-pipeline", good)
        ref8 = root8 / SKILLS_DIR / "3d-asset-pipeline" / "references"
        ref8.mkdir(parents=True)
        block = "```cmd\npython _rigcheck/run.py shots --glb x.glb\npython _rigcheck/run.py raw x.glb\n```\n"
        (ref8 / "a.md").write_text("# a\n\n" + block, encoding="utf-8")
        (ref8 / "b.md").write_text("# b\n\n" + block, encoding="utf-8")
        body8 = root8 / SKILLS_DIR / "3d-asset-pipeline" / "SKILL.md"
        body8.write_text(body8.read_text(encoding="utf-8") + "\n[a](references/a.md) [b](references/b.md)\n", encoding="utf-8")
        red8 = {r[0] for r in desc_rows(root8) if not r[2]}
    with tempfile.TemporaryDirectory() as t10:     # E15：死路表一条写到 240 字
        rootA = Path(t10)
        _write_skill(rootA, "3d-asset-pipeline", good)
        refA = rootA / SKILLS_DIR / "3d-asset-pipeline" / "references"
        refA.mkdir(parents=True)
        (refA / "hard-rules.md").write_text(
            "# 硬规矩\n\n## 死路表（踩过）\n\n- " + "某条经验" * 60 + "（`docs/1`）。\n\n## 别节\n",
            encoding="utf-8")
        bodyA = rootA / SKILLS_DIR / "3d-asset-pipeline" / "SKILL.md"
        bodyA.write_text(bodyA.read_text(encoding="utf-8") + "\n[hr](references/hard-rules.md)\n", encoding="utf-8")
        redA = {r[0] for r in desc_rows(rootA) if not r[2]}
    with tempfile.TemporaryDirectory() as t11:     # E16：AGENTS 写禁令句
        rootB = Path(t11)
        _write_skill(rootB, "3d-asset-pipeline", good)
        (rootB / "AGENTS.md").write_text("# 红线\n\n1. 禁止焊拓扑。\n", encoding="utf-8")
        redB = {r[0] for r in desc_rows(rootB) if not r[2]}
    with tempfile.TemporaryDirectory() as t12:     # E1：AGENTS 超 70 行
        rootC = Path(t12)
        _write_skill(rootC, "3d-asset-pipeline", good)
        (rootC / "AGENTS.md").write_text("# 红线\n" + "\n".join(f"- 行 {i}" for i in range(80)), encoding="utf-8")
        redC = {r[0] for r in check(rootC) if not r[2]}
    with tempfile.TemporaryDirectory() as t13:     # E2：主 skill 没有「三层事实源」
        rootD = Path(t13)
        _write_skill(rootD, "3d-asset-pipeline", good)
        (rootD / "AGENTS.md").write_text("# 红线\n", encoding="utf-8")
        redD = {r[0] for r in check(rootD) if not r[2]}
    with tempfile.TemporaryDirectory() as t14:     # E3：skill 里的链接指空
        rootE = Path(t14)
        _write_skill(rootE, "3d-asset-pipeline", good)
        (rootE / SKILLS_DIR / "3d-asset-pipeline" / "SKILL.md").write_text(
            "---\nname: 3d-asset-pipeline\ndescription: " + good + "\n---\n\n三层事实源见 [没这份](references/nope.md)。\n",
            encoding="utf-8")
        (rootE / "AGENTS.md").write_text("# 红线\n", encoding="utf-8")
        redE = {r[0] for r in check(rootE) if not r[2]}
    with tempfile.TemporaryDirectory() as t15:     # E4：AGENTS 放了两个操作代码块
        rootF = Path(t15)
        _write_skill(rootF, "3d-asset-pipeline", good)
        (rootF / "AGENTS.md").write_text("# 红线\n\n```\na\n```\n\n```\nb\n```\n", encoding="utf-8")
        redF = {r[0] for r in check(rootF) if not r[2]}

    with tempfile.TemporaryDirectory() as t16:     # E17：docs 里放一份没人链的
        rootG = Path(t16)
        _write_skill(rootG, "3d-asset-pipeline", good)
        (rootG / "AGENTS.md").write_text("# 红线\n", encoding="utf-8")
        (rootG / "docs").mkdir()
        (rootG / "docs" / "orphan.md").write_text("# 没人链我\n", encoding="utf-8")
        redG = {r[0] for r in check(rootG) if not r[2]}
    # 覆盖率：每个出码都必须有自己的红例（没有红例的码等于没有守卫）
    covered = set().union(red, red9, red10, red5, red6, red7, red8, redA, redB, redC, redD, redE, redF, redG)
    codes = {r[0] for r in check(Path("."))}
    uncovered = sorted(codes - covered)

    want = {"E5", "E6", "E7", "E8"}
    ok = (not green and want <= red and "E9" in red9
          and "E10" in red10 and "E11" in red5 and "E12" in red5 and "E13" in red6
          and "E12" not in red7 and "E14" in red8 and "E15" in redA and "E16" in redB
          and {"E1", "E2", "E3", "E4"} <= (redC | redD | redE | redF)
          and "E17" in redG
          and not uncovered)
    print(f"  [{'OK' if ok else 'FAIL'}] selftest：合规描述红码 {green or '无'}；"
          f"违规描述红码 {sorted(red)}；撞车红码 {sorted(red9)}；禁令红码 {sorted(red10)}；"
          f"引用层红码 {sorted(red5)}；阈值红码 {sorted(red6)}；「不要求」豁免红码 {sorted(red7)}；命令块红码 {sorted(red8)}；死路表长度红码 {sorted(redA)}；AGENTS 红码 {sorted(redB)}；"
          f"不可达红码 {sorted(redG)}；覆盖率 {len(codes - set(uncovered))}/{len(codes)} 码有红例"
          + (f"，缺：{uncovered}" if uncovered else ""))
    return 0 if ok else 1


def main() -> int:
    ensure_utf8_stdio()
    if "--selftest" in sys.argv[1:]:
        return _selftest()
    rows = check(Path("."))
    print(f"== 入口收敛守卫 (rev {ENTRY_REV}) ==")
    bad = 0
    for code, name, ok, msg in rows:
        print(f"  [{'OK' if ok else 'FAIL'}] {code} {name}：{msg}")
        bad += 0 if ok else 1
    print(f"  判词: {'ENTRY_OK' if not bad else 'ENTRY_DRIFT'}")
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
