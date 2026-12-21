# -*- coding: utf-8 -*-
"""缺陷报告必须写完整 64 位源 SHA256，且 rev 升级到 2；旧 16 位前缀不再冒充同版全量 SHA。"""
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = (HERE.parent / "defect" / "defect_export.py").read_text(encoding="utf-8")


def test_defect_export_writes_full_src_sha256_and_rev2():
    assert "DEFECT_TOOL_REV = 2" in SRC
    line = next(line for line in SRC.splitlines() if '"src_sha256":' in line)
    assert "short=16" not in line
    assert "sha256_of(a.glb or a.obj or a.blend)" in line
