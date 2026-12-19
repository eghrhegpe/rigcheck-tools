# -*- coding: utf-8 -*-
"""status_scan 新鲜度时间比较：asset.json `generated` 常带 +08:00，文件 mtime 是 naive。

2026-12-09 实测：千恋万花-鞍马小春 的账本 generated 带时区、mtime 不带，
`_check_file_staleness` 里 `mt - gen_dt` 直接 TypeError，scan_tree 整件资产
SCAN_ERROR → variant_scan 扫不到 model_dirs（parts=0）→ viewer「0 版登记」。
本测试锁死：两种写法混用不得抛异常，且同一时刻不得误判 touched。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from infrastructure.registry import status_scan


def _ent(mtime="2026-12-05T07:02:45"):
    return {"exists": True, "mtime": mtime, "path": "rigcheck-dist/千恋万花-鞍马小春/甜品店服/x.blend",
            "raw": "千恋万花-鞍马小春/甜品店服/x.blend"}


def test_aware_generated_vs_naive_mtime_no_crash():
    calls = []
    status_scan._check_file_staleness(
        _ent(), {}, "blend", "blend", {}, {},
        flag=lambda *a, **k: calls.append(a),
        generated="2026-12-05T07:02:45+08:00")
    assert calls == [], f"同一时刻但被判 touched：{calls}"


def test_utc_generated_converts_to_local():
    # UTC 时刻与「本机本地同一时刻」的 naive mtime 必须相等，不被误判 touched
    from datetime import datetime
    aware = datetime.fromisoformat("2026-12-04T23:02:45+00:00")
    local = aware.astimezone().replace(tzinfo=None).isoformat(timespec="seconds")
    calls = []
    status_scan._check_file_staleness(
        _ent(local), {}, "blend", "blend", {}, {},
        flag=lambda *a, **k: calls.append(a),
        generated="2026-12-04T23:02:45+00:00")
    assert calls == [], f"UTC 等价时刻被判 touched：{calls}"


if __name__ == "__main__":
    test_aware_generated_vs_naive_mtime_no_crash()
    test_utc_generated_converts_to_local()
    print("ok")
