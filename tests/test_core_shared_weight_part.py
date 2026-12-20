# -*- coding: utf-8 -*-
"""weight_wnorm / weight_densify_core / zone_split 下沉 core 后的单源与兼容转发约束。"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from core import weight_densify_core, weight_wnorm  # noqa: E402
from tools.weight import weight_densify_core as densify_legacy  # noqa: E402
from tools.weight import weight_wnorm as wnorm_legacy  # noqa: E402


def test_weight_wnorm_single_implementation_and_legacy_forwarder():
    assert Path(weight_wnorm.__file__).resolve() == (HERE / "core" / "weight_wnorm.py").resolve()
    for name in ("check", "normalize", "enforce"):
        assert getattr(weight_wnorm, name) is getattr(wnorm_legacy, name)
    assert "def normalize(" not in (HERE / "tools" / "weight" / "weight_wnorm.py").read_text(encoding="utf-8")


def test_weight_densify_core_single_implementation_and_legacy_forwarder():
    assert Path(weight_densify_core.__file__).resolve() == (HERE / "core" / "weight_densify_core.py").resolve()
    for name in ("resolve_groups", "weight_vector", "pick_ratio_edges", "pick_l1_edges", "subdivide"):
        assert getattr(weight_densify_core, name) is getattr(densify_legacy, name)
    assert "def resolve_groups(" not in (HERE / "tools" / "weight" / "weight_densify_core.py").read_text(encoding="utf-8")
