"""docs_lint.py — 文档层一致性 lint：引用悬空 / README 收录缺失 / 分发表指向不存在

    python _rigcheck\\run.py docslint .

为什么存在：docs 是这个仓库的记忆，而记忆的第一杀手是「指着一个不存在的东西说得斩钉截铁」。
`status` 的 scan_md_pointers 已经管资产路径（X/绑定成品/y.glb 这类），这里补它不管的三层：
① docs 内部互引的文件名（`602`、`200-ch_...md`）指到的文档必须存在；
② README 全量清单 ↔ docs/*.md 双向收录（新文档忘挂索引=写给自己看的）；
③ run.py STAGE_DOCS 阶段分发表 + brief「该读」指向的文档必须存在——分发列表是手维护的，
   文件改名/重号后它会静默指向空气。
只查「指到的东西存不存在」，不判内容对错（内容裁决是 106 那次「v7 全部对」教训，机器替不了）。
"""
import re
from pathlib import Path

# 引用形态两种：反引号里的编号/文件名（`602`、`105-defect_viewer_2026-11-28.md`），
# 以及不带反引号的完整文件名。裸数字（表格里的 3,493、正文「105 个」）不算引用——
# lint 的信任比覆盖重要：宁可漏几条马虎引用，不产假阳性。
RE_REF_BT = re.compile(r"`(\d{3}(?:-[\w\-]+)?(?:\.md)?)`")
RE_REF_FILE = re.compile(r"(?<![\w\-/.])(\d{3}-[A-Za-z0-9_][\w\-]*\.md)(?![\w\-])")
RE_DOCS_PATH = re.compile(r"docs[\\/]([\w\-./]+\.md)")
RE_SCRIPT = re.compile(r"_rigcheck[\\/]([\w\-]+\.py)")
RE_STAGETOK = re.compile(r"^\d{3}(-[\w\-]+)?$")   # 分发表 token 合法形态（小节号 2.2 之类不算）


def _doc_index(docs: Path) -> dict:
    """编号 / stem / 完整文件名 → 文件名。"""
    idx = {}
    for p in sorted(docs.glob("*.md")):
        m = re.match(r"^(\d{3})-", p.name)
        if m:
            idx.setdefault(m.group(1), p.name)
        idx[p.stem] = p.name
        idx[p.name] = p.name
    return idx


def _resolve(token: str, idx: dict) -> str | None:
    t = token.strip().removesuffix(".md")
    if t in idx:
        return idx[t]
    # "003-S1" 这类「编号-节名」写法回落到编号本身（人写的是 doc 003 的 S1 节）
    if re.match(r"^\d{3}-", t):
        return idx.get(t[:3])
    return None


