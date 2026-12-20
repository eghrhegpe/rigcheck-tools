# -*- coding: utf-8 -*-
"""渲染口径/图像判据下沉 core 后的单源约束：旧路径只转发，不再复制实现。"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from core import img_probe, render_common  # noqa: E402
from diagnostics.probes import img_probe as img_probe_legacy  # noqa: E402
from tools.viewer import render_common as render_common_legacy  # noqa: E402
import toollint  # noqa: E402


def test_render_common_single_implementation_and_legacy_forwarder():
    assert Path(render_common.__file__).resolve() == (HERE / "core" / "render_common.py").resolve()
    assert render_common.create_ortho_cam is render_common_legacy.create_ortho_cam
    assert render_common.render_to is render_common_legacy.render_to
    assert render_common.stretch_cmap is render_common_legacy.stretch_cmap
    src = (HERE / "tools" / "viewer" / "render_common.py").read_text(encoding="utf-8")
    assert "def setup_gray_workbench(" not in src
    assert "唯一实现在 core/render_common.py" in src
    assert toollint.check_render_common_mirror(HERE) == []


def test_shotlib_single_implementation_and_legacy_forwarder():
    from core import shotlib
    from tools.viewer import shotlib as legacy
    assert Path(shotlib.__file__).resolve() == (HERE / "core" / "shotlib.py").resolve()
    for name in ("ortho_setup", "shot", "views", "render", "annotate_cells", "framed"):
        assert getattr(shotlib, name) is getattr(legacy, name)
    assert legacy._FONT_CANDIDATES == shotlib._FONT_CANDIDATES
    src = (HERE / "tools" / "viewer" / "shotlib.py").read_text(encoding="utf-8")
    assert "唯一实现在 core/shotlib.py" in src
    assert "def annotate_cells(" not in src


def test_img_probe_single_implementation_and_legacy_forwarder():
    assert Path(img_probe.__file__).resolve() == (HERE / "core" / "img_probe.py").resolve()
    for name in ("coverage", "foreground_mask", "framed", "assert_framed",
                 "blank_cover", "assert_not_blank", "assert_sequence_samples"):
        assert getattr(img_probe, name) is getattr(img_probe_legacy, name)
    src = (HERE / "diagnostics" / "probes" / "img_probe.py").read_text(encoding="utf-8")
    assert "def coverage(" not in src
