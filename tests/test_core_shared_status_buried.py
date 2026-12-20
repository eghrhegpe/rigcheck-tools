# -*- coding: utf-8 -*-
"""status_scan / guard / buried_sheet 下沉 core 后的单源、兼容转发与领域方向约束。"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from core import buried_sheet, guard, status_scan  # noqa: E402
from infrastructure.lint import guard as legacy_guard  # noqa: E402
from infrastructure.registry import status_scan as legacy_status  # noqa: E402


def test_status_and_guard_alias_core():
    assert Path(status_scan.__file__).resolve() == (HERE / "core" / "status_scan.py").resolve()
    assert Path(guard.__file__).resolve() == (HERE / "core" / "guard.py").resolve()
    assert legacy_status is status_scan
    assert legacy_guard is guard
    for name in ("status_scan", "guard", "buried_sheet"):
        src = (HERE / "core" / f"{name}.py").read_text(encoding="utf-8")
        assert "from infrastructure" not in src
        assert "from tools." not in src


def test_variant_and_true_depth_use_core_direction():
    vs = (HERE / "variant" / "variant_scan.py").read_text(encoding="utf-8")
    vsel = (HERE / "variant" / "variant_select.py").read_text(encoding="utf-8")
    assert "infrastructure.registry.status_scan" not in vs
    assert "infrastructure.registry.status_scan" not in vsel
    assert "from core import status_scan" in vs
    assert "from core import status_scan" in vsel and "scan_tree" in vsel
    td = (HERE / "mesh" / "mesh_selfint_true_depth.py").read_text(encoding="utf-8")
    assert "from tools.gate.g1gate" not in td
    assert "from core.buried_sheet import _shell_boundary_band" in td
    assert "from core.buried_sheet import _mesh_parts, buried_sheet_rows" in td


def test_buried_helpers_single_source_reexported_by_g1gate():
    import numpy as np
    assert callable(buried_sheet.buried_sheet_rows)
    assert callable(buried_sheet._part_tris)
    assert buried_sheet.BURIED_MAX_SAMPLES > 0
    export = (HERE / "tools" / "gate" / "g1gate.py").read_text(encoding="utf-8")
    assert "from core.buried_sheet import (" in export
    assert "def buried_sheet_rows(" not in export
    tri = np.array([[[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]]])
    centers, weights, total = buried_sheet._buried_sheet_samples(tri)
    assert len(centers) > 0 and total > 0 and abs(float(weights.sum()) - total) < 1e-9
