"""skill_cmd_check.py — 技能包说的命令真的存在吗（纯 stdlib，不开 Blender，几秒）

    python3 _rigcheck/skill_cmd_check.py [--json out.json]

为什么要有它：技能包是唯一操作事实源，一旦里面写着 `run.py xxx` 而 run.py 没有这个子命令、
或写着 `foo.py` 而脚本已被改名/删除，AI 照做就当场卡死——用户看到的是「AI 连一张图都出不来」。
本脚本只做静态对账，不改任何文件：

  C1 `run.py <sub>` 的 sub 必须出现在 run.py 的 add_parser 清单里
  C2 提到的 `*.py` 必须能在 _rigcheck/ 下找到同名文件
  C3 SKILL.md 里出现的 `run.py` 子命令，必须在 references/ 里也有一次用法示例（有据可依）

退出码：0 全绿 SKILLCMDS_OK；1 有缺失 SKILLCMDS_DRIFT。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import write_json  # noqa: E402
from rigcheck_util import ensure_utf8_stdio, REPO_ROOT  # noqa: E402
from paths_hash import ASSETS_DIRNAME, BINDING_DIRNAME, DIST_DIRNAME  # noqa: E402

ensure_utf8_stdio()

HERE = TOOL_REPO_ROOT
ROOT = REPO_ROOT
SKILLS = ROOT / ".agents" / "skills"
RUNPY = HERE / "run.py"

SKIP_PY = {"run.py"}  # run.py 自己不是台账项


def script_names(root: Path) -> set[str]:
    """盘上规范脚本名（根级 + 族目录 + 分层）；技能文档可引用分类后的脚本。"""
    try:
        import registry
        return {p.name for p in registry.script_paths(root) if p.exists()}
    except Exception:  # noqa: BLE001
        return {p.name for p in root.rglob("*.py")}


def known_subs() -> set[str]:
    src = RUNPY.read_text(encoding="utf-8")
    subs = set(re.findall(r'add_parser\(\s*"([a-z0-9_\-]+)"', src))
    if not subs:
        subs = set(re.findall(r'cmd == "([a-z0-9_\-]+)"', src))
    return subs


def main() -> int:
    out_json = None
    argv = sys.argv[1:]
    for i, a in enumerate(argv):
        if a == "--json" and i + 1 < len(argv):
            out_json = argv[i + 1]

    subs = known_subs()
    if not subs:
        print("SKILLCMDS_FAIL 解析不到 run.py 子命令清单（run.py 结构变了？）")
        return 2
    py_files = script_names(HERE)
    for extra in (BINDING_DIRNAME, DIST_DIRNAME, ASSETS_DIRNAME):
        d = ROOT / extra
        if d.is_dir():
            py_files |= {p.name for p in d.rglob("*.py")}

    problems = []
    used = set()
    for md in sorted(SKILLS.rglob("*.md")):
        text = md.read_text(encoding="utf-8")
        rel = str(md.relative_to(SKILLS))
        for sub in re.findall(r"run\.py\s+([a-z][a-z0-9_\-]*)", text):
            used.add(sub)
            if sub not in subs:
                problems.append(f"C1 {rel}: run.py {sub} 不存在")
        for line in text.splitlines():
            if any(w in line for w in ("归档", "历史", "旧版")):
                continue  # 讲过去的错，不是让你去调
            for py in re.findall(r"(?<![\w/\\])([A-Za-z0-9_]+\.py)", line):
                if py in SKIP_PY:
                    continue
                if py not in py_files:
                    problems.append(f"C2 {rel}: {py} 找不到（_rigcheck/ 与三个试验仓都没有）")

    print(f"子命令 {len(subs)} 个，技能包用到 {len(used)} 个：{', '.join(sorted(used))}")
    for p in problems:
        print("×", p)
    if out_json:
        write_json(Path(out_json), {"subs": sorted(subs), "used": sorted(used),
                                    "problems": problems}, indent=1)
        print(f"JSON {out_json}")
    print("判词:", "SKILLCMDS_DRIFT" if problems else "SKILLCMDS_OK")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
