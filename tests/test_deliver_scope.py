# -*- coding: utf-8 -*-
"""`deliver --from/--to/--dry-run` 范围重跑的判据。

这个功能最容易出错的地方不是「少跑一步」，是**让少跑的那一步看起来像跑过**：
  1. 跳过的步读盘上旧报告 → 必须打印文件名 + 写盘时间（不许静默复用）
  2. `--to` 停在半路 → 不许固化 asset.json，也不许再碰后面那几步
  3. `--to` 半程成功 → 不许清掉全链的熔断计数（否则熔断被半程成功旁路）
"""
import contextlib
import io
import json
import pathlib
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from deliver import deliver_fuse as df
import run as R

FAILS = []
RUNPY = HERE / "run.py"


def _root():
    return pathlib.Path(tempfile.mkdtemp())


def test_scope_names():
    """认名字不认序号：`1/5` 是打印布局，`--from 3` 有 0/1-based 歧义。"""
    mk = lambda **kw: type("A", (), kw)()
    assert R._deliver_scope(mk()) == (0, 4)
    assert R._deliver_scope(mk(from_step="bind")) == (2, 4)
    assert R._deliver_scope(mk(to_step="gate")) == (0, 1)
    assert R._deliver_scope(mk(from_step="deform", to_step="deform")) == (3, 3)
    assert R._deliver_scope(mk(from_step="BIND")) == (2, 4)      # 大小写不敏感
    for bad in ({"from_step": "3"}, {"from_step": "binds"}, {"to_step": "anims"}):
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                R._deliver_scope(mk(**bad))
        except SystemExit as e:
            assert e.code == 2, e.code
        else:
            raise AssertionError("没报错：%r" % (bad,))


def test_scope_reversed_dies():
    mk = lambda **kw: type("A", (), kw)()
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            R._deliver_scope(mk(from_step="anim", to_step="split"))
    except SystemExit as e:
        assert e.code == 2
    else:
        raise AssertionError("倒序范围没被拒")


def test_plan_three_segments():
    """`--to deform` 时 anim 是「不需要」，不是「复用」——混成一句会让人以为还差一份报告。"""
    tmp = pathlib.Path(tempfile.mkdtemp())
    split = tmp / "a_split.json"
    split.write_text("{}", encoding="utf-8")
    reps = {"split": split, "gate": tmp / "a_gate.json", "bind": tmp / "a_bind.json",
            "deform": tmp / "a_deform.json", "anim": tmp / "a_anim.json"}
    lines = R._scope_plan("a", 3, 3, reps, tmp, "")
    text = "\n".join(lines)
    assert "复用的" not in text and "复用但" not in text
    assert "复用 split：a_split.json（写于" in text, text     # 前置依赖带写盘时间
    assert "复用**但文件不存在**：a_gate.json" in text, text
    assert "anim    不需要（停在 deform）" in text, text
    assert "deform  跑" in text, text
    assert "不固化 asset.json" in text, text


def test_plan_full_chain():
    tmp = pathlib.Path(tempfile.mkdtemp())
    reps = {k: tmp / ("a_%s.json" % k) for k in R.DELIVER_STEPS}
    text = "\n".join(R._scope_plan("a", 0, 4, reps, tmp, ""))
    assert text.count(" 跑") == 5, text
    assert "复用" not in text and "不需要" not in text, text
    assert "固化 asset.json" in text, text


def test_fuse_scope_isolated():
    """半程成功不许清全链计数——这是熔断被旁路的那条缝。"""
    r = _root()
    for _ in range(3):
        df.record(r, "ch_a", "h1", 2, "full")
    ok, n = df.check(r, "ch_a", "h1", "full")
    assert not ok and n == 3, (ok, n)

    df.record(r, "ch_a", "h1", 0, "gate..gate")      # 半程成功
    ok, n = df.check(r, "ch_a", "h1", "full")
    assert not ok and n == 3, ("半程成功把全链计数清了", ok, n)

    ok, n = df.check(r, "ch_a", "h1", "gate..gate")
    assert ok and n == 0, (ok, n)                    # 自己那段确实清了


