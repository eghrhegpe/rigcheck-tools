# -*- coding: utf-8 -*-
"""C 组实验脚本的路径配置（2026-12-20 去硬编码：本机路径零字面量）。

基准目录默认按仓库布局推导：`reports/c_uv/scripts/` 上溯到工具仓根，其上一级为资产总仓，
bench 数据在 `<资产总仓>/upstream/bench-2026-12-19`。换机器/换目录/接外部仓库时用环境变量覆盖：

    C_UV_BENCH_DIR   bench-2026-12-19 目录（默认 <资产总仓>/upstream/bench-2026-12-19）
    C_UV_C_DIR       实验输出目录（默认 <BENCH_DIR>/round2/C；可指向 reports/c_uv 复跑）
    C_UV_FULL_DIR    中间转换体目录（默认 <临时目录>/bench_full）
    C_UV_TMP         临时目录（默认系统 tempfile.gettempdir()）
    C_UV_BAKER       texture-baker 可执行文件（默认 <BENCH_DIR>/../ref/texture-baker/target/release/texture-baker）
    BLENDER          Blender 可执行文件（默认 shutil.which → core.blender_path.try_find）
    UVENV_PY         R5 独立 Python（默认当前解释器 sys.executable）

读数里的路径写回：仓内一律 `portable()`（= rigcheck_util.repo_rel，形如 `rigcheck-assets/...`），
读入时 `resolve_path()` 互为对偶（= rigcheck_util.resolve）。
"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent          # reports/c_uv/scripts
TOOL_ROOT = HERE.parents[2]                     # 工具仓根（_rigcheck 或独立 checkout）
if str(TOOL_ROOT) not in sys.path:
    sys.path.insert(0, str(TOOL_ROOT))
try:
    from paths_hash import REPO_ROOT as _REPO_ROOT   # 资产总仓唯一事实源（worktree 下也能解析到）
    ASSET_ROOT = Path(_REPO_ROOT)
except Exception:  # noqa: BLE001  独立 checkout：退回工具仓上一级
    ASSET_ROOT = TOOL_ROOT.parent

BENCH_DIR = Path(os.environ.get("C_UV_BENCH_DIR") or (ASSET_ROOT / "upstream" / "bench-2026-12-19"))
ROUND2 = BENCH_DIR / "round2"
C_ROOT = os.environ.get("C_UV_C_DIR") or str(ROUND2 / "C")
WORKTREE = str(ROUND2 / "worktrees" / "C")
BAKER = os.environ.get("C_UV_BAKER") or str(
    BENCH_DIR.parent / "ref" / "texture-baker" / "target" / "release" / "texture-baker")
TMP_DIR = os.environ.get("C_UV_TMP") or tempfile.gettempdir()
BAKE_TMP = os.path.join(TMP_DIR, "bake_wc")
FULL_TMP = os.environ.get("C_UV_FULL_DIR") or os.path.join(TMP_DIR, "bench_full")


def _tool_modules():
    try:
        import core.blender_path as bp
    except Exception:  # noqa: BLE001  独立 checkout / 精简环境下退回 PATH
        return None, None
    try:
        from rigcheck_util import repo_rel, resolve
    except Exception:  # noqa: BLE001
        repo_rel = resolve = None
    return bp, (repo_rel, resolve)


def _find_blender():
    exe = os.environ.get("BLENDER")
    if exe:
        return exe
    w = shutil.which("blender")
    if w:
        return w
    bp, _ = _tool_modules()
    if bp is not None:
        try:
            got = bp.try_find()
            if got:
                return str(got)
        except Exception:  # noqa: BLE001
            pass
    return "blender"


BLENDER = _find_blender()
UVENV_PY = os.environ.get("UVENV_PY") or sys.executable


def portable(p):
    """写读数用：仓内路径 → 仓库相对（repo_rel），仓外原样保留绝对；空值原样。"""
    if not p:
        return p
    _, fns = _tool_modules()
    if fns and fns[0]:
        try:
            return fns[0](p)
        except Exception:  # noqa: BLE001
            pass
    ap = os.path.abspath(p)
    try:
        rel = os.path.relpath(ap, str(ASSET_ROOT)).replace(os.sep, "/")
        return ap if rel.startswith("../") else rel
    except ValueError:
        return ap


def resolve_path(p):
    """读读数用：`portable()` 的对偶；绝对路径原样。"""
    if not p or os.path.isabs(str(p)):
        return str(p)
    _, fns = _tool_modules()
    if fns and fns[1]:
        try:
            return str(fns[1](p))
        except Exception:  # noqa: BLE001
            pass
    return str(ASSET_ROOT / p)
