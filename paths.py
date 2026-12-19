# -*- coding: utf-8 -*-
"""资产/证据路径唯一解析层。

除本文件外，源码不要直接拼 reports/shots、reports/visual_proof、reports/vrt。
"""
from pathlib import Path

from paths_hash import reports_root  # noqa: E402  报告根唯一事实源（与 paths_hash 同源）

HERE = Path(__file__).resolve().parent
REPORTS = reports_root()
SHOTS = REPORTS / "shots"
FIXTURES_SHOTS = REPORTS / "fixtures" / "shots"
FIXTURES_VRT = REPORTS / "fixtures" / "vrt"
ANALYSIS = REPORTS / "analysis"
LEGACY = REPORTS / "legacy"
BASELINE_COMPAT = HERE / "baselines" / "c2" / "baseline_edges.json"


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


def compat_visual_proof_root(reports: Path | None = None) -> Path:
    """过渡期旧根；新代码不要用，仅迁移/体检白名单。"""
    return (Path(reports) if reports else REPORTS) / "visual_proof"


def compat_vrt_root(reports: Path | None = None) -> Path:
    """过渡期旧根；新代码不要用，仅迁移/体检白名单。"""
    return (Path(reports) if reports else REPORTS) / "vrt"


def baseline_compat_path() -> Path:
    """旧 C2 baseline；只给迁移/兼容清理读，不是新基线真源。"""
    return BASELINE_COMPAT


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
