# -*- coding: utf-8 -*-
"""ci_history.py — 把 CI 上传的 testrun regression.json 汇总成测试历史与完整基准。

输入：下载后的 GitHub Actions artifact 目录/JSON 文件（每个分片一个 testrun payload：
{"report": [...], "shard": 1, "count": 3, "expected": [...]}）。

输出：
1. ci-test-history/v1：按测试文件汇总真实执行样本的 p50/p95、失败率、最近成功时间
   与来源身份（run_id / attempt / shard）。SKIP/ENV/TIMEOUT 不计入执行样本。
2. ci-test-baseline/v1：仅当同一 run 的 3 个 regression 分片与 native Blender
   分片齐全（同分片多 attempt 取最新，兼容「Re-run failed jobs」）、身份与执行清单一致、
   且与本仓期望测试清单逐项核对一致时，才生成 verified=true 的完整测试基准；
   否则拒绝生成，不用部分运行冒充全量。

不改变正式 CI 测试范围；影子评估只读取这里生成的历史与基准。
"""
from __future__ import annotations
import os as _boot_os, sys as _boot_sys  # noqa: E402
_boot_sys.path.insert(0, _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__)))))

from proc_io import read_json, write_json  # noqa: E402

import argparse
import io
import json
import os
import re
import tempfile
import zipfile
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from core import ci_regression as CR
from core.ci_regression import SHARDS

HISTORY_SCHEMA = "ci-test-history/v1"
BASELINE_SCHEMA = "ci-test-baseline/v1"
EXECUTED = {"PASS", "PASS_INLINE", "PASS_RETRY", "FAIL", "ERROR", "KNOWN"}
FAILED = {"FAIL", "ERROR", "KNOWN"}
SKIPPED = {"SKIP", "ENV"}
_PASS = {"PASS", "PASS_INLINE", "PASS_RETRY"}
_ARTIFACT_SHARD = re.compile(r"regression-(\d+)-(\d+|native-blender)")
_RUN_DIR = re.compile(r"(?:^|[\\/])run[-_]?(\d+)(?:[\\/]|$)")
_RUN_PLAIN = re.compile(r"(?:^|[\\/])(\d{8,})(?:[\\/]|$)")
_ATTEMPT_DIR = re.compile(r"attempt[-_]?(\d+)", re.I)


def classify_status(status) -> str:
    s = str(status or "").upper()
    if s in EXECUTED:
        return "executed"
    if s in SKIPPED:
        return "skipped"
    if s == "NOTEST":
        return "notest"
    return "unknown"


def _is_failed_status(status) -> bool:
    return str(status or "").upper() in FAILED


def _is_pass_status(status) -> bool:
    return str(status or "").upper() in _PASS


def _shard_row_allowed(row: dict, path: str) -> bool:
    status = str(row.get("status") or "")
    if status in _PASS or status == "NOTEST":
        return True
    name = Path(path).name
    if status == "ENV" and name in CR.BASELINE_ENV:
        return True
    if status == "SKIP" and name in CR.BASELINE_BPY and row.get("why") == "needs bpy":
        return True
    return False


def _row_path(row: dict, *, strict: bool = False) -> str | None:
    raw = row.get("path") if isinstance(row, dict) else None
    if not raw and isinstance(row, dict):
        raw = row.get("file")
    if not isinstance(raw, str) or not raw.strip():
        return None
    txt = raw.replace("\\", "/").strip()
    if txt.startswith("./"):
        txt = txt[2:]
    if "/" not in txt:
        if strict:
            return None
        txt = f"tests/{txt}"
    return txt


def row_test_path(row: dict, *, strict: bool = False) -> str | None:
    """公开测试路径归一化 helper，供影子评估合并真实分片报告复用。"""
    return _row_path(row, strict=strict)


