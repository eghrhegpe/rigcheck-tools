# -*- coding: utf-8 -*-
"""Blender 长任务的作业队列：提交—轮询—完成，不占住 HTTP 请求。

查看器原先的 `/api/defect`、`/api/render-variant` 都是同步阻塞：页面关掉、
请求断开，Blender 进程还在跑，结果却没人接。这里把执行搬到单工作线程，
HTTP 只负责入队和查状态；进程内作业保留最近 `keep` 条，页面重开可接着看。

只做进程内队列，不做持久化：服务重启后作业状态消失，这是当前单机控制台
的明确边界（要做跨重启，得换成落盘队列，属于另一个量级）。
"""
from __future__ import annotations

import threading
import time
import uuid
from collections import OrderedDict
from queue import Empty, Queue


class JobQueue:
    """FIFO 单工作线程作业队列；所有方法线程安全。"""

    def __init__(self, keep: int = 100):
        self._keep = max(8, int(keep))
        self._jobs: "OrderedDict[str, dict]" = OrderedDict()
        self._lock = threading.RLock()
        self._q: Queue = Queue()
        self._worker = None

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
        out = [self.public_locked(r, detail=False) for r in recs[-max(1, int(limit)):]]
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
            if self._jobs[rid]["status"] in ("done", "error"):
                del self._jobs[rid]


def _result_error(result, code) -> str:
    if isinstance(result, dict):
        err = result.get("error")
        if err:
            return str(err)
        if result.get("ok") is False:
            return "作业返回 ok=false"
    return f"HTTP {code}"
