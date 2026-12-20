# -*- coding: utf-8 -*-
"""arm 拆分规范守卫：标准文档存在、共享库保持纯逻辑、不被登记为脚本族。"""
import ast
import os
import sys
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

ROOT = Path(HERE)
ARM_DIR = ROOT / "core" / "arm"


def t_standard_doc_and_core_pointer():
    std = ARM_DIR / "STANDARD.md"
    assert std.is_file(), "core/arm/STANDARD.md 必须存在"
    text = std.read_text(encoding="utf-8")
    for sec in ("什么进", "留在原位", "归属表", "命名与代码规范", "测试规范", "拆除流程", "验证"):
        assert sec in text, "拆分规范缺少章节：" + sec
    core_std = (ROOT / "core" / "STANDARD.md").read_text(encoding="utf-8")
    assert "core/arm/STANDARD.md" in core_std, "core/STANDARD.md 需指向 arm 子规范"


def t_pure_modules_import_only_stdlib_numpy_or_core_arm():
    banned = {"bpy", "bmesh", "mathutils", "PIL", "matplotlib",
              "hand", "parts", "bind", "tools", "infrastructure", "diagnostics",
              "workflows", "pose", "scripts"}
    mods = sorted(p for p in ARM_DIR.glob("*.py") if p.name != "__init__.py")
    assert len(mods) >= 6, [p.name for p in mods]
    for p in mods:
        tree = ast.parse(p.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module.split(".")[0]]
            bad = [n for n in names if n in banned]
            assert not bad, "%s 第 %d 行 import 越界：%s" % (p.name, getattr(node, "lineno", 0), bad)


def t_shared_lib_not_a_script_family():
    # 命名约定：core/arm 下不得出现 arm_*.py（否则会被当成 canonical 脚本族）
    assert not list(ARM_DIR.glob("arm_*.py")), "core/arm 内不要加 arm_ 前缀文件名"
    import registry
    paths = [p.as_posix() for p in registry.script_paths(ROOT)]
    assert not [p for p in paths if p.startswith("core/arm/")], "core/arm 不应进入 script_paths/TOOL_CATALOG"


def t_all_arm_modules_have_tests():
    test_text = "\n".join(p.read_text(encoding="utf-8") for p in sorted((ROOT / "tests").glob("test_arm_*.py")))
    for p in ARM_DIR.glob("*.py"):
        if p.name in ("__init__.py", "__main__.py"):
            continue
        stem = p.stem  # weight_core / profile_core / torso_rules ...
        assert ("core.arm import %s" % stem) in test_text, "缺少对 core.arm.%s 的单测引用" % stem


from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402


def main():
    return testkit.sweep(globals())


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))