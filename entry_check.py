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

输出一行一判据，便于挂 CI。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

ENTRY_REV = 1
MAX_AGENTS_LINES = 70
SKILLS_DIR = Path(".agents/skills")
MAIN_SKILL = SKILLS_DIR / "3d-asset-pipeline" / "SKILL.md"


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
    out.append(("E3", "references 链接闭合", not missing,
                "全部命中" if not missing else f"缺 {len(missing)}：{missing[:3]}"))

    fences = agents.read_text(encoding="utf-8").count("```") // 2 if agents.exists() else 0
    out.append(("E4", "AGENTS 无操作代码块", fences <= 1, f"{fences} 个围栏（上限 1）"))
    return out


def main() -> int:
    ensure_utf8_stdio()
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
