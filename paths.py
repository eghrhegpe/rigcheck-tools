# -*- coding: utf-8 -*-
"""资产/证据路径唯一解析层。

除本文件外，源码不要直接拼 reports/shots、reports/visual_proof、reports/vrt。
"""
from pathlib import Path
import os

from paths_hash import LOGICAL_TOOL_PREFIX, get_roots, main_repo_root, reports_root  # noqa: E402  报告根唯一事实源（与 paths_hash 同源）

HERE = Path(__file__).resolve().parent
REPORTS = reports_root()
SHOTS = REPORTS / "shots"
FIXTURES_SHOTS = REPORTS / "fixtures" / "shots"
FIXTURES_VRT = REPORTS / "fixtures" / "vrt"
ANALYSIS = REPORTS / "analysis"
LEGACY = REPORTS / "legacy"
BASELINE_COMPAT = HERE / "baselines" / "c2" / "baseline_edges.json"
# UV 增量缝合的本机固定参照物（脱钩路径：默认仓库内，可用环境变量指向外置挂载）。
UV_WELD_REFERENCE = HERE / "fixtures" / "uv" / "weld_reference"
TOOL_URL_PREFIX = f"/{LOGICAL_TOOL_PREFIX}"
REPORTS_URL_PREFIX = f"{TOOL_URL_PREFIX}/reports"


def _url_join(prefix: str, *parts: str) -> str:
    clean = [str(p).strip("/") for p in parts if str(p).strip("/")]
    return "/".join([prefix, *clean]) if clean else prefix + "/"


def tool_url(*parts: str) -> str:
    """工具仓逻辑路径 → 站内 URL（只生成 URL，不落盘）。"""
    return _url_join(TOOL_URL_PREFIX, *parts)


def reports_url(*parts: str) -> str:
    """报告相对路径（分段）→ 站内 URL（只生成 URL，不落盘）。"""
    return _url_join(REPORTS_URL_PREFIX, *parts)


def tool_logical(*parts: str) -> str:
    """工具仓相对路径（分段）→ 逻辑路径 `_rigcheck/...`（无前导斜杠）。"""
    return _url_join(TOOL_URL_PREFIX, *parts).lstrip("/")


def reports_logical(*parts: str) -> str:
    """报告相对路径（分段）→ 逻辑路径 `_rigcheck/reports/...`（无前导斜杠）。"""
    return _url_join(REPORTS_URL_PREFIX, *parts).lstrip("/")


def volume_root(name: str, root=None) -> Path:
    """主仓卷根（rigcheck-assets / rigcheck-dist / rigcheck-binding 等）：从根快照派生。"""
    roots = get_roots(main_root=root) if root is not None else get_roots()
    return roots.main_root / name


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


def experiment_output_path(filename: str, experiment: str, *, tool_root=HERE, cwd=None) -> Path:
    """默认探针产物不落仓根；独立工作目录保留原来的相对输出。"""
    leaf = Path(filename)
    if leaf.name != filename or filename in {"", ".", ".."} or "\\" in filename:
        raise ValueError(f"实验产物文件名不能包含目录: {filename!r}")
    tool = Path(tool_root).resolve()
    here = Path(cwd).resolve() if cwd is not None else Path.cwd().resolve()
    main = main_repo_root(tool).resolve()
    at_main = here == main and (main / "docs").is_dir() and (main / "AGENTS.md").is_file()
    return tool / ".work" / experiment / leaf if here == tool or at_main else leaf


def compat_visual_proof_root(reports: Path | None = None) -> Path:
    """过渡期旧根；新代码不要用，仅迁移/体检白名单。"""
    return (Path(reports) if reports else REPORTS) / "visual_proof"


def compat_vrt_root(reports: Path | None = None) -> Path:
    """过渡期旧根；新代码不要用，仅迁移/体检白名单。"""
    return (Path(reports) if reports else REPORTS) / "vrt"


def baseline_compat_path() -> Path:
    """旧 C2 baseline；只给迁移/兼容清理读，不是新基线真源。"""
    return BASELINE_COMPAT


def uv_weld_reference_dir() -> Path:
    """UV 缝合参照物目录；不把外部资产绝对路径写进代码。"""
    raw = os.environ.get("RIGCHECK_UV_WELD_REFERENCE", "").strip()
    return Path(raw).expanduser() if raw else UV_WELD_REFERENCE


def uv_weld_reference_manifest() -> Path:
    """UV 缝合参照物清单（固定入口）；调用方按 manifest 相对路径解析 OBJ/切口。"""
    return uv_weld_reference_dir() / "manifest.json"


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
