# AI生成
"""view_io.py — 视角识别与「截图目录 → 视角→路径」解析（纯文件名，不碰 bpy）。

为什么从 view_selfcheck 拆出来（2026-12-12）：`baseline_store → view_selfcheck → edge_diff →
view_selfcheck`、`baseline_store → view_selfcheck` 构成 3 元环，症结是 view_selfcheck 同时装了
**底层**（认视角 / 取路径，edge_diff 与 baseline_store 都要用）和**上层**（judge 用 edge_diff 聚合、
CLI 用 baseline_store 读基线）。把底层那半下沉到这里后依赖变单向：
  view_contract / metrics / view_io  ←  edge_diff / baseline_store / view_selfcheck

本模块只依赖 pathlib 与 view_contract.normalize_view。
"""
from __future__ import annotations
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引

from pathlib import Path

from view.view_contract import normalize_view as _normalize_view


def _buckets(shots: Path) -> dict:
    """扫描目录，按视角标签分桶（不做取舍）。"""
    buckets: dict = {}
    for p in sorted(shots.glob("*.png")):
        stem = p.stem.lower()
        for tag in ("front", "back", "left", "right", "side", "q34"):
            if stem == tag or stem.endswith("_" + tag) or stem.endswith("-" + tag):
                buckets.setdefault(_normalize_view(tag), []).append(p)
    return buckets


def resolve_views(shots: Path):
    """认视角 + 歧义 + 取值说明。返回 (paths, ambiguous, notes)。

    规则：唯一候选直接认；`_side` 与 `_right` 同视角并存时取 `_right` 并记说明；
    其余多候选一律不猜（`x_diff_front.png` 会冒充 front，见 docs/1122）。
    """
    paths, amb, notes = {}, {}, {}
    for k, v in _buckets(shots).items():
        if len(v) == 1:
            paths[k] = v[0]
            continue
        if k == "right":
            rig = [p for p in v if p.stem.lower() == "right" or p.stem.lower().endswith("_right")]
            if len(rig) == 1:
                paths[k] = rig[0]
                notes[k] = f"取 {rig[0].name}（另有 {len(v) - 1} 张 _side，同视角，right 优先）"
                continue
        amb[k] = [p.name for p in v]
    return paths, amb, notes


def ambiguous_views(shots: Path) -> dict:
    """同一视角有多个候选 → 拒绝自动认（`x_diff_front.png` 会冒充 front，见 docs/1122）。"""
    return resolve_views(shots)[1]


def auto_views(shots: Path) -> dict:
    """从目录认视角：`*_front.png`、`front.png`；side 归 right。
    一个视角命中多张图时**不猜**，该视角留空（改 `--map` 点名）。"""
    return resolve_views(shots)[0]
