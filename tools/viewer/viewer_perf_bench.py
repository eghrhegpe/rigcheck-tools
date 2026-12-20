# -*- coding: utf-8 -*-
"""viewer_perf_bench.py — Viewer 舞台缓存后端基准（同一次请求内绑定分段耗时）。

    python3 tools/viewer/viewer_perf_bench.py --model small=<a.obj> --model large=<b.obj> --json out.json

口径：每个请求包一层 span 收集器（按调用栈扣掉子区间），分段耗时与总耗时来自**同一次请求**；
每条记录带 run_id。覆盖冷启动、热缓存、仅 touch、parts 更新、4 并发冷启动（含禁用 single-flight 对照）。
不开浏览器、不含 HTTP 传输与前端渲染——浏览器侧端到端指标另见
`tools/viewer/viewer_browser_bench.py`（同一套三模型可直接喂给它）。
"""
from __future__ import annotations
import argparse
import contextlib
import json
import os
import shutil
import statistics
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

_HERE = Path(__file__).resolve()
_ROOT = _HERE.parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tools.viewer import viewer_serve as vs  # noqa: E402
from tools.part import obj_three as ot  # noqa: E402
import core.mesh_io as mesh_io  # noqa: E402
from proc_io import write_json  # noqa: E402

SCHEMA = 1
STAGE_KEYS = ("registered_resolve", "parts_snapshot", "cache_validate", "source_fingerprint",
              "sha256_file", "snapshot_copy", "build", "write_cache", "response_serialize")


class SpanCollector:
    """按调用栈记录互斥自耗时；contextmanager 型函数用 note() 手工记。"""

    def __init__(self):
        self.stack = []
        self.spans = {}

    def _add(self, name, dt):
        self.spans[name] = self.spans.get(name, 0.0) + dt
        if self.stack:
            self.stack[-1][2] += dt

    def wrap(self, name, fn):
        def inner(*args, **kwargs):
            t0 = time.perf_counter()
            self.stack.append([name, t0, 0.0])
            try:
                return fn(*args, **kwargs)
            finally:
                entry = self.stack.pop()
                total = time.perf_counter() - entry[1]
                self._add(name, max(0.0, total - entry[2]))
        return inner

    def note(self, name, dt):
        self._add(name, dt)

    def snapshot_ms(self):
        return {k: round(v * 1000.0, 3) for k, v in self.spans.items()}


@contextlib.contextmanager
def instrumented(collector):
    real_snapshot = mesh_io.mesh_source_snapshot

    @contextlib.contextmanager
    def timed_snapshot(*args, **kwargs):
        cm = real_snapshot(*args, **kwargs)
        t0 = time.perf_counter()
        value = cm.__enter__()
        collector.note("snapshot_copy", time.perf_counter() - t0)
        try:
            yield value
        finally:
            cm.__exit__(None, None, None)

    patches = [
        mock.patch.object(vs, "_registered_model", collector.wrap("registered_resolve", vs._registered_model)),
        mock.patch.object(vs, "_stage_parts_snapshot", collector.wrap("parts_snapshot", vs._stage_parts_snapshot)),
        mock.patch.object(vs, "_read_stage_hit", collector.wrap("cache_validate", vs._read_stage_hit)),
        mock.patch.object(vs, "_source_sha256", collector.wrap("source_fingerprint", vs._source_sha256)),
        mock.patch.object(vs, "sha256_file", collector.wrap("sha256_file", vs.sha256_file)),
        mock.patch.object(vs, "write_json", collector.wrap("write_cache", vs.write_json)),
        mock.patch.object(ot, "build", collector.wrap("build", ot.build)),
        mock.patch.object(mesh_io, "mesh_source_snapshot", timed_snapshot),
    ]
    for p in patches:
        p.start()
    try:
        yield
    finally:
        for p in reversed(patches):
            p.stop()


def pct(values, q):
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, round((len(ordered) - 1) * q)))
    return round(ordered[idx], 3)


