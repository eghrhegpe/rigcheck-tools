"""core/view_baseline_store.py — view_baseline_store.py — 基线存储：env_hash + pose_hash 三级索引，显式审批，不做自动漂移。

2026-12-20 从 infrastructure/reports/ 移入 view/：它是「视图边缘回归」的基线库，
读侧全是 viewer/view 域（shot_cmd / view_selfcheck），不该长在基础设施里。

结构：
{
 "version": 1,
 "assets": {
   "shots_朝武芳乃-私服-v4-2k": {
     "back": {
       "env_hash_xxx": {
         "env_hash": "...", "pose_hash": "...", "height": 1024,
         "left_edges": [...], "right_edges": [...],
         "floor": 2, "run_min": 4,
         "approved_by": "user", "approved_at": "..."
       }
     }
   }
 }
}

用法：
  python3 baseline_store.py record --store baseline_edges.json --shots DIR \
      --env-hash H --pose-hash P --approved-by user [--views front,back,right]
  python3 baseline_store.py show --store FILE
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np


from proc_io import json_sha16, read_json, write_json  # noqa: E402
from core.view_io import resolve_views as _resolve_views  # noqa: E402  底层：认视角
from core import sidecar_contract as _SC  # noqa: E402  机位归一化（2026-12-20 下沉 core）
from core.image_metrics import load_mask as _load_mask, far_component_signatures as _far_sigs  # noqa: E402
from core import edge_diff as E  # noqa: E402


def stable_hash(payload: dict, nd: int = 4) -> str:
    def norm(v):
        if isinstance(v, float):
            return round(v, nd)
        if isinstance(v, dict):
            return {k: norm(v[k]) for k in sorted(v)}
        if isinstance(v, (list, tuple)):
            return [norm(x) for x in v]
        return v
    return json_sha16(norm(payload))


def env_hash(engine: str, width: int, height: int, seed: int, pose: str,
             blender: str = "", extra: dict | None = None) -> str:
    payload = {"engine": engine, "w": int(width), "h": int(height), "seed": int(seed),
               "pose_hash": pose, "blender": blender}
    if extra:
        payload["extra"] = extra
    return stable_hash(payload)


def major_blender(version: str) -> str:
    import re
    m = re.match(r"(\d+\.\d+)", version or "")
    return m.group(1) if m else (version or "")


def env_from_sidecar(side: dict) -> str:
    """pose_sidecar.json → env_hash。

    pose 缺失分两种：`no_armature` 是事实（未绑定的 GLB 本来就没有姿势），用固定
    占位 `no_armature` 进 hash——它与任何 16 位 hex 姿势指纹不可碰撞，且不改变
    env_hash 公式，已有基线不受影响；其余缺失（读不出/未写）仍然拒绝，不猜。
    """
    pose = side.get("pose_hash")
    if not pose:
        if side.get("pose_state") == "no_armature":
            pose = "no_armature"
        else:
            raise SystemExit("pose_sidecar 缺 pose_hash，拒绝推导 env_hash")
    res = side.get("resolution") or [0, 0]
    return env_hash(side.get("engine") or "", int(res[0]), int(res[1]),
                    int(side.get("seed") or 0), pose,
                    major_blender(side.get("blender_version") or ""))


def view_signature_from_sidecar(side: dict) -> str | None:
    """视图方向/机位签名；与 env_hash 分开，避免改 env 语义让旧基线全部失效。

    cams 先经 sidecar_contract 归一化：legacy 的 16-float 列表与 spec 的
    {ortho_scale,loc,matrix} 都收成同一种矩阵列表，同一机位才不会因写法不同换签名。
    """
    cams = _SC.normalize_cams(side.get("cams"))
    front = _SC.normalize_front_dir(side.get("front_dir"))
    if not cams and front is None:
        return None
    return stable_hash({"front_dir": front, "cams": cams})


def empty_store() -> dict:
    return {"version": 1, "assets": {}}


def load_store(path: str | Path) -> dict:
    p = Path(path)
    if not p.exists():
        return empty_store()
    doc = read_json(p)
    if not isinstance(doc, dict) or "assets" not in doc:
        raise SystemExit(f"基线库结构不对：{p}")
    return doc


def save_store(path: str | Path, doc: dict) -> None:
    p = Path(path)
    write_json(p, doc, indent=1)


def edges_to_json(left: np.ndarray, right: np.ndarray) -> tuple[list, list]:
    def cv(a):
        return [None if np.isnan(x) else int(x) for x in a]
    return cv(left), cv(right)


def edges_from_json(left, right) -> tuple[np.ndarray, np.ndarray]:
    def cv(a):
        return np.array([np.nan if x is None else float(x) for x in a], dtype=float)
    return cv(left), cv(right)


def _portable_dir(p: Path) -> str:
    """目录引用写仓库相对（rigcheck_util.repo_rel）；仓外仍保留绝对。"""
    ap = str(Path(p).resolve())
    try:
        from rigcheck_util import repo_rel
        return str(repo_rel(ap))
    except Exception:
        return ap


def record_views(store_path, asset: str, shots: Path, env: str, pose: str,
                 approved_by: str, views: list[str], floor: int | None = None,
                 force: bool = False, note: str = "", view_signature: str | None = None) -> dict:
    if not note.strip():
        raise ValueError("基线审批必须写 --note（变更说明/参考原画），拒绝 muscle-memory approve")
    paths, _, _ = _resolve_views(Path(shots))
    doc = load_store(store_path)
    a = doc["assets"].setdefault(asset, {})
    recorded = {}
    for view in views:
        if view not in paths:
            recorded[view] = "missing"
            continue
        mask = _load_mask(paths[view])
        left, right = E.row_edges(mask)
        h = int(mask.shape[0])
        f = E.floor_for(h) if floor is None else int(floor)
        entry = {
            "env_hash": env, "pose_hash": pose, "height": h,
            "left_edges": edges_to_json(left, right)[0],
            "right_edges": edges_to_json(left, right)[1],
            "band_fg": E.band_fg(mask),
            "far_components": _far_sigs(mask),
            "shots_dir": _portable_dir(shots),
            "floor": f, "run_min": max(3, h // 256),
            "approved_by": approved_by,
            "approval_note": note,
            "approved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        if view_signature:
            entry["view_signature"] = view_signature
        bucket = a.setdefault(view, {})
        if env in bucket and not force:
            recorded[view] = "exists"
            continue
        bucket[env] = entry
        recorded[view] = "ok"
    save_store(store_path, doc)
    return recorded


def get_entry(store: dict, asset: str, view: str, env: str,
              view_signature: str | None = None) -> dict | None:
    ent = (((store.get("assets") or {}).get(asset) or {}).get(view) or {}).get(env)
    if ent and view_signature and ent.get("view_signature") and ent["view_signature"] != view_signature:
        return None
    return ent


def compare_entry(entry: dict, mask: np.ndarray) -> dict:
    left, right = edges_from_json(entry["left_edges"], entry["right_edges"])
    return E.compare_arrays(left, right, mask, int(entry.get("floor") or E.floor_for(mask.shape[0])),
                            band_fg_base=entry.get("band_fg"))


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("record")
    r.add_argument("--store", required=True)
    r.add_argument("--asset", default=None)
    r.add_argument("--shots", required=True)
    r.add_argument("--env-hash", required=True)
    r.add_argument("--pose-hash", required=True)
    r.add_argument("--approved-by", required=True)
    r.add_argument("--note", required=True, help="变更说明/参考原画，禁止无说明 approve")
    r.add_argument("--views", default="front,back,right")
    r.add_argument("--floor", type=int, default=None)
    r.add_argument("--force", action="store_true")
    r.add_argument("--view-signature", default=None)
    e = sub.add_parser("env")
    e.add_argument("--engine", default="EEVEE")
    e.add_argument("--width", type=int, required=True)
    e.add_argument("--height", type=int, required=True)
    e.add_argument("--seed", type=int, default=0)
    e.add_argument("--pose-hash", required=True)
    e.add_argument("--blender", default="")
    s = sub.add_parser("show")
    s.add_argument("--store", required=True)
    s.add_argument("--asset", default=None)
    a = ap.parse_args()
    if a.cmd == "env":
        print(env_hash(a.engine, a.width, a.height, a.seed, a.pose_hash, a.blender))
        return 0
    if a.cmd == "show":
        doc = load_store(a.store)
        assets = {a.asset: doc["assets"].get(a.asset)} if a.asset else doc["assets"]
        print(json.dumps(assets, ensure_ascii=False, indent=1))
        return 0
    asset = a.asset or Path(a.shots).name
    views = [x.strip() for x in a.views.split(",") if x.strip()]
    res = record_views(a.store, asset, Path(a.shots), a.env_hash, a.pose_hash,
                       a.approved_by, views, a.floor, a.force, note=a.note,
                       view_signature=a.view_signature)
    print(json.dumps(res, ensure_ascii=False))
    return 0
