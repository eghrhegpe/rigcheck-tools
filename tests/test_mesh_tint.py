"""test_mesh_tint.py — 顶点色公共件的纯函数判据（裸 python）

    python3 _rigcheck/test_mesh_tint.py

钉住：sRGB→线性不能反、越界要夹住、_rgba 补 alpha、4 通道直通。
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
from mesh.mesh_tint import srgb_to_linear, _rgba  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


def main() -> int:
    ensure_utf8_stdio()
    bad = 0

    def check(name, cond):
        nonlocal bad
        if cond:
            print(f"  [OK] {name}")
        else:
            bad += 1
            print(f"  [FAIL] {name}")

    check("0→0", abs(float(srgb_to_linear(0.0)) - 0.0) < 1e-9)
    check("1→1", abs(float(srgb_to_linear(1.0)) - 1.0) < 1e-6)
    check("0.5 变暗", float(srgb_to_linear(0.5)) < 0.5)          # 线性值小于 sRGB
    check("单调", float(srgb_to_linear(0.7)) > float(srgb_to_linear(0.5)))
    check("夹住越界", np.allclose(srgb_to_linear([-1.0, 2.0]), [0.0, 1.0], atol=1e-6))
    rgba = _rgba([[0.5, 0.5, 0.5]])
    check("补 alpha", rgba.shape == (1, 4) and abs(rgba[0, 3] - 1.0) < 1e-6)
    check("4 通道直通", _rgba([[0.2, 0.3, 0.4, 0.5]]).shape == (1, 4))

    print(f"判词: {'MESHTINT_FAIL' if bad else 'MESHTINT_OK'} ({7 - bad}/7)")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
