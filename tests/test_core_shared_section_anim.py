# -*- coding: utf-8 -*-
"""section 切面簇与 anim 步态/裁决簇下沉 core 后的单源约束与旧路径转发。"""
import ast
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from core import anim_ik_math, anim_verdict  # noqa: E402
from core import section_compare, section_grid, section_matrix  # noqa: E402
from anim import anim_ik_math as legacy_ik  # noqa: E402
from anim import anim_verdict as legacy_av  # noqa: E402
from section import section_compare as legacy_sc  # noqa: E402
from section import section_grid as legacy_sg  # noqa: E402
from section import section_matrix as legacy_sm  # noqa: E402


def _import_roots(path):
    """按 AST 提取真实 import 的顶层模块名，避免把注释/docstring 误判成依赖。"""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    roots = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.extend(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.append(node.module.split(".")[0])
    return set(roots)


def test_section_modules_single_source_and_legacy_aliases():
    assert Path(section_compare.__file__).resolve() == (HERE / "core" / "section_compare.py").resolve()
    assert Path(section_matrix.__file__).resolve() == (HERE / "core" / "section_matrix.py").resolve()
    assert Path(section_grid.__file__).resolve() == (HERE / "core" / "section_grid.py").resolve()
    assert legacy_sc is section_compare
    assert legacy_sm is section_matrix
    assert legacy_sg is section_grid
    assert legacy_sc.main is section_compare.main
    assert legacy_sm.main is section_matrix.main
    for name in ("section_compare", "section_matrix", "section_grid"):
        roots = _import_roots(HERE / "core" / f"{name}.py")
        assert not ({"section", "tools"} & roots), roots
    gate = (HERE / "bind" / "bind_gate.py").read_text(encoding="utf-8")
    assert "from core import section_compare as _sc" in gate
    assert "from core import section_matrix as _sm" in gate


def test_anim_modules_single_source_and_legacy_aliases():
    assert (HERE / "core" / "anim_clip_suite.py").is_file()
    assert Path(anim_ik_math.__file__).resolve() == (HERE / "core" / "anim_ik_math.py").resolve()
    assert Path(anim_verdict.__file__).resolve() == (HERE / "core" / "anim_verdict.py").resolve()
    assert legacy_ik is anim_ik_math
    assert legacy_av is anim_verdict
    for name in ("anim_clip_suite", "anim_ik_math", "anim_verdict"):
        roots = _import_roots(HERE / "core" / f"{name}.py")
        assert not ({"anim", "tools"} & roots), roots
    pose = (HERE / "pose" / "pose_foot_roll_probe.py").read_text(encoding="utf-8")
    assert "from core import anim_clip_suite as m" in pose
    shim = (HERE / "anim" / "anim_clip_suite.py").read_text(encoding="utf-8")
    assert "from core.anim_clip_suite import main" in shim
    # 纯数学/裁决模块不依赖 bpy，core 导入即可调用
    assert anim_ik_math.solve_knee and anim_verdict.decide
