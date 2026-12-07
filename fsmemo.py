# -*- coding: utf-8 -*-
"""fsmemo.py — 一次体检内，目录只读一遍（进程内目录快照）。

doctor 里 docslint / layout / table / backup_manifest / critique / status 各自把
同一棵 3227 文件的树再走一遍（单次 os.walk 实测 4.1s，六次就是 24s+）。
这里只缓存**目录条目**（名字 + 目录标志），不缓存文件内容：
内容变了不影响条目，只有增/删/改名才需要失效——而体检链里几乎都是读，
写只发生在 status.json / manifest 这类既有文件名上。

失效策略（保守）：写入/建删/改名时，把**该路径的父目录**踢出缓存。
不缓存 stat 结果之外的东西，判据仍按盘面走。
"""
from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path

_TMP_ROOT = tempfile.gettempdir()


def _is_tmp(path) -> bool:
    """临时目录不进快照：TemporaryDirectory 清理时自己就 rmtree，缓存条目会让它 rmdir 失败。"""
    try:
        return _key(path).startswith(_TMP_ROOT)
    except Exception:
        return False

_REAL_SCANDIR = os.scandir
_REAL_LISTDIR = os.listdir
_DIR: dict[str, list] = {}
# 键必须带读法参数：同一份含非法字节的 .py，errors="ignore" 与默认读出的正文不同
# （toollint 自己的读缓存键就是 (path, args, kwargs)，这里跟它对齐）
_TEXT: dict[tuple, tuple[int, int, str]] = {}   # (path, args, kwargs) → (mtime_ns, size, 正文)
RACY = 2.0                                       # 改写后 2s 内一律回盘复核
INSTALLED = False
STATS = {"scandir": 0, "scandir_miss": 0, "listdir": 0, "listdir_miss": 0}


def _key(path) -> str:
    try:
        return os.path.abspath(os.fspath(path))
    except TypeError:
        return str(path)


def invalidate(path=None) -> None:
    """失效只影响被写的那条（和它的父目录），不做整表清空。

    踩过的坑：viewer_js_syntax 为 `node --check` 写 35 个临时 .mjs，早先的整表清空
    把前面检查暖好的目录快照全扔掉 → backup_manifest 又冷走一遍 4.6s。
    """
    if path is None:
        _DIR.clear()
        _TEXT.clear()
        return
    p = _key(path)
    for kk in [kk for kk in _TEXT if kk[0] == p]:      # 同一路径的多种读法一起失效
        _TEXT.pop(kk, None)
    for d in (os.path.dirname(p), p):                 # 父目录（改名/增删）+ 自身（mkdir）
        _DIR.pop(d + "\0scan", None)
        _DIR.pop(d + "\0list", None)


def _text_key(path, a, kw):
    return (_key(path), a, tuple(sorted(kw.items())))


class _Scan:
    """scandir 的返回值同时要能 `with ... as it:`（pathlib 就这么用），游标每次新建。"""
    __slots__ = ("_items", "_i")

    def __init__(self, items):
        self._items = items
        self._i = 0

    def __iter__(self):
        return self

    def __next__(self):
        if self._i >= len(self._items):
            raise StopIteration
        self._i += 1
        return self._items[self._i - 1]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def close(self):
        self._i = len(self._items)


def _scandir(path="."):
    # fd 相对调用（shutil.rmtree 在 Linux 上就这么删）不能缓存：fd 号会被复用，按 "3" 记事会串味
    if isinstance(path, int) or _is_tmp(path):
        return _REAL_SCANDIR(path)
    STATS["scandir"] += 1
    k = _key(path)
    hit = _DIR.get(k + "\0scan")
    if hit is None:
        hit = list(_REAL_SCANDIR(path))     # DirEntry 自带 stat 缓存，跨检查复用很划算
        _DIR[k + "\0scan"] = hit
        STATS["scandir_miss"] += 1
    return _Scan(hit)


def _listdir(path="."):
    if isinstance(path, int) or _is_tmp(path):
        return _REAL_LISTDIR(path)
    STATS["listdir"] += 1
    k = _key(path)
    hit = _DIR.get(k + "\0list")
    if hit is None:
        hit = _REAL_LISTDIR(path)
        _DIR[k + "\0list"] = hit
        STATS["listdir_miss"] += 1
    return list(hit)


def install() -> None:
    """装上快照层，并把写类动作接到失效上。重复调用无副作用。"""
    global INSTALLED
    if INSTALLED:
        return
    os.scandir = _scandir
    os.listdir = _listdir

    _rt = Path.read_text
    _wt = Path.write_text
    _wb = Path.write_bytes
    _unlink = Path.unlink
    _mkdir = Path.mkdir

    def write_text(self, *a, **k):
        invalidate(self.parent)
        return _wt(self, *a, **k)

    def write_bytes(self, *a, **k):
        invalidate(self.parent)
        return _wb(self, *a, **k)

    def unlink(self, *a, **k):
        invalidate(self.parent)
        return _unlink(self, *a, **k)

    def mkdir(self, *a, **k):
        invalidate(self.parent)
        return _mkdir(self, *a, **k)

    _replace, _remove, _rename = os.replace, os.remove, os.rename

    def replace(src, dst, **kw):
        invalidate(src)
        invalidate(dst)
        return _replace(src, dst, **kw)

    def remove(path, **kw):
        invalidate(path)
        return _remove(path, **kw)

    def rename(src, dst, **kw):
        invalidate(src)
        invalidate(dst)
        return _rename(src, dst, **kw)

    def read_text(self, *a, **k):
        if _is_tmp(self):
            return _rt(self, *a, **k)
        # 键 = (路径, 读法) + (mtime_ns, size)；racy 窗口内回盘（挡"同一秒改写、尺寸不变"）
        try:
            st = os.stat(self)
        except OSError:
            return _rt(self, *a, **k)
        kk = _text_key(self, a, k)
        hit = _TEXT.get(kk)
        if hit and hit[0] == st.st_mtime_ns and hit[1] == st.st_size \
                and time.time() - st.st_mtime > RACY:
            return hit[2]
        txt = _rt(self, *a, **k)
        _TEXT[kk] = (st.st_mtime_ns, st.st_size, txt)
        return txt

    for attr in ("read_text", "write_text", "write_bytes", "unlink", "mkdir"):
        _KEEP[attr] = getattr(Path, attr)
    _KEEP["os.replace"], _KEEP["os.remove"], _KEEP["os.rename"] = _replace, _remove, _rename
    Path.read_text = read_text
    Path.write_text = write_text
    Path.write_bytes = write_bytes
    Path.unlink = unlink
    Path.mkdir = mkdir
    os.replace, os.remove, os.rename = replace, remove, rename
    INSTALLED = True


_KEEP = {}


def uninstall() -> None:
    """还原原函数：飞出去的指纹必须按干净盘面算，不能吃缓存里的旧条目。"""
    global INSTALLED
    if not INSTALLED:
        return
    os.scandir = _REAL_SCANDIR
    os.listdir = _REAL_LISTDIR
    for attr, val in _KEEP.items():
        if attr.startswith("os."):
            setattr(os, attr[3:], val)
        else:
            setattr(Path, attr, val)
    _KEEP.clear()
    _DIR.clear()
    _TEXT.clear()
    INSTALLED = False


def summary() -> str:
    return (f"fsmemo：scandir {STATS['scandir']} 次（真读 {STATS['scandir_miss']}）"
            f" / listdir {STATS['listdir']} 次（真读 {STATS['listdir_miss']}）")
