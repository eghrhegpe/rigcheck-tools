# -*- coding: utf-8 -*-
"""weight 绑定簇下沉 core 后的单源约束与旧路径转发。"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from core import (weight_breadth_manifest, weight_misbind_audit,  # noqa: E402
                  weight_rebind, weight_shell_envelope)
from tools.weight import (weight_breadth_manifest as legacy_bm,  # noqa: E402
                          weight_misbind_audit as legacy_mb,
                          weight_rebind as legacy_wr,
                          weight_shell_envelope as legacy_se)


def test_weight_modules_single_implementation_and_legacy_alias():
    assert Path(weight_rebind.__file__).resolve() == (HERE / "core" / "weight_rebind.py").resolve()
    assert Path(weight_misbind_audit.__file__).resolve() == (HERE / "core" / "weight_misbind_audit.py").resolve()
    assert Path(weight_breadth_manifest.__file__).resolve() == (HERE / "core" / "weight_breadth_manifest.py").resolve()
    assert Path(weight_shell_envelope.__file__).resolve() == (HERE / "core" / "weight_shell_envelope.py").resolve()
    assert legacy_wr is weight_rebind
    assert legacy_mb is weight_misbind_audit
    assert legacy_bm is weight_breadth_manifest
    assert legacy_se is weight_shell_envelope
    assert legacy_wr.main is weight_rebind.main
    assert legacy_mb.main is weight_misbind_audit.main


def test_weight_core_modules_have_no_tools_dependency():
    for name in ("weight_rebind", "weight_misbind_audit",
                 "weight_breadth_manifest", "weight_shell_envelope"):
        src = (HERE / "core" / f"{name}.py").read_text(encoding="utf-8")
        assert "from tools." not in src
        assert "import tools." not in src
