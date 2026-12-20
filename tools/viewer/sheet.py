# -*- coding: utf-8 -*-
"""tools/viewer/sheet.py — 兼容转发：唯一实现在 core/sheet.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)), _rc_ROOT):
    if _rc_p in _rc_sys.path:
        _rc_sys.path.remove(_rc_p)
    _rc_sys.path.insert(0, _rc_p)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from core.sheet import (  # noqa: F401  兼容转发（旧路径）
    append_jsonl,
    read_json,
    REPO_ROOT,
    sha256_of,
    Image,
    ImageDraw,
    ImageFont,
    CJK_FONT_CANDIDATES,
    FONT_CANDIDATES,
    BG,
    CAP_BG,
    FG,
    SUB,
    MISS,
    FAILC,
    OKC,
    P_BG,
    P_FG,
    P_DIM,
    P_ACC,
    P_TITLE_H,
    P_LABEL_SIZE,
    P_SUB_SIZE,
    P_CARD_TITLE,
    P_CARD_LINE,
    P_FOOTER,
    P_FOOTER_H,
    INFO_BG,
    INFO_LINE,
    INFO_TITLE,
    CURVE,
    VIEW_PAIRS,
    VISUAL_ORDER,
    font,
    fit_text,
    dashed,
    layout_grid,
    tile_caption,
    diagnostic_order,
    tile_top_label,
    _meta_lines,
    draw_info,
    draw_guides,
    render_index,
    draw_panels,
    MODES,
    _record_use,
    main,
)

if __name__ == "__main__":
    import runpy
    runpy.run_path(str(TOOL_REPO_ROOT / "core" / "sheet.py"), run_name="__main__")
