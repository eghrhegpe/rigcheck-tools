# -*- coding: utf-8 -*-
"""Blender 长任务的作业队列：提交—轮询—完成，不占住 HTTP 请求。

查看器原先的 `/api/defect`、`/api/render-variant` 都是同步阻塞：页面关掉、
请求断开，Blender 进程还在跑，结果却没人接。这里把执行搬到单工作线程，
HTTP 只负责入队和查状态；进程内作业保留最近 `keep` 条，页面重开可接着看。

给了 `persist_path` 时状态原子落盘（R46-F15）：服务重启后加载旧记录、把
`running` 标 `orphaned`（子进程随进程死，结果不会再有人接），前端仍看得见
「有个作业死在上一个进程里」。落盘的是**状态记录**不是作业本体——`_fn` 与
`payload` 不序列化，orphaned 记录不可续跑，只做可见性。
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/viewer)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

from proc_io import read_json  # noqa: E402

import threading
import time
import uuid
from collections import OrderedDict
from queue import Empty, Queue
from proc_io import write_json  # noqa: E402


class JobQueue:
    """FIFO 单工作线程作业队列；所有方法线程安全。"""

    def __init__(self, keep: int = 100, persist_path: str | None = None):
        self._keep = max(8, int(keep))
        self._persist_path = persist_path
        self._jobs: "OrderedDict[str, dict]" = OrderedDict()
        self._lock = threading.RLock()
        self._q: Queue = Queue()
        self._worker = None
        if persist_path:
            self._load_locked()

    # ---- public API -----------------------------------------------------
    def submit(self, kind: str, fn, payload: dict | None = None, label: str = "") -> dict:
        """入队并立即返回作业快照；`fn(payload)` 返回 (http_code, result_dict)。"""
        job_id = "job_" + time.strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6]
        now = time.time()
        rec = {
            "id": job_id,
            "kind": str(kind),
            "label": str(label or kind),
            "status": "queued",
            "created": now,
            "started": None,
            "finished": None,
            "http_code": None,
            "result": None,
            "error": None,
            "payload": dict(payload or {}),
            "_fn": fn,
        }
        with self._lock:
            self._jobs[job_id] = rec
            self._trim_locked()
            self._persist_locked()
        self._ensure_worker()
        self._q.put(job_id)
        return self.public(job_id, detail=True)

    def get(self, job_id: str, detail: bool = True) -> dict | None:
        with self._lock:
            rec = self._jobs.get(job_id)
            if rec is None:
                return None
            return self.public_locked(rec, detail=detail)

    def list(self, limit: int = 30, active_only: bool = False) -> list[dict]:
        with self._lock:
            recs = list(self._jobs.values())
        if active_only:
            recs = [r for r in recs if r["status"] in ("queued", "running")]
        out = [self.public_locked(r, detail=False) for r in recs[-max(1, int(limit)) :]]
        return list(reversed(out))

    # ---- worker ---------------------------------------------------------
    def _ensure_worker(self) -> None:
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                return
            self._worker = threading.Thread(target=self._loop, daemon=True, name="viewer-jobs")
            self._worker.start()

    def _loop(self) -> None:
        while True:
            try:
                job_id = self._q.get(timeout=0.5)
            except Empty:
                continue
            with self._lock:
                rec = self._jobs.get(job_id)
                if rec is None or rec["status"] != "queued":
                    continue
                rec["status"] = "running"
                rec["started"] = time.time()
                fn = rec["_fn"]
                payload = dict(rec["payload"])
                self._persist_locked()
            try:
                code, result = fn(payload)
                ok = not (code and int(code) >= 400) and not (
                    isinstance(result, dict) and result.get("ok") is False
                )
                with self._lock:
                    rec["http_code"] = int(code or 200)
                    rec["result"] = result
                    rec["status"] = "done" if ok else "error"
                    if not ok:
                        rec["error"] = _result_error(result, code)
                    rec["finished"] = time.time()
            except Exception as exc:  # noqa: BLE001 —— 作业线程不能因单个任务死掉
                with self._lock:
                    rec["status"] = "error"
                    rec["error"] = f"{type(exc).__name__}: {exc}"
                    rec["finished"] = time.time()
            finally:
                with self._lock:
                    rec.pop("_fn", None)
                    rec.pop("payload", None)
                    self._persist_locked()

    # ---- snapshots ------------------------------------------------------
    def public(self, job_id: str, detail: bool = False) -> dict:
        with self._lock:
            rec = self._jobs[job_id]
            return self.public_locked(rec, detail=detail)

    def public_locked(self, rec: dict, detail: bool = False) -> dict:
        now = time.time()
        started = rec.get("started") or rec["created"]
        end = rec.get("finished") or now
        out = {
            "id": rec["id"],
            "kind": rec["kind"],
            "label": rec["label"],
            "status": rec["status"],
            "created": rec["created"],
            "started": rec.get("started"),
            "finished": rec.get("finished"),
            "elapsed": round(max(0.0, end - started), 1),
            "http_code": rec.get("http_code"),
            "error": rec.get("error"),
        }
        if rec["status"] == "queued":
            out["queue_position"] = self._queue_position_locked(rec["id"])
            out["progress"] = f"排队中（第 {out['queue_position']} 位）"
        elif rec["status"] == "running":
            out["progress"] = f"运行中（已 {int(out['elapsed'])}s）"
        elif rec["status"] == "orphaned":
            out["progress"] = "上次进程退出时仍在跑（结果已不可接）"
        else:
            out["progress"] = "完成" if rec["status"] == "done" else "失败"
        if detail and rec.get("result") is not None:
            out["result"] = rec["result"]
        return out

    def _queue_position_locked(self, job_id: str) -> int:
        pos = 0
        for rid, rec in self._jobs.items():
            if rec["status"] == "queued":
                pos += 1
                if rid == job_id:
                    return pos
        return pos

    def _trim_locked(self) -> None:
        if len(self._jobs) <= self._keep:
            return
        for rid in list(self._jobs):
            if len(self._jobs) <= self._keep:
                break
            if self._jobs[rid]["status"] in ("done", "error", "orphaned"):
                del self._jobs[rid]

    # ---- persistence (R46-F15) --------------------------------------------
    def _persist_locked(self) -> None:
        """状态原子落盘；调用方必须已持有 _lock。失败只报不炸（队列是主业务）。"""
        if not self._persist_path:
            return
        recs = []
        for rec in self._jobs.values():
            snap = {k: v for k, v in rec.items() if k not in ("_fn", "payload")}
            snap["kind"] = str(snap.get("kind", ""))
            recs.append(snap)
        try:
            write_json(self._persist_path, {"version": 1, "jobs": recs})
        except OSError as e:
            print(f"[jobs] 状态落盘失败 {self._persist_path}: {e}", flush=True)

    def _load_locked(self) -> None:
        """启动加载旧状态；`running` → `orphaned`（子进程已死，不可续跑）。"""
        import os
        if not self._persist_path or not os.path.isfile(self._persist_path):
            return
        try:
            doc = read_json(self._persist_path)
        except Exception as e:   # noqa: BLE001 —— 坏盘文件按无历史处理，不拦启动
            print(f"[jobs] 历史状态读不出（按空处理）: {e}", flush=True)
            return
        for rec in doc.get("jobs") or []:
            rid = rec.get("id")
            if not rid or rid in self._jobs:
                continue
            if rec.get("status") in ("queued", "running"):
                rec["status"] = "orphaned"
                rec["error"] = rec.get("error") or "上次进程退出时仍在运行，结果已不可接"
                rec["finished"] = rec.get("finished") or time.time()
            self._jobs[rid] = rec


def _result_error(result, code) -> str:
    if isinstance(result, dict):
        err = result.get("error")
        if err:
            return str(err)
        if result.get("ok") is False:
            return "作业返回 ok=false"
    return f"HTTP {code}"