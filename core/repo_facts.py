# -*- coding: utf-8 -*-
"""repo_facts.py — RepoFactsSnapshot 的只读契约与 Worker 消费入口（core 层）。

生产/校验在 infrastructure/ci/repo_facts.py；core 层不得反向依赖 infrastructure，
因此把 schema、环境变量与只读加载契约放在这里，供 core 消费者与 infrastructure
生产者/消费者共同引用，避免两套口径漂移。
"""
from __future__ import annotations
import os as _boot_os, sys as _boot_sys  # noqa: E402
_boot_sys.path.insert(0, _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402
from paths_hash import text_digest  # noqa: E402

import json
import os
from pathlib import Path

SCHEMA = "repo_facts_v2"
SNAPSHOT_ENV = "RIGCHECK_REPO_FACTS"
SNAPSHOT_ID_ENV = "RIGCHECK_REPO_FACTS_ID"


def snapshot_id(snapshot: dict) -> str:
    core = {k: v for k, v in snapshot.items() if k not in ("snapshot_id", "created_at")}
    blob = json.dumps(core, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return text_digest(blob, "sha1", short=20)


def load_snapshot(path: Path | str) -> dict:
    snap = read_json(Path(path))
    if not isinstance(snap, dict) or snap.get("schema") != SCHEMA:
        raise ValueError(f"不是 {SCHEMA} 快照：{path}")
    if snap.get("snapshot_id") != snapshot_id(snap):
        raise ValueError(f"快照 snapshot_id 校验失败（被篡改或半截读取）：{path}")
    return snap


def snapshot_from_env(env=None) -> dict | None:
    """Worker 只读入口：只读 `RIGCHECK_REPO_FACTS` 指向的快照，绝不重建。"""
    source = os.environ if env is None else env
    raw = (source or {}).get(SNAPSHOT_ENV, "").strip()
    if not raw:
        return None
    try:
        snap = load_snapshot(raw)
        if not isinstance(snap.get("identity"), dict) or not isinstance(snap.get("inventory"), dict):
            return None
        expected_id = (source or {}).get(SNAPSHOT_ID_ENV, "").strip()
        if expected_id and expected_id != snap.get("snapshot_id"):
            return None
        return snap
    except (OSError, ValueError, TypeError):
        return None


def repo_facts_for_current_worker(env=None) -> dict | None:
    """消费者统一入口：只读 Worker 快照并做结构校验；无效返回 None（由调用方回退旧实现）。"""
    snap = snapshot_from_env(env)
    if not isinstance(snap, dict):
        return None
    if snap.get("schema") != SCHEMA:
        return None
    if not isinstance(snap.get("ast"), dict) or not isinstance(snap.get("tests"), dict):
        return None
    return snap