def _to_int(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _shard_id(value):
    if value is None:
        return None
    txt = str(value).strip()
    return txt if txt else None


def infer_artifact_meta(path: Path, payload: dict | None = None) -> dict:
    """从 artifact 路径和 payload 推断 run/attempt/shard；缺失保持 None。"""
    payload = payload if isinstance(payload, dict) else {}
    text = str(Path(path))
    meta = {
        "run_id": _to_int(payload.get("run_id")),
        "attempt": _to_int(payload.get("attempt")) if payload.get("attempt") is not None else None,
        "shard": _shard_id(payload.get("shard")),
        "run_started_at": payload.get("run_started_at") or payload.get("created_at"),
    }
    m = _ARTIFACT_SHARD.search(text)
    if m:
        if meta["attempt"] is None:
            meta["attempt"] = _to_int(m.group(1))
        if meta["shard"] is None:
            meta["shard"] = m.group(2)
    m = _RUN_DIR.search(text) or _RUN_PLAIN.search(text)
    if meta["run_id"] is None and m:
        meta["run_id"] = _to_int(m.group(1))
    m = _ATTEMPT_DIR.search(text)
    if meta["attempt"] is None and m:
        meta["attempt"] = _to_int(m.group(1))
    if meta["shard"] is None and str(payload.get("lane") or "") == "native-blender":
        meta["shard"] = "native-blender"
    if meta["attempt"] is None:
        meta["attempt"] = 1
    return meta


def _report_files(paths) -> list[Path]:
    out = []
    for raw in paths or []:
        p = Path(raw)
        if p.is_dir():
            docs = sorted(p.rglob("regression.json"))
            if not docs:
                docs = sorted(p.rglob("*.json"))
            out.extend(q for q in docs if q.is_file())
        elif p.is_file():
            out.append(p)
    return out


def load_report_records(paths, *, run_id=None, attempt=None, run_started_at=None) -> list[dict]:
    """读取 testrun payload；只接受带 report 列表的 JSON，忽略 workspace.json 等。"""
    records = []
    for p in _report_files(paths):
        payload = read_json(p)
        if not isinstance(payload, dict) or not isinstance(payload.get("report"), list):
            continue
        meta = infer_artifact_meta(p, payload)
        sidecar = p.parent / "_ci_meta.json"
        if sidecar.is_file():
            side_meta = read_json(sidecar)
            if isinstance(side_meta, dict):
                for key in ("run_id", "attempt", "shard", "run_started_at"):
                    if meta.get(key) is None and side_meta.get(key) is not None:
                        meta[key] = side_meta[key]
        if run_id is not None:
            meta["run_id"] = _to_int(run_id)
        if attempt is not None:
            meta["attempt"] = _to_int(attempt)
        if run_started_at:
            meta["run_started_at"] = run_started_at
        records.append({"payload": payload, "meta": meta, "source": str(p)})
    return records


def _quantile(values: list[float], q: float):
    if not values:
        return None
    vals = sorted(float(v) for v in values)
    if len(vals) == 1:
        return round(vals[0], 4)
    pos = (len(vals) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(vals) - 1)
    frac = pos - lo
    return round(vals[lo] * (1.0 - frac) + vals[hi] * frac, 4)


def _duration_trend(by_run: dict) -> tuple[float | None, str]:
    """按 run_id 时间顺序比较最早/最新运行的平均耗时，识别持续漂移。"""
    if not isinstance(by_run, dict) or len(by_run) < 2:
        return None, "unknown"
    runs = sorted(int(k) for k in by_run)
    first = [float(x) for x in by_run[runs[0]] if isinstance(x, (int, float)) and x >= 0]
    last = [float(x) for x in by_run[runs[-1]] if isinstance(x, (int, float)) and x >= 0]
    if not first or not last:
        return None, "unknown"
    first_avg = sum(first) / len(first)
    last_avg = sum(last) / len(last)
    if first_avg <= 0:
        return None, "unknown"
    ratio = round(last_avg / first_avg, 4)
    if ratio >= 1.5:
        return ratio, "growing"
    if ratio <= 0.67:
        return ratio, "shrinking"
    return ratio, "stable"


def aggregate_history(records: list[dict]) -> dict:
    """按测试聚合真实执行样本；同 run/attempt/shard/test 重复记录只计一次。"""
    seen = set()
    stats: dict[str, dict] = {}
    top_sources = {}
    for rec in records:
        if not isinstance(rec, dict):
            continue
        payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
        meta = rec.get("meta") if isinstance(rec.get("meta"), dict) else {}
        run_id = _to_int(meta.get("run_id"))
        attempt = _to_int(meta.get("attempt")) or 1
        shard = _shard_id(meta.get("shard")) or "unknown"
        started = meta.get("run_started_at")
        source_key = (run_id, attempt, shard)
        top_sources[source_key] = {"run_id": run_id, "attempt": attempt, "shard": shard}
        for row in payload.get("report") or []:
            if not isinstance(row, dict):
                continue
            test = _row_path(row)
            if not test:
                continue
            dedupe = (run_id, attempt, shard, test)
            if dedupe in seen:
                continue
            seen.add(dedupe)
            entry = stats.setdefault(test, {
                "executed": 0, "duration_samples": [], "failed": 0,
                "skipped": 0, "unknown": 0, "notest": 0,
                "last_success": None, "sources": {},
                "duration_by_run": {},
            })
            status = str(row.get("status") or "")
            kind = classify_status(status)
            entry["sources"][source_key] = {
                "run_id": run_id, "attempt": attempt, "shard": shard,
            }
            if kind == "executed":
                entry["executed"] += 1
                if _is_failed_status(status):
                    entry["failed"] += 1
                if _is_pass_status(status) and isinstance(started, str) and started:
                    if entry["last_success"] is None or started > entry["last_success"]:
                        entry["last_success"] = started
                secs = row.get("_secs")
                if (isinstance(secs, (int, float)) and not isinstance(secs, bool)
                        and secs >= 0 and secs == secs):
                    entry["duration_samples"].append(float(secs))
                    if run_id is not None:
                        entry["duration_by_run"].setdefault(run_id, []).append(float(secs))
            elif kind == "skipped":
                entry["skipped"] += 1
            elif kind == "notest":
                entry["notest"] += 1
            else:
                entry["unknown"] += 1

    tests = {}
    for test in sorted(stats):
        e = stats[test]
        executed = e["executed"]
        durations = e["duration_samples"]
        sources = sorted(e["sources"].values(),
                         key=lambda s: (str(s["run_id"]), str(s["attempt"]), str(s["shard"])))
        trend_ratio, trend = _duration_trend(e["duration_by_run"])
        tests[test] = {
            "sample_count": executed,
            "duration_sample_count": len(durations),
            "failure_count": e["failed"],
            "skipped_count": e["skipped"],
            "unknown_count": e["unknown"],
            "notest_count": e["notest"],
            "duration_p50": _quantile(durations, 0.5),
            "duration_p95": _quantile(durations, 0.95),
            "duration_drift_ratio": trend_ratio,
            "duration_trend": trend,
            "failure_rate": round(e["failed"] / executed, 4) if executed else None,
            "last_success": e["last_success"],
            "source_runs": sources,
        }
    all_sources = sorted(top_sources.values(),
                         key=lambda s: (str(s["run_id"]), str(s["attempt"]), str(s["shard"])))
    return {
        "schema": HISTORY_SCHEMA,
        "source_runs": all_sources,
        "tests": tests,
    }


def _group_key(rec: dict):
    meta = rec.get("meta") if isinstance(rec.get("meta"), dict) else {}
    return _to_int(meta.get("run_id")), _to_int(meta.get("attempt")) or 1


def _evaluate_run_group(records: list[dict], expected_tests, attempt=None) -> tuple[bool, dict]:
    meta0 = (records[0].get("meta") if isinstance(records[0], dict) else {}) or {}
    run_id = _group_key(records[0])[0]
    seen_attempts = sorted({(_to_int((r.get("meta") or {}).get("attempt")) or 1)
                            for r in records if isinstance(r, dict)})
    attempt = _to_int(attempt) if attempt is not None else (max(seen_attempts) if seen_attempts else 1)
    reasons = []
    if run_id is None:
        reasons.append("缺少 run_id，运行身份不明确")
    if not expected_tests:
        reasons.append("缺少期望测试清单，无法证明全量覆盖")

    shards, native = {}, []
    for rec in records:
        payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
        meta = rec.get("meta") if isinstance(rec.get("meta"), dict) else {}
        shard = _shard_id(meta.get("shard"))
        if shard == "native-blender" or payload.get("lane") == "native-blender":
            native.append(rec)
        else:
            if shard in shards:
                reasons.append(f"分片重复：{shard}")
            shards[shard] = rec
    expected_shards = {str(i) for i in range(1, SHARDS + 1)}
    missing_shards = sorted(expected_shards - set(shards))
    if missing_shards:
        reasons.append(f"缺少 regression 分片：{','.join(missing_shards)}")
    if len(native) != 1:
        reasons.append(f"native Blender 分片数量异常：{len(native)}")

    observed = []
    executed = skipped = unknown = failed = notest = 0
    sources = []
    shard_attempts = {}
    for shard in sorted(expected_shards & set(shards)):
        rec = shards[shard]
        payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
        meta = rec.get("meta") if isinstance(rec.get("meta"), dict) else {}
        rec_attempt = _to_int(meta.get("attempt")) or 1
        shard_attempts[shard] = rec_attempt
        sources.append({"run_id": run_id, "attempt": rec_attempt, "shard": shard})
        if payload.get("shard") != _to_int(shard) or payload.get("count") != SHARDS:
            reasons.append(f"shard {shard}: 分片身份不一致")
        if payload.get("notest_new"):
            reasons.append(f"shard {shard}: 存在新增无判据测试")
        rows = payload.get("report") or []
        paths = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            path = _row_path(row, strict=True)
            if not path:
                reasons.append(f"shard {shard}: 报告行缺少 path")
                continue
            paths.append(path)
            status = str(row.get("status") or "")
            kind = classify_status(status)
            if kind == "executed":
                executed += 1
                if _is_failed_status(status):
                    failed += 1
            elif kind == "skipped":
                skipped += 1
            elif kind == "notest":
                notest += 1
            else:
                unknown += 1
            if not _shard_row_allowed(row, path):
                reasons.append(f"shard {shard}: 非完整通过状态 {path} {status}")
        if not paths or paths != payload.get("expected") or len(paths) != len(set(paths)):
            reasons.append(f"shard {shard}: 执行清单与 expected 不一致或为空")
        observed.extend(paths)
    if len(native) == 1:
        rec = native[0]
        payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
        meta = rec.get("meta") if isinstance(rec.get("meta"), dict) else {}
        native_attempt = _to_int(meta.get("attempt")) or 1
        shard_attempts["native-blender"] = native_attempt
        sources.append({"run_id": run_id, "attempt": native_attempt, "shard": "native-blender"})
        reasons.extend(f"native Blender: {e}" for e in CR.native_errors(payload))
        rows = payload.get("report") or []
        paths = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            path = _row_path(row, strict=True)
            if not path:
                reasons.append("native Blender: 报告行缺少 path")
                continue
            paths.append(path)
            status = str(row.get("status") or "")
            kind = classify_status(status)
            if kind == "executed":
                executed += 1
                if _is_failed_status(status):
                    failed += 1
            elif kind == "skipped":
                skipped += 1
            else:
                unknown += 1
        if not paths or paths != payload.get("expected") or len(paths) != len(set(paths)):
            reasons.append("native Blender: 执行清单与 expected 不一致或为空")
        observed.extend(paths)

    if len(observed) != len(set(observed)):
        reasons.append("覆盖清单存在重复测试")
    if expected_tests:
        exp = set(expected_tests)
        obs = set(observed)
        missing = sorted(exp - obs)
        extra = sorted(obs - exp)
        if missing:
            reasons.append(f"缺少预期测试 {len(missing)} 项：{missing[:5]}")
        if extra:
            reasons.append(f"存在预期外测试 {len(extra)} 项：{extra[:5]}")
    if unknown:
        reasons.append(f"存在 {unknown} 条未知状态记录")
    if failed:
        reasons.append(f"存在 {failed} 条失败记录")

    doc = {
        "schema": BASELINE_SCHEMA,
        "verified": not reasons,
        "run_id": run_id,
        "attempt": attempt,
        "required_tests": sorted(set(observed)) if not reasons else [],
        "coverage": {
            "expected_count": len(set(expected_tests or [])),
            "observed_count": len(set(observed)),
            "executed": executed,
            "skipped": skipped,
            "unknown": unknown,
            "failed": failed,
            "notest": notest,
        },
        "sources": sources,
        "shard_attempts": shard_attempts,
        "reasons": reasons,
        "run_started_at": meta0.get("run_started_at"),
    }
    return not reasons, doc


def _group_records_by_run(records: list[dict]) -> dict:
    """同一次 run 内每个分片只取最大 attempt 的报告。

    「Re-run failed jobs」之后，未重跑的分片留在旧 attempt，重跑的分片写新 attempt；
    按 attempt 整组比较会永远凑不齐完整基准。这里按分片收敛到最新 attempt：
    重跑失败的新报告会覆盖旧绿（不拿旧绿盖新红）。
    """
    grouped: dict = {}
    for rec in records or []:
        if not isinstance(rec, dict):
            continue
        rid, att = _group_key(rec)
        meta = rec.get("meta") if isinstance(rec.get("meta"), dict) else {}
        payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
        shard = _shard_id(meta.get("shard")) or "unknown"
        if shard == "native-blender" or payload.get("lane") == "native-blender":
            shard = "native-blender"
        slots = grouped.setdefault(rid, {})
        cur = slots.get(shard)
        if cur is None or att > cur[0]:
            slots[shard] = (att, [rec])
        elif att == cur[0]:
            cur[1].append(rec)     # 同分片同 attempt 重复，留给 _evaluate_run_group 判“分片重复”
    return grouped


def build_complete_baseline(records: list[dict], expected_tests, *,
                            run_id=None, attempt=None) -> dict:
    """只有完整、身份明确且与 expected_tests 逐项一致的运行才 verified=true。

    同一 run 的多个 attempt 按分片取最新（不大于 attempt 上限）合并后再验收。
    """
    expected = sorted({str(x).strip() for x in (expected_tests or []) if str(x).strip()})
    cap = _to_int(attempt) if attempt is not None else None
    filtered = []
    for rec in records:
        if not isinstance(rec, dict):
            continue
        key = _group_key(rec)
        if run_id is not None and key[0] != _to_int(run_id):
            continue
        if cap is not None and key[1] > cap:
            continue
        filtered.append(rec)
    grouped = _group_records_by_run(filtered)
    if not grouped:
        return {
            "schema": BASELINE_SCHEMA, "verified": False, "run_id": _to_int(run_id),
            "attempt": _to_int(attempt), "required_tests": [],
            "coverage": {}, "sources": [], "reasons": ["没有匹配的运行报告"],
        }
    last = None
    for rid in sorted(grouped, key=lambda k: (k if k is not None else -1), reverse=True):
        slots = grouped[rid]
        chosen = []
        for shard in sorted(slots, key=str):
            chosen.extend(slots[shard][1])
        ok, doc = _evaluate_run_group(chosen, expected)
        if ok:
            return doc
        last = doc
    return last


def _url_origin(url: str) -> tuple:
    parts = urlsplit(url)
    scheme = (parts.scheme or "").lower()
    host = (parts.hostname or "").lower()
    try:
        port = parts.port
    except ValueError:
        port = None
    if port is None:
        if scheme == "https":
            port = 443
        elif scheme == "http":
            port = 80
    return scheme, host, port


class _StripAuthOnCrossOriginRedirect(HTTPRedirectHandler):
    """GitHub artifact ZIP 会 302 到外部签名存储；跨域时不能转发 Authorization。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is None:
            return None
        if _url_origin(req.full_url) != _url_origin(new.full_url):
            new.remove_header("Authorization")
        return new


_OPENER = build_opener(_StripAuthOnCrossOriginRedirect())


def _open_request(req: Request, timeout: int = 60):
    return _OPENER.open(req, timeout=timeout)


_RETRY_HTTP = {429, 500, 502, 503, 504}


def _github_open(url: str, token: str, timeout: int = 60, attempts: int = 3):
    """GitHub API/artifact 请求：瞬时 5xx/429 与网络错误重试，4xx 立即失败。"""
    import time
    last = None
    for i in range(max(int(attempts), 1)):
        req = Request(url, headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "rigcheck-ci-history",
        })
        try:
            return _open_request(req, timeout=timeout)
        except HTTPError as exc:
            if exc.code not in _RETRY_HTTP:
                raise RuntimeError(f"GitHub artifact 请求失败 HTTP {exc.code}: {url}") from exc
            last = f"HTTP {exc.code}"
        except (TimeoutError, OSError) as exc:
            last = f"{type(exc).__name__}: {exc}"
        if i + 1 < attempts:
            time.sleep(2 ** i)
    raise RuntimeError(f"GitHub 请求失败（已重试 {attempts} 次，最后：{last}）：{url}")


def _github_json(url: str, token: str) -> dict:
    with _github_open(url, token) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"GitHub API 返回非对象：{url}")
    return data


def _download_artifact_zip(url: str, token: str) -> bytes:
    with _github_open(url, token) as resp:
        return resp.read()


def _safe_extract_zip(data: bytes, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for member in zf.infolist():
            if member.is_dir():
                continue
            rel = Path(member.filename)
            if rel.is_absolute() or ".." in rel.parts:
                raise ValueError(f"artifact ZIP 含不安全路径：{member.filename}")
        zf.extractall(dest)


def _fetch_run_artifacts(repo: str, token: str, run: dict, out_dir: Path,
                         api_base: str) -> int:
    run_id = _to_int(run.get("id"))
    if run_id is None:
        return 0
    if run.get("status") and run.get("status") != "completed":
        return 0
    started = run.get("run_started_at") or run.get("created_at")
    attempt_fallback = _to_int(run.get("run_attempt")) or 1
    artifacts_url = f"{api_base}/repos/{repo}/actions/runs/{run_id}/artifacts?per_page=100"
    listing = _github_json(artifacts_url, token)
    count = 0
    for art in listing.get("artifacts") or []:
        if not isinstance(art, dict) or art.get("expired"):
            continue
        name = str(art.get("name") or "")
        m = _ARTIFACT_SHARD.search(name)
        url = art.get("archive_download_url")
        if not m or not isinstance(url, str) or not url:
            continue
        attempt = _to_int(m.group(1)) or attempt_fallback
        shard = m.group(2)
        dir_name = name.replace("/", "_").replace("\\", "_")
        dest = out_dir / f"run-{run_id}" / f"attempt-{attempt}" / dir_name
        existing = sorted(dest.rglob("regression.json")) if dest.is_dir() else []
        if existing:
            count += 1
            continue
        _safe_extract_zip(_download_artifact_zip(url, token), dest)
        docs = sorted(dest.rglob("regression.json"))
        meta = {
            "run_id": run_id, "attempt": attempt, "shard": shard,
            "run_started_at": started, "artifact": name,
        }
        for doc in docs:
            write_json(doc.parent / "_ci_meta.json", meta, indent=1)
        if docs:
            count += 1
    return count


def fetch_github_artifacts(repo: str, token: str, out_dir: Path, *,
                           run_id: int | None = None, limit: int = 5,
                           workflow: str | None = None, branch: str | None = None,
                           api_base: str = "https://api.github.com") -> list[Path]:
    """用 GITHUB_TOKEN 下载 regression-* artifact ZIP 并解到 out_dir。"""
    if not token:
        raise RuntimeError("缺少 GitHub token（请设置 GITHUB_TOKEN）")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    runs = []
    if run_id is not None:
        run = _github_json(f"{api_base}/repos/{repo}/actions/runs/{int(run_id)}", token)
        runs = [run]
    else:
        page_size = max(int(limit), 1)
        branch_q = f"&branch={quote(branch, safe='')}" if branch else ""
        if workflow:
            runs_url = (f"{api_base}/repos/{repo}/actions/workflows/"
                        f"{quote(workflow, safe='')}/runs?status=completed&per_page={page_size}{branch_q}")
        else:
            runs_url = (f"{api_base}/repos/{repo}/actions/runs?"
                        f"status=completed&per_page={page_size}{branch_q}")
        data = _github_json(runs_url, token)
        runs = [r for r in (data.get("workflow_runs") or [])
                if isinstance(r, dict) and r.get("status") == "completed"][:max(int(limit), 1)]
    result = []
    for run in runs:
        _fetch_run_artifacts(repo, token, run, out_dir, api_base)
        rid = _to_int(run.get("id"))
        if rid is not None:
            result.append(out_dir / f"run-{rid}")
    return result


def _expected_from_args(args) -> list[str] | None:
    if getattr(args, "expected_from_repo", False):
        root = Path(args.root) if args.root else Path.cwd()
        return sorted(CR.discover(root))
    if args.snapshot:
        snap = read_json(Path(args.snapshot))
        tests = snap.get("tests") if isinstance(snap, dict) else None
        if isinstance(tests, dict):
            return sorted(tests)
        return None
    if args.expected_tests:
        src = read_json(Path(args.expected_tests))
        if isinstance(src, dict) and isinstance(src.get("required_tests"), list):
            return [str(x) for x in src["required_tests"]]
        if isinstance(src, dict) and isinstance(src.get("tests"), dict):
            return sorted(src["tests"])
        if isinstance(src, list):
            return [str(x) for x in src]
    return None


def main(argv=None) -> int:
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="汇总 CI testrun 报告为测试历史/完整基准")
    ap.add_argument("--artifacts", nargs="*", help="下载后的 artifact 目录或 JSON 文件")
    ap.add_argument("--history-out", help="写入 ci-test-history/v1 JSON")
    ap.add_argument("--baseline-out", help="写入 ci-test-baseline/v1 JSON（仅 verified 时写）")
    ap.add_argument("--snapshot", help="RepoFacts 快照，用其 tests 作为期望测试清单")
    ap.add_argument("--expected-tests", help="期望测试清单 JSON（tests 字典 或 required_tests 列表）")
    ap.add_argument("--expected-from-repo", action="store_true", help="用 --root 仓库 discover 清单作期望")
    ap.add_argument("--root", help="仓库根目录（配合 --expected-from-repo）")
    ap.add_argument("--fetch-repo", help="owner/repo：用 GITHUB_TOKEN 下载真实 Actions artifacts")
    ap.add_argument("--fetch-run-id", type=int, help="只下载指定 run 的 artifacts")
    ap.add_argument("--fetch-limit", type=int, default=5, help="未指定 run 时下载最近 N 个已完成运行")
    ap.add_argument("--fetch-workflow", help="只列出该 workflow 的运行（如 ci.yml）")
    ap.add_argument("--fetch-branch", help="只看该分支的已完成运行（如 master），避免 PR run 混入历史")
    ap.add_argument("--fetch-dir", help="artifact 下载解压目录（默认临时目录）")
    ap.add_argument("--token-env", default="GITHUB_TOKEN", help="读取 token 的环境变量名")
    ap.add_argument("--run-id", type=int)
    ap.add_argument("--attempt", type=int)
    ap.add_argument("--run-started-at")
    args = ap.parse_args(argv)
    artifact_paths = list(args.artifacts or [])
    if args.fetch_repo:
        token = os.environ.get(args.token_env, "")
        if not token:
            print(f"缺少 {args.token_env}，无法下载 GitHub Actions artifacts")
            return 2
        fetch_dir = Path(args.fetch_dir) if args.fetch_dir else Path(
            tempfile.mkdtemp(prefix="ci-history-"))
        fetched = fetch_github_artifacts(
            args.fetch_repo, token, fetch_dir, run_id=args.fetch_run_id,
            limit=args.fetch_limit, workflow=args.fetch_workflow,
            branch=args.fetch_branch)
        artifact_paths.extend(str(p) for p in fetched)
    if not artifact_paths:
        ap.error("需要 --artifacts 或 --fetch-repo")
    records = load_report_records(
        artifact_paths, run_id=args.run_id, attempt=args.attempt,
        run_started_at=args.run_started_at,
    )
    history = aggregate_history(records)
    if args.history_out:
        write_json(Path(args.history_out), history, indent=1)
    summary = f"CI_HISTORY reports={len(records)} tests={len(history['tests'])}"
    if args.baseline_out:
        expected = _expected_from_args(args)
        baseline = build_complete_baseline(records, expected,
                                           run_id=args.run_id, attempt=args.attempt)
        if not baseline.get("verified"):
            print(summary + " baseline=UNVERIFIED " + "；".join(baseline.get("reasons") or []))
            return 2
        write_json(Path(args.baseline_out), baseline, indent=1)
        summary += f" baseline=VERIFIED tests={len(baseline['required_tests'])}"
    print(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
