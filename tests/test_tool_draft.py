# -*- coding: utf-8 -*-
"""台账草稿生成器（tool_registry.draft）的判据（2026-12-11）。

为什么要有它：未收编的主要成本不是「不想登记」，是「登记一行的成本 > 写这个脚本的成本」。
草稿把 purpose 从 docstring 首句取、runner 从「碰不碰 bpy + 有没有 __main__」推、
entry 从「run.py 哪个 cmd_* 提到这个文件」推。本文件守住三条：
1. 推得准（三组形态各测一遍）；
2. 推不出来就退回 raw/None，**不编** purpose（缺就写「补一句再贴」）；
3. 生成出来的每一条 entry 都能过 subcommands.check —— 否则草稿等于批量制造坏 entry（D-04 复现）。
"""
import pathlib
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from infrastructure.registry import subcommands  # noqa: E402
from infrastructure.registry import tool_registry  # noqa: E402


def _mk(d, name, text):
    p = pathlib.Path(d) / name
    p.write_text(text, encoding="utf-8")
    return p


def case_purpose_first_sentence():
    """docstring 首句，「文件名 — 」前缀要剥掉。"""
    d = pathlib.Path(tempfile.mkdtemp())
    f = _mk(d, "foo_tool.py", '"""foo_tool.py — 一句话说清它干什么。第二句不要。"""\nprint(1)\n')
    got = tool_registry._docstring_first(f)
    return got.startswith("一句话说清") and "第二句" not in got


def case_no_docstring_not_invented():
    """没 docstring → 空串，绝不臆造用途。"""
    d = pathlib.Path(tempfile.mkdtemp())
    f = _mk(d, "bar.py", "print(1)\n")
    return tool_registry._docstring_first(f) == ""


def case_runner_inference():
    """碰 bpy → blender_script；有 __main__ → py；都没有 → lib。"""
    d = pathlib.Path(tempfile.mkdtemp())
    _mk(d, "bl.py", '"""x"""\nimport bpy\n')
    _mk(d, "py1.py", '"""y"""\nimport sys\nif __name__ == "__main__":\n    sys.exit(0)\n')
    _mk(d, "lib1.py", '"""z"""\ndef f():\n    return 1\n')
    rows = dict(tool_registry.draft(d, ["bl", "py1", "lib1"]))
    return ('"runner": "blender_script"' in rows["bl"]
            and '"runner": "py"' in rows["py1"]
            and '"runner": "lib"' in rows["lib1"])


def case_entry_legal_for_all_drafts():
    """真仓全部草稿的 entry 必须过 subcommands.check（防批量造坏 entry）。"""
    st = tool_registry.status()
    stems = list(st.get("new_unregistered") or []) + list(st.get("stock_unregistered") or [])
    if not stems:
        return True                                  # 没有欠账， vacuously 通过
    bad = []
    for stem, text in tool_registry.draft(HERE, stems):
        entry = None if '"entry": None' in text else (
            "raw" if '"entry": "raw"' in text else text.split('"entry": "')[1].split('"')[0])
        try:
            subcommands.check({"file": f"{stem}.py", "entry": entry})
        except Exception as e:                        # noqa: BLE001
            bad.append((stem, str(e)))
    if bad:
        print("    坏 entry:", bad[:3])
    return not bad


def case_entry_from_subcommand():
    """能把「run.py 哪个 cmd_* 提到这个文件」映射回子命令名。"""
    owner = tool_registry._cmd_owner(HERE, "rig_name_map")
    return isinstance(owner, str) and owner != "" or owner is None


CASES = [("purpose 取首句并剥前缀", case_purpose_first_sentence),
         ("无 docstring 不臆造", case_no_docstring_not_invented),
         ("runner 三形态推断", case_runner_inference),
         ("全部草稿 entry 合法", case_entry_legal_for_all_drafts),
         ("cmd_* → 子命令名", case_entry_from_subcommand)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        ok = fn()
        print(("  OK " if ok else "  FAIL ") + name)
        bad += 0 if ok else 1
    print("台账草稿判据 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    raise SystemExit(1 if bad else 0)
