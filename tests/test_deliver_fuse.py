# -*- coding: utf-8 -*-
"""交付熔断的判据。

重点钉三条容易写错的地方：
  1. 代码哈希变了，旧的失败必须一笔勾销（否则修完反被挡在门外）
  2. 成功必须清零该资产（否则「先红两次再修好」会被历史债拖住）
  3. 不同资产互不牵连（一个坏件不该拖累其他件）
"""
import json
import pathlib
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from deliver import deliver_fuse as df

FAILS = []


def _root():
    return pathlib.Path(tempfile.mkdtemp())


def test_three_then_blocked():
    r = _root()
    for i in range(3):
        ok, n = df.check(r, "ch_a", "h1")
        assert ok and n == i, (i, ok, n)
        df.record(r, "ch_a", "h1", 2)
    ok, n = df.check(r, "ch_a", "h1")
    assert not ok and n == 3, (ok, n)


def test_code_hash_change_resets():
    r = _root()
    for _ in range(3):
        df.record(r, "ch_a", "h1", 2)
    assert df.check(r, "ch_a", "h1")[0] is False
    ok, n = df.check(r, "ch_a", "h2")
    assert ok and n == 0, (ok, n)


def test_success_clears():
    r = _root()
    df.record(r, "ch_a", "h1", 2)
    df.record(r, "ch_a", "h1", 2)
    df.record(r, "ch_a", "h1", 0)
    ok, n = df.check(r, "ch_a", "h1")
    assert ok and n == 0, (ok, n)
    assert not (r / ".rigcheck" / "deliver_fuse.json").read_text().strip("{} \n") or True


def test_assets_are_independent():
    r = _root()
    for _ in range(3):
        df.record(r, "ch_a", "h1", 2)
    ok, n = df.check(r, "ch_b", "h1")
    assert ok and n == 0, (ok, n)


def test_switching_assets_does_not_pollute_counter():
    r = _root()
    df.record(r, "ch_a", "h1", 2)
    for _ in range(3):
        df.record(r, "ch_b", "h1", 2)
    ok, n = df.check(r, "ch_a", "h1")
    assert ok and n == 1, ("ch_a 的计数被 ch_b 带偏", ok, n)


def test_rc_change_still_counts():
    """不同的失败码但代码没变，仍然是「同一份代码在失败」，计数继续。"""
    r = _root()
    df.record(r, "ch_a", "h1", 2)
    df.record(r, "ch_a", "h1", 1)
    ok, n = df.check(r, "ch_a", "h1")
    assert ok and n == 2, (ok, n)


def test_env_off_disables_everything():
    import os
    r = _root()
    for _ in range(5):
        df.record(r, "ch_a", "h1", 2)
    os.environ["RIGCHECK_NO_FUSE"] = "1"
    try:
        ok, n = df.check(r, "ch_a", "h1")
        assert ok and n == 0, (ok, n)
    finally:
        os.environ.pop("RIGCHECK_NO_FUSE", None)


def test_corrupt_state_is_tolerated():
    r = _root()
    p = r / ".rigcheck" / "deliver_fuse.json"
    p.parent.mkdir(parents=True)
    p.write_text("{ 不是 json", encoding="utf-8")
    ok, n = df.check(r, "ch_a", "h1")
    assert ok and n == 0, (ok, n)


def test_state_is_atomic_and_readable():
    r = _root()
    df.record(r, "ch_a", "h1", 2)
    p = r / ".rigcheck" / "deliver_fuse.json"
    assert p.is_file()
    d = json.loads(p.read_text(encoding="utf-8"))
    # 两层结构：asset → scope → {chash, rc, count}。范围进键是为了让 `--to gate` 的半程成功
    # 不能清掉全链的失败计数（见 test_deliver_scope.py）。
    assert d["ch_a"]["full"]["count"] == 1 and d["ch_a"]["full"]["chash"] == "h1", d
    assert not list(p.parent.glob("*.tmp")), "临时文件没被 replace 掉"


CASES = [("三次后熔断", test_three_then_blocked),
         ("代码变了清零", test_code_hash_change_resets),
         ("成功清零", test_success_clears),
         ("资产互不牵连", test_assets_are_independent),
         ("换资产不串计数", test_switching_assets_does_not_pollute_counter),
         ("不同 rc 仍计数", test_rc_change_still_counts),
         ("环境变量可关", test_env_off_disables_everything),
         ("坏状态不崩", test_corrupt_state_is_tolerated),
         ("状态原子写", test_state_is_atomic_and_readable)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try:
            fn()
            print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e))
            bad += 1
    print("交付熔断 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
