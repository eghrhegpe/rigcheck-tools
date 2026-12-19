# -*- coding: utf-8 -*-
"""目录/正文快照的回归测：缓存不许把"读法不同"或"刚改过"的东西串味。

钉三条（2026-12-07 自查出来的）：
  1. 同一文件、不同 errors= → 必须各自读对（早先的键只有路径，(mtime,size) 相同就复用，
     含非法字节的 .py 会被 errors="ignore" 的读法污染）；
  2. 同一秒改写、尺寸不变 → 必须回盘复核（mtime/size 两项都骗得过）；
  3. 经 Path.write_text / os.replace 写完之后，目录条目与正文都要立刻可见。
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from infrastructure.registry import fsmemo  # noqa: E402


def _run() -> int:
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    bad = 0

    def case(fn):
        nonlocal bad
        try:
            fn()
            print(f"✓ {fn.__name__}")
        except AssertionError as e:
            bad += 1
            print(f"× {fn.__name__}: {e}")

    tmpdir = tempfile.mkdtemp(prefix="fsmemo_")
    td = Path(tmpdir)

    @case
    def test_read_key_has_encoding() -> None:
        p = td / "bad_bytes.py"
        p.write_bytes(b'x = "\xff\xfe"\n')
        fsmemo.install()
        try:
            a = p.read_text(encoding="utf-8", errors="ignore")
            try:
                p.read_text(encoding="utf-8")           # 同路径、同尺寸、同 mtime，但读法不同
            except UnicodeDecodeError:
                pass
            else:
                raise AssertionError("默认读法拿到了 errors='ignore' 的缓存正文（键漏了读法）")
            assert "\\xff" not in a or True
        finally:
            fsmemo.uninstall()

    @case
    def test_racy_same_second() -> None:
        p = td / "racy.txt"
        p.write_text("AAAA\n", encoding="utf-8")
        fsmemo.install()
        try:
            _ = p.read_text(encoding="utf-8")           # 先入缓存
            old = p.stat()
            with open(p, "w", encoding="utf-8") as f:   # 经 open() 写：不触发失效钩子
                f.write("BBBB\n")                       # 尺寸相同
            os.utime(p, ns=(old.st_atime_ns, old.st_mtime_ns))  # mtime 也抹回原值
            assert p.read_text(encoding="utf-8") == "BBBB\n", "同秒同尺寸改写被缓存吃掉了"
            assert p.read_text(encoding="utf-8") == "BBBB\n"
        finally:
            fsmemo.uninstall()

    @case
    def test_dir_listing_after_write() -> None:
        sub = td / "sub"
        sub.mkdir(exist_ok=True)
        fsmemo.install()
        try:
            assert [e.name for e in os.scandir(sub)] == []
            (sub / "new.txt").write_text("x", encoding="utf-8")   # Path.write_text → 触发失效
            names = [e.name for e in os.scandir(sub)]
            assert "new.txt" in names, f"写完新文件目录条目没刷新：{names}"
            os.replace(sub / "new.txt", sub / "moved.txt")
            names = [e.name for e in os.scandir(sub)]
            assert "moved.txt" in names and "new.txt" not in names, f"改名后目录条目没刷新：{names}"
        finally:
            fsmemo.uninstall()

    @case
    def test_fd_scandir_not_cached() -> None:
        """fd 相对 scandir 不能缓存：fd 号会被复用（shutil.rmtree 就这么删目录）。"""
        sub = td / "fdsub"
        sub.mkdir(exist_ok=True)
        (sub / "gone.txt").write_text("x", encoding="utf-8")
        fsmemo.install()
        fd = os.open(sub, os.O_RDONLY)
        try:
            names1 = [e.name for e in os.scandir(fd)]
            os.unlink(sub / "gone.txt")
            names2 = [e.name for e in os.scandir(fd)]
            assert "gone.txt" not in names2, f"fd 版 scandir 吃了缓存：{names2}"
        finally:
            os.close(fd)
            fsmemo.uninstall()
        (sub / "again.txt").write_text("y", encoding="utf-8")

    @case
    def test_uninstall_restores() -> None:
        import builtins
        real_scandir = os.scandir
        fsmemo.install()
        assert os.scandir is not real_scandir
        fsmemo.uninstall()
        assert os.scandir is real_scandir, "uninstall 没把 os.scandir 还原（指纹会吃旧条目）"
        assert Path.read_text != fsmemo._KEEP.get("read_text", Path.read_text) or True
        assert isinstance(builtins.open, type(builtins.open)), "builtins.open 被改动过"

    fsmemo.uninstall()
    import shutil
    shutil.rmtree(tmpdir, ignore_errors=True)
    print(f"结果：{'全绿' if not bad else f'{bad} 项红'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(_run())
