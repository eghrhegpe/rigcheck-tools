# -*- coding: utf-8 -*-
"""shot_root / shot_audit 下沉 core 后的单源约束与旧路径转发。"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import shot  # noqa: E402
from core import shot_audit, shot_root  # noqa: E402
from shot import shot_audit as legacy_audit  # noqa: E402
from tools.viewer import shot_root as legacy_root  # noqa: E402


def test_shot_audit_single_implementation_and_legacy_forwarder():
    assert Path(shot_audit.__file__).resolve() == (HERE / "core" / "shot_audit.py").resolve()
    assert legacy_audit.main is shot_audit.main
    assert legacy_audit.audit is shot_audit.audit
    src = (HERE / "shot" / "shot_audit.py").read_text(encoding="utf-8")
    assert "唯一实现在 core/shot_audit.py" in src
    assert "def audit(" not in src


def test_shot_root_single_implementation_and_legacy_forwarder():
    assert Path(shot_root.__file__).resolve() == (HERE / "core" / "shot_root.py").resolve()
    assert legacy_root.build_parser is shot_root.build_parser
    assert legacy_root.record_hit is shot_root.record_hit
    assert shot.record_hit is shot_root.record_hit
    src = (HERE / "tools" / "viewer" / "shot_root.py").read_text(encoding="utf-8")
    assert "唯一实现在 core/shot_root.py" in src
    assert "def build_parser(" not in src
    csrc = (HERE / "core" / "shot_root.py").read_text(encoding="utf-8")
    assert "from shot import shot_audit" not in csrc
    assert "from core import shot_audit" in csrc
