# -*- coding: utf-8 -*-
"""判词缓存的回归测：指纹必须看得见「审什么」的每一种变化。

钉三个曾经缺的角落（2026-12-07 实测暴露）：
  1. 闸门自己的判据代码改了 → 必须失效。docslint 曾把 `_rigcheck` 漏在指纹外，
     改完 run.py 的判据还在打旧判词（插探针实测：0.28s 命中、探针不出现）。
  2. 新建的空目录 → 必须失效。git 不记空目录，"资产目录刚建还没放件"看不见。
  3. 被 .gitignore 藏起来、但闸门会读的读数（reports/legacy/*.json）→ 必须失效。

断言只用「单仓指纹组件」不用整串 tree_key：隔壁会话会改 HEAD，
整串比对会把别人的提交误读成"我的改动生效了"。
"""
from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import gate_cache as gc  # noqa: E402

ROOT = gc.ROOT


def _dirt(repo: str) -> str:
    p = ROOT / repo
    extra = ["--ignored=matching"] if repo in gc.IGNORED_REPOS else []
    out = gc._git(p, "status", "--porcelain", *extra)
    return hashlib.sha1(out.encode("utf-8")).hexdigest()


def _sig(repo: str) -> tuple[str, str]:
    """(工作树摘要, 顶层目录签名) —— 都是 HEAD 无关的。"""
    return _dirt(repo), gc._dirsig(ROOT / repo)


def test_audit_has_no_gap():
    errs = gc.audit()
    assert not errs, "缓存键自查不过：\n  " + "\n  ".join(errs)
    for g, scope in gc.GATE_SCOPE.items():
        assert "_rigcheck" in scope, f"{g} 的指纹没算判据代码仓 _rigcheck"


def test_gate_code_change_is_visible_to_every_scope():
    """工具仓多一个未跟踪件（=判据代码被动过）→ 每个闸门 scope 都得失效。"""
    probe = HERE / "zz_cachesig_probe.txt"   # 不能叫 _tmp_*：_rigcheck/.gitignore 会吃掉
    before = _dirt("_rigcheck")
    probe.write_text("probe\n", encoding="utf-8")
    try:
        during = _dirt("_rigcheck")
    finally:
        probe.unlink()
    assert during != before, "工具仓脏了，指纹却没变——判据改动会被复用"
    assert _dirt("_rigcheck") == before, "探针删掉后指纹没复原"
    # scope 完整性已由 audit 保证：凡含 _rigcheck 的 scope 都随之失效
    for g, scope in gc.GATE_SCOPE.items():
        assert "_rigcheck" in scope or g == "x", f"{g} 漏了判据代码仓"


def test_empty_dir_is_visible():
    """空目录 git 看不见、盘面看得见，dirsig 必须把它掀翻。"""
    probe = ROOT / "rigcheck-dist" / "zz_空目录探针"
    sig_before = _sig("rigcheck-dist")
    probe.mkdir(exist_ok=False)
    try:
        sig_after = _sig("rigcheck-dist")
        assert sig_after[0] == sig_before[0], "空目录居然进了 git status（测不下去了）"
        assert sig_after[1] != sig_before[1], "空目录没进 dirsig——新资产目录会被判「没变化」"
    finally:
        probe.rmdir()
    assert _sig("rigcheck-dist") == sig_before, "空目录删掉后指纹没复原"


def test_ignored_reading_in_reports_is_visible():
    """reports 里被 ignore 的 json 是 rule 13 的审读对象，藏起来也得进指纹。"""
    legacy = ROOT / "_rigcheck" / "reports" / "legacy"
    if not legacy.is_dir():
        print("· 跳过：没有 reports/legacy")
        return
    probe = legacy / "zz_probe_deform.json"   # reports/.gitignore: *_deform.json
    probe.write_text("{}\n", encoding="utf-8")
    ignored = subprocess.run(["git", "-C", str(legacy.parent), "check-ignore", "-q", str(probe)],
                             capture_output=True).returncode == 0
    try:
        during = _dirt("_rigcheck/reports")
    finally:
        probe.unlink()
    after = _dirt("_rigcheck/reports")
    if not ignored:
        print("· 跳过：该路径没被 ignore，这一条测不出盲区")
        return
    assert during != after, "被 ignore 的读数变化没进指纹"


def test_dirty_content_edit_is_visible():
    """同一批脏文件再改一次内容 → 指纹必须变（2026-12-09 假红的根因）。

    反例现场：`table --write` 之后 `table --check` 仍报 5 块过期、precommit 用旧判词
    拦提交。原因是旧键只摘 status 文本，脏文件内容再变时 status 一个字都不变。
    """
    probe = HERE / "zz_dirtysig_probe.txt"
    probe.write_text("a\n", encoding="utf-8")
    try:
        raw1 = gc._git(HERE, "status", "--porcelain", "-z")
        sig1 = gc._dirty_sig(HERE, raw1)     # 必须在改内容之前摘，否则 stat 到的是新状态
        probe.write_text("bb\n", encoding="utf-8")          # 同一路径、仍是未跟踪，status 不变
        raw2 = gc._git(HERE, "status", "--porcelain", "-z")
        sig2 = gc._dirty_sig(HERE, raw2)
        assert raw1 == raw2, "内容改动居然让 status 文本变了（测不到盲区）"
        assert sig1 != sig2, "脏文件内容改了，_dirty_sig 没变——旧判词会被复用"
    finally:
        probe.unlink()


def _run() -> int:
    from rigcheck_util import ensure_utf8_stdio   # 本件打印 ✓/×，直跑要自带编码兜底（docs/143）
    ensure_utf8_stdio()
    bad = 0
    for fn in (test_audit_has_no_gap, test_gate_code_change_is_visible_to_every_scope,
               test_empty_dir_is_visible, test_ignored_reading_in_reports_is_visible,
               test_dirty_content_edit_is_visible):
        try:
            fn()
            print(f"✓ {fn.__name__}")
        except AssertionError as e:
            bad += 1
            print(f"× {fn.__name__}: {e}")
    print(f"结果：{'全绿' if not bad else f'{bad} 项红'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(_run())