def lint(root: Path):
    root = Path(root).resolve()
    docs = root / "docs"
    readme = docs / "README.md"
    problems, infos = [], []

    if not readme.exists():
        return ["docs/README.md 不存在——索引没了"], []
    idx = _doc_index(docs)
    readme_text = readme.read_text(encoding="utf-8")

    # ① README 全量清单 ↔ docs/*.md 双向收录
    for p in sorted(docs.glob("*.md")):
        if p.name != "README.md" and p.name not in readme_text:
            problems.append(f"docs/{p.name} 未收录进 docs/README.md 全量清单")
    for m in re.finditer(r"`(\d{3}-[\w\-.]+?\.md)`", readme_text):
        if not (docs / m.group(1)).exists():
            problems.append(f"README 清单指向不存在的 docs/{m.group(1)}")

    # ② docs 内部互引（docs/*.md + AGENTS.md）
    targets = sorted(docs.glob("*.md")) + ([root / "AGENTS.md"] if (root / "AGENTS.md").exists() else [])
    for md in targets:
        text = md.read_text(encoding="utf-8", errors="ignore")
        refs = [m.group(1) for m in RE_REF_BT.finditer(text)]
        refs += [m.group(1) for m in RE_REF_FILE.finditer(text)]
        for tok in refs:
            if _resolve(tok, idx) is None:
                problems.append(f"{md.relative_to(root).as_posix()}：引用 `{tok}` 没有对应文档")
        for m in RE_DOCS_PATH.finditer(text):
            if not (docs / m.group(1)).exists():
                problems.append(f"{md.relative_to(root).as_posix()}：引用 docs/{m.group(1)} 不存在")
        for m in RE_SCRIPT.finditer(text):
            if not (root / "_rigcheck" / m.group(1)).exists():
                problems.append(f"{md.relative_to(root).as_posix()}：引用 _rigcheck/{m.group(1)} 不存在")

    # ③ STAGE_DOCS 阶段分发表 → 文档存在性（brief「该读」的数据源，手维护最易漂移）
    import run
    for stage, entries in getattr(run, "STAGE_DOCS", {}).items():
        for entry in entries:
            for tok in entry.split("/"):
                tok = re.sub(r"[（(].*?[)）]|§.*$", "", tok).strip()
                if tok and RE_STAGETOK.match(tok) and _resolve(tok, idx) is None:
                    problems.append(f"run.py STAGE_DOCS S{stage} 指向 `{tok}` 没有对应文档")

    # ④ README 表格结构完整性（2026-11-29 加：收录检查的假阴性补丁）
    # 起因：`p.name in readme_text` 只查「出现过」，文档名被接到 bullet 末尾、
    # 两行挤成一行、整块掉进「收录规则」章节，全都照样通过 → 报 0 问题。
    # 三条低误报检测：单元格数漂移 / 正文行尾拼接表格行 / 表格行跑出清单章节。
    def _cells(line: str) -> int:
        # 反引号内的 `|`（如 `x.obj|x.glb`）不是分隔符，先剥掉再数。
        return re.sub(r"`[^`]*`", "", line).count("|")

    section, in_table, header_cols, tbl_start = "", False, 0, 0
    for i, line in enumerate(readme_text.splitlines(), 1):
        if line.startswith("## "):
            section = line[3:].strip()
            in_table = False
            continue
        # ④-a 正文/列表行尾巴接上表格行：`。| `xxx.md` | ...`（117 那次就是这个形态）
        if not line.startswith("|") and re.search(r"。\|\s*`\d{3}-", line):
            problems.append(f"docs/README.md:{i} 表格行被接到正文末尾（应独占一行）")
        if line.startswith("|"):
            n = _cells(line)
            if not in_table:
                in_table, header_cols, tbl_start = True, n, i
            elif n != header_cols:
                problems.append(
                    f"docs/README.md:{i} 表格列数 {n}≠表头 {header_cols}（块起 L{tbl_start}，疑似两行合并或缺列）")
            if section != "全量清单":
                problems.append(f"docs/README.md:{i} 表格行出现在「{section}」章节（应只在「全量清单」）")
        else:
            in_table = False

    # ⑤ 编号规范（提醒，不算问题）
    for p in sorted(docs.glob("*.md")):
        if p.name != "README.md" and not re.match(r"^\d{3}-", p.name):
            infos.append(f"docs/{p.name} 无三位编号前缀（收录规则见 docs/README.md 末节）")

    # ⑥ 清单条目链接形态（2026-11-29 加）：反引号文件名在 GitHub 上是灰底代码、点不动，
    #    本地看「收录了」、网页上看就是满屏断链。全量清单首列必须是 [x.md](x.md) 链接。
    #    只查「首列恰好是一个存在的 `NNN-*.md`」的行，bullet/目录行（vrm-tutorial/）不误报。
    section = ""
    for i, line in enumerate(readme_text.splitlines(), 1):
        if line.startswith("## "):
            section = line[3:].strip()
            continue
        if section != "全量清单" or not line.startswith("|"):
            continue
        m = re.match(r"^\|\s*`(\d{3}-[\w.\-]+\.md)`\s*\|", line)
        if m and (docs / m.group(1)).exists():
            problems.append(f"docs/README.md:{i} 清单条目 `{m.group(1)}` 是裸文件名"
                            f"（GitHub 渲染成代码文本点不动）→ run.py docslint --fix 一键链接化")

    return problems, infos


RE_TABLE_DOC = re.compile(r"^\|\s*`(\d{3}-[\w.\-]+\.md)`\s*\|")


def fix_links(docs_dir: Path) -> int:
    """把「全量清单」表格首列的裸 `NNN-xxx.md` 转成 [name](name) 真链接（就地改 docs/README.md）。

    只动全量清单章节、只动首列恰好是一个存在文件的行；已是链接的行（701）原样跳过。
    返回改动行数。
    """
    readme = docs_dir / "README.md"
    lines = readme.read_text(encoding="utf-8").splitlines(keepends=True)
    section, changed = "", 0
    for i, line in enumerate(lines):
        if line.startswith("## "):
            section = line[3:].strip()
            continue
        if section != "全量清单" or not line.startswith("|"):
            continue
        m = RE_TABLE_DOC.match(line)
        if m and (docs_dir / m.group(1)).exists():
            name = m.group(1)
            lines[i] = line[:m.start(1) - 1] + f"[`{name}`]({name})" + line[m.end(1) + 1:]
            changed += 1
    if changed:
        readme.write_text("".join(lines), encoding="utf-8")
    return changed


def main(argv=None) -> int:
    import sys
    root = Path(argv[0] if argv else ".")
    problems, infos = lint(root)
    for p in problems:
        print("× " + p)
    for i in infos:
        print("· " + i)
    print(f"\ndocs-lint：{len(problems)} 个问题 / {len(infos)} 条提醒")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
