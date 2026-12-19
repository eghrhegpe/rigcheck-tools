# -*- coding: utf-8 -*-
"""tools/weight/judge_tiers.py — 判词成本分级：轻判常态、重判按需、结果按指纹缓存。

    light  = 单工具诊断（秒级，如 fix_weights --report / mesh_health）
    heavy  = 五姿 + bind_gate（分钟级）

规则见 tests/test_judge_tiers.py。核心：重判很贵，所以

    - 只跑轻判；轻判连红 escalate_after 轮才升级
    - 重判结果绑定资产指纹（mtime_ns+size）；文件没动就复用
    - 轻判绿 → 永不升级（绿不需要更贵的证据）
    - 指纹一变立刻回到轻判，不拿旧重判给新文件背书

判词里写 tier，账上能看出这轮到底靠哪档证据下的结论。
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (layered migration)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from proc_io import canonical_json, read_json  # noqa: E402
from paths_hash import text_digest  # noqa: E402  摘要唯一实现

import json
from pathlib import Path

TIERS = ("light", "heavy")


def default_fingerprint(path) -> str:
    """mtime_ns + size：比整文件哈希便宜，改过就变。"""
    if not path:
        return ""
    p = Path(path)
    try:
        st = p.stat()
    except OSError:
        return ""
    return "%d:%d" % (st.st_mtime_ns, st.st_size)


def fingerprint_json(path, drop=("generated",)) -> str:
    """证据 JSON 的哈希：判词变才变，比 blend 的 mtime 稳。

    文件不在 → 返回每次都不同的值：宁可重跑，也不让旧重判给「没有证据」背书。
    """
    import time
    if not path:
        return "none:%d" % time.time_ns()
    p = Path(path)
    try:
        d = read_json(p)
    except (OSError, ValueError):
        return "absent:%d" % time.time_ns()
    if isinstance(d, dict) and drop:
        d = {k: v for k, v in d.items() if k not in drop}
    blob = canonical_json(d, compact=False)
    return text_digest(blob, "sha1")


GREEN = {"PASS", "OK"}


def _green(v) -> bool:
    """UNKNOWN 不算绿：诊断读不出结论时不许冒充通过。"""
    cards = v.get("cards") or []
    return bool(cards) and all(c.get("state") in GREEN for c in cards)


class TieredJudge:
    def __init__(self, tiers, escalate_after: int = 2, fingerprint=None,
                 path=None):
        names = [n for n, _ in tiers]
        for n in names:
            if n not in TIERS:
                raise ValueError("未知判词档：%r（只认 %s）" % (n, "/".join(TIERS)))
        if names != [n for n in TIERS if n in names]:
            raise ValueError("判词档顺序必须是 light → heavy，收到 %r" % (names,))
        self._tiers = [(n, f) for n, f in tiers]
        self._fn = dict(tiers)
        self.escalate_after = max(1, int(escalate_after))
        self.fingerprint = fingerprint or (lambda: default_fingerprint(path))
        self.path = path
        self._red = 0            # 本指纹下轻判连续红次数
        self._fp = None
        self._heavy_cache = None  # (fp, verdict)

    @property
    def has_heavy(self) -> bool:
        return "heavy" in self._fn

    def _run(self, name):
        v = dict(self._fn[name]() or {})
        v["tier"] = name
        return v

    def __call__(self) -> dict:
        fp = self.fingerprint()
        if fp != self._fp:                    # 文件动过：旧证据一律作废
            self._fp = fp
            self._red = 0
            self._heavy_cache = None
        if self._heavy_cache and self._heavy_cache[0] == fp:
            return dict(self._heavy_cache[1])           # 文件没动，直接复用

        if self.has_heavy and self._red >= self.escalate_after:
            # 已判明这轮要升级：别再白跑一遍轻判
            heavy = self._run("heavy")
            self._heavy_cache = (fp, heavy)
            return dict(heavy)

        light = self._run("light")
        if _green(light):
            self._red = 0
            return light
        if not self.has_heavy:
            return light
        self._red += 1
        if self._red <= self.escalate_after:   # 第 escalate_after+1 次红才升级
            return light
        heavy = self._run("heavy")
        self._heavy_cache = (fp, heavy)
        return dict(heavy)

    def invalidate(self):
        self._red = 0
        self._heavy_cache = None


def main(argv=None) -> int:
    """CLI：只打印两档的登记情况（真判词要接具体工具，命令行给不出读数）。"""
    import argparse, json
    ap = argparse.ArgumentParser(prog="tools/weight/judge_tiers.py", description="判词分级（自检）")
    ap.add_argument("--path", default="")
    a = ap.parse_args(argv)
    print(json.dumps({"tiers": list(TIERS), "escalate_after": 2,
                      "fingerprint": default_fingerprint(a.path) if a.path else ""},
                     ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    raise SystemExit(main())