def test_fuse_half_scope_independent():
    r = _root()
    for _ in range(3):
        df.record(r, "ch_a", "h1", 2, "bind..anim")
    ok, n = df.check(r, "ch_a", "h1", "bind..anim")
    assert not ok and n == 3, (ok, n)
    ok, n = df.check(r, "ch_a", "h1", "full")
    assert ok and n == 0, ("半程的红串到了全链", ok, n)   # 全链没失败过，不该被挡


def test_fuse_full_success_clears_all():
    r = _root()
    df.record(r, "ch_a", "h1", 2, "bind..anim")
    df.record(r, "ch_a", "h1", 2, "full")
    df.record(r, "ch_a", "h1", 0, "full")            # 全链通了：这份代码在这个件上没问题
    for sc in ("full", "bind..anim"):
        ok, n = df.check(r, "ch_a", "h1", sc)
        assert ok and n == 0, (sc, ok, n)
    assert "ch_a" not in df._load(r), df._load(r)


def test_fuse_legacy_state_tolerated():
    """旧状态文件没有 scope 那一层——读出来当零，不许 KeyError/崩。"""
    r = _root()
    p = r / df.STATE_REL
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"ch_a": {"chash": "h1", "rc": 2, "count": 3}}), encoding="utf-8")
    ok, n = df.check(r, "ch_a", "h1", "full")
    assert ok and n == 0, (ok, n)
    df.record(r, "ch_a", "h1", 2, "full")
    assert df.check(r, "ch_a", "h1", "full")[1] == 1


def test_fuse_scope_in_explain():
    msg = df.explain("ch_a", 3, "h1", "bind..anim")
    assert "bind..anim" in msg and "全链计数另算" in msg, msg
    assert "bind..anim" not in df.explain("ch_a", 3, "h1", "full")


def test_dry_run_subprocess():
    """真跑 CLI：dry-run 一行脚本都不启动，且三种分段写法都打对。"""
    tmp = pathlib.Path(tempfile.mkdtemp())
    blend = tmp / "a.blend"
    glb = tmp / "a.glb"
    blend.write_bytes(b"")
    glb.write_bytes(b"")
    base = [sys.executable, str(RUNPY), "deliver", "--dry-run",
            "--asset", "ch_zz_probe", "--blend", str(blend), "--glb", str(glb),
            "--out", str(tmp / "o.json")]
    env = {"RIGCHECK_NO_FUSE": "1", "PATH": "/usr/bin:/bin",
           "HOME": str(tmp), "LANG": "C.UTF-8"}

    p = subprocess.run(base, capture_output=True, text=True, env=env, cwd=str(tmp), timeout=180)
    assert p.returncode == 0, (p.returncode, p.stdout[-800:], p.stderr[-800:])
    assert p.stdout.count(" 跑") == 5, p.stdout

    p = subprocess.run(base + ["--from", "bind"], capture_output=True, text=True,
                       env=env, cwd=str(tmp), timeout=180)
    assert p.returncode == 0, (p.returncode, p.stderr[-500:])
    assert "复用**但文件不存在**" in p.stdout, p.stdout

    p = subprocess.run(base + ["--from", "deform", "--to", "deform"], capture_output=True,
                       text=True, env=env, cwd=str(tmp), timeout=180)
    assert p.returncode == 0, (p.returncode, p.stderr[-500:])
    assert "anim    不需要（停在 deform）" in p.stdout, p.stdout
    assert "不固化 asset.json" in p.stdout, p.stdout


CASES = [("范围名字解析", test_scope_names),
         ("倒序范围被拒", test_scope_reversed_dies),
         ("计划表三段", test_plan_three_segments),
         ("计划表全链", test_plan_full_chain),
         ("熔断范围隔离", test_fuse_scope_isolated),
         ("半程红不串全链", test_fuse_half_scope_independent),
         ("全链成功清全部", test_fuse_full_success_clears_all),
         ("旧状态兼容", test_fuse_legacy_state_tolerated),
         ("提示里带范围", test_fuse_scope_in_explain),
         ("dry-run 真跑 CLI", test_dry_run_subprocess)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try:
            fn()
            print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e))
            bad += 1
    print("范围重跑 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
