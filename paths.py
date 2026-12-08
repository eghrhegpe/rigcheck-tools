# -*- coding: utf-8 -*-
"""资产/证据路径唯一解析层。

除本文件外，源码不要直接拼 reports/shots、reports/visual_proof、reports/vrt。
"""
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPORTS = HERE / "reports"
SHOTS = REPORTS / "shots"
FIXTURES_SHOTS = REPORTS / "fixtures" / "shots"
FIXTURES_VRT = REPORTS / "fixtures" / "vrt"
ANALYSIS = REPORTS / "analysis"
LEGACY = REPORTS / "legacy"


def asset_root(asset: str) -> Path:
    return SHOTS / asset


def fixture_root(case: str) -> Path:
    return FIXTURES_SHOTS / case


def analysis_root(name: str) -> Path:
    return ANALYSIS / name


def legacy_root(name: str) -> Path:
    return LEGACY / name


def vrt_fixture_root(name: str) -> Path:
    return FIXTURES_VRT / name


def compat_visual_proof_root() -> Path:
    """过渡期旧根；新代码不要用，仅迁移/体检白名单。"""
    return REPORTS / "visual_proof"


def compat_vrt_root() -> Path:
    """过渡期旧根；新代码不要用，仅迁移/体检白名单。"""
    return REPORTS / "vrt"


def classify(name: str) -> str:
    """目录名 → 归属；只做前缀规则，边界 case 交给调用方人工过。"""
    if name.startswith(("viewcompare_", "views_", "overlay_")):
        return "analysis"
    if name.startswith(("bound_", "inject_", "stress_", "gap_")):
        return "fixture"
    if name.startswith(("rowcheck", "sheetcheck", "c4check", "run_")):
        return "vrt_fixture"
    if name.startswith(("shots_", "visual_proof_")):
        return "legacy"
    return "asset"
