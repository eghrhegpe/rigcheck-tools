# -*- coding: utf-8 -*-
"""part_roles / part_features 下沉 core 后的单源约束与旧路径转发。"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from core import part_features, part_roles  # noqa: E402
from tools.part import part_features as legacy_pf  # noqa: E402
from tools.part import part_roles as legacy_pr  # noqa: E402


def test_part_roles_single_implementation_and_core_dependencies():
    assert Path(part_roles.__file__).resolve() == (HERE / "core" / "part_roles.py").resolve()
    assert legacy_pr is part_roles
    src = (HERE / "core" / "part_roles.py").read_text(encoding="utf-8")
    assert "from tools." not in src
    assert "from core.rig_bind_semantics import legacy_family as family" in src


def test_part_features_single_implementation_and_legacy_forwarder():
    assert Path(part_features.__file__).resolve() == (HERE / "core" / "part_features.py").resolve()
    assert legacy_pf is part_features
    assert legacy_pf.main is part_features.main
    src = (HERE / "core" / "part_features.py").read_text(encoding="utf-8")
    assert "from tools." not in src
    assert "from core import part_roles as pr" in src