class ModelBench:
    """在临时副本上跑单个模型的全部缓存路径；真实资产文件不被改写。"""

    def __init__(self, label, src_path, runs=3, warm_iters=20, concurrent=4):
        self.label = label
        self.src_path = Path(src_path)
        self.runs = runs
        self.warm_iters = warm_iters
        self.concurrent = concurrent

    def _make_handler(self, capture):
        handler = mock.Mock()
        handler.path = "/api/obj-three?" + urlencode(dict(dir=self.adir, obj="model.obj", exact=1))

        def _json(obj, code=200):
            if isinstance(obj, bytes):
                capture["bytes"] = len(obj)
                return obj, code
            t0 = time.perf_counter()
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            capture["serialize_s"] = capture.get("serialize_s", 0.0) + (time.perf_counter() - t0)
            capture["bytes"] = len(body)
            return body, code

        handler._json.side_effect = _json
        return handler

    def _one_request(self, collector=None):
        capture = {}
        handler = self._make_handler(capture)
        t0 = time.perf_counter()
        if collector is None:
            body, code = vs.Handler._get_obj_three(handler)
            total_ms = (time.perf_counter() - t0) * 1000.0
            spans = {}
        else:
            collector.spans.clear()
            collector.stack.clear()
            with instrumented(collector):
                body, code = vs.Handler._get_obj_three(handler)
            collector.note("response_serialize", capture.get("serialize_s", 0.0))
            total_ms = (time.perf_counter() - t0) * 1000.0
            spans = collector.snapshot_ms()
        payload = json.loads(body) if isinstance(body, bytes) and code == 200 else body
        return {"code": code, "payload": payload, "total_ms": round(total_ms, 3),
                "spans_ms": spans, "bytes": capture.get("bytes")}

    def run(self):
        out = {"label": self.label, "src": str(self.src_path),
               "src_bytes": self.src_path.stat().st_size, "schema": SCHEMA}
        build_calls = []
        real_build = ot.build

        def counting_build(*args, **kwargs):
            build_calls.append(1)
            return real_build(*args, **kwargs)

        with tempfile.TemporaryDirectory(prefix="viewer_bench_") as td:
            root = Path(td)
            self.adir = "bench_" + "".join(c if c.isalnum() else "_" for c in self.label)
            self.md = {"dir": self.adir, "objs": ["model.obj"]}
            self.rec = {"dir": self.adir, "model_dirs": [self.md]}
            src = root / self.adir / "model.obj"
            src.parent.mkdir(parents=True)
            shutil.copyfile(self.src_path, src)
            self.src, self.root, self.td = src, root, td
            vs._SRC_SHA_CACHE.pop(str(src), None)
            collector = SpanCollector()
            with mock.patch.multiple(vs, REPORTS=td, _status_asset=mock.Mock(return_value=self.rec),
                                     _asset_file=mock.Mock(side_effect=lambda _, p: str(root / p))), \
                    mock.patch.object(ot, "build", side_effect=counting_build):
                out["cold_runs"] = self._cold_runs(collector, build_calls)
                out["warm"] = self._warm(collector, build_calls)
                out["touch"] = self._touch(build_calls)
                out["parts_update"] = self._parts_update(collector, build_calls)
                out["concurrent"] = self._concurrent(build_calls)
        return out

    def _cold_runs(self, collector, build_calls):
        records = []
        for run_id in range(1, self.runs + 1):
            cache = Path(vs._viewer_three_cache(self.adir, "model.obj"))
            if cache.exists():
                cache.unlink()
            vs._SRC_SHA_CACHE.pop(str(self.src), None)
            before = len(build_calls)
            res = self._one_request(collector)
            if res["code"] != 200:
                raise RuntimeError(f"cold request failed: {res['payload']!r}")
            spans = res["spans_ms"]
            res.update(run_id=run_id, builds=len(build_calls) - before,
                       other_ms=round(res["total_ms"] - sum(spans.values()), 3))
            records.append(res)
        return records

    def _warm(self, collector, build_calls):
        before = len(build_calls)
        records = []
        for run_id in range(1, self.warm_iters + 1):
            res = self._one_request(collector)
            if res["code"] != 200:
                raise RuntimeError(f"warm request failed: {res['payload']!r}")
            spans = res["spans_ms"]
            records.append({"run_id": run_id, "total_ms": res["total_ms"], "spans_ms": spans,
                            "other_ms": round(res["total_ms"] - sum(spans.values()), 3)})
        totals = [r["total_ms"] for r in records]
        span_med = {k: round(statistics.median([r["spans_ms"].get(k, 0.0) for r in records]), 3)
                    for k in STAGE_KEYS}
        return {"iters": self.warm_iters, "builds": len(build_calls) - before,
                "p50_ms": pct(totals, .50), "p95_ms": pct(totals, .95),
                "span_median_ms": span_med, "runs": records[:3]}

    def _touch(self, build_calls):
        before = len(build_calls)
        totals = []
        for i in range(1, 6):
            st = self.src.stat()
            stamp = st.st_mtime_ns + i * 1_000_000_000
            os.utime(self.src, ns=(stamp, stamp))
            res = self._one_request()
            if res["code"] != 200:
                raise RuntimeError(f"touch request failed: {res['payload']!r}")
            totals.append(res["total_ms"])
        return {"iters": 5, "builds": len(build_calls) - before,
                "p50_ms": pct(totals, .50), "p95_ms": pct(totals, .95)}

    def _parts_update(self, collector, build_calls):
        first = self._one_request()
        if first["code"] != 200:
            raise RuntimeError(f"parts seed request failed: {first['payload']!r}")
        stage = json.loads(first["payload"]) if isinstance(first["payload"], bytes) else first["payload"]
        pj = Path(vs._parts_json_for(self.rec, self.md, "model.obj"))
        pj.parent.mkdir(parents=True, exist_ok=True)
        pj.write_text(json.dumps({"parts": stage["parts"]}), encoding="utf-8")
        before = len(build_calls)
        res = self._one_request(collector)
        spans = res["spans_ms"]
        after_warm = self._one_request()
        return {"rebuild": {"run_id": 1, "total_ms": res["total_ms"], "spans_ms": spans,
                            "other_ms": round(res["total_ms"] - sum(spans.values()), 3),
                            "builds": len(build_calls) - before},
                "warm_after_update_ms": after_warm["total_ms"]}

    def _concurrent(self, build_calls):
        out = {}

        def run_batch(n, disable_singleflight):
            cache = Path(vs._viewer_three_cache(self.adir, "model.obj"))
            if cache.exists():
                cache.unlink()
            vs._SRC_SHA_CACHE.pop(str(self.src), None)
            barrier = threading.Barrier(n)
            results, errors = [], []
            original = vs._stage_inflight_call

            def worker():
                try:
                    barrier.wait(timeout=30)
                    results.append(self._one_request())
                except Exception as exc:          # noqa: BLE001 - 线程异常回流给主线程
                    errors.append(str(exc))

            before = len(build_calls)
            t0 = time.perf_counter()
            if disable_singleflight:
                vs._stage_inflight_call = lambda key, builder: builder()
            try:
                threads = [threading.Thread(target=worker) for _ in range(n)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join(timeout=600)
            finally:
                vs._stage_inflight_call = original
            wall_ms = (time.perf_counter() - t0) * 1000.0
            return {"n": n, "wall_ms": round(wall_ms, 3), "builds": len(build_calls) - before,
                    "errors": len(errors), "codes": sorted({r["code"] for r in results})}

        out["singleflight"] = run_batch(self.concurrent, False)
        out["no_singleflight"] = run_batch(self.concurrent, True)
        return out


def run_bench(models, runs=3, warm_iters=20, concurrent=4):
    return {"schema": SCHEMA, "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "python": sys.version.split()[0], "runs": runs, "warm_iters": warm_iters,
            "models": [ModelBench(label, path, runs, warm_iters, concurrent).run()
                       for label, path in models]}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Viewer 舞台缓存后端基准（同请求绑定分段）")
    ap.add_argument("--model", action="append", default=[], metavar="LABEL=PATH", help="被测模型，可重复")
    ap.add_argument("--runs", type=int, default=3, help="冷启动重复次数")
    ap.add_argument("--warm-iters", type=int, default=20, help="热缓存重复次数")
    ap.add_argument("--concurrent", type=int, default=4, help="并发冷启动线程数")
    ap.add_argument("--json", default="", help="结果 JSON 落点（省略则只打印摘要）")
    args = ap.parse_args(argv)
    models = []
    for item in args.model:
        label, sep, path = item.partition("=")
        if not sep or not label or not os.path.isfile(path):
            ap.error(f"--model 需要 LABEL=PATH 且文件存在：{item}")
        models.append((label, path))
    if not models:
        ap.error("至少给一个 --model LABEL=PATH")
    report = run_bench(models, args.runs, args.warm_iters, args.concurrent)
    for m in report["models"]:
        cold = m["cold_runs"][0]
        print(f"[{m['label']}] {m['src_bytes']}B cold={cold['total_ms']}ms build={cold['spans_ms'].get('build', 0)}ms "
              f"warm_p50={m['warm']['p50_ms']}ms touch_p50={m['touch']['p50_ms']}ms "
              f"concurrent={m['concurrent']['singleflight']['wall_ms']}ms/"
              f"{m['concurrent']['singleflight']['builds']}build")
    if args.json:
        write_json(args.json, report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())