# -*- coding: utf-8 -*-
"""tools/viewer/render_common.py — 兼容转发：唯一实现在 core/render_common.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
if _rc_ROOT not in _rc_sys.path:
    _rc_sys.path.insert(0, _rc_ROOT)

from core.render_common import *  # noqa: F401,F403
from core.render_common import (  # noqa: F401
    _asset_of,
    _envf,
    _read_rgba,
    composite_over,
    create_ortho_cam,
    load_plane,
    relink_missing_images,
    render_to,
    setup_gray_workbench,
    setup_mat_workbench,
    setup_section_workbench,
    setup_tex_eevee,
    stretch_cmap,
)
