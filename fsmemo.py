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
from pathlib import Path

_REAL_SCANDIR = os.scandir
_REAL_LISTDIR = os.listdir
_DIR: dict[str, list] = {}
INSTALLED = False
STATS = {"scandir": 0, "scandir_miss": 0, "listdir": 0, "listdir_miss": 0}


def _key(path) -> str:
    try:
        return os.path.abspath(os.fspath(path))
    except TypeError:
        return str(path)


def invalidate(path) -> None:
    _DIR.clear()          # 最省心的失效：整表清空（体检内写盘次数个位数）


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
    STATS["scandir"] += 1
    k = _key(path)
    hit = _DIR.get(k + "\0scan")
    if hit is None:
        hit = list(_REAL_SCANDIR(path))     # DirEntry 自带 stat 缓存，跨检查复用很划算
        _DIR[k + "\0scan"] = hit
        STATS["scandir_miss"] += 1
    return _Scan(hit)


def _listdir(path="."):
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

    Path.write_text = write_text
    Path.write_bytes = write_bytes
    Path.unlink = unlink
    Path.mkdir = mkdir
    INSTALLED = True


def summary() -> str:
    return (f"fsmemo：scandir {STATS['scandir']} 次（真读 {STATS['scandir_miss']}）"
            f" / listdir {STATS['listdir']} 次（真读 {STATS['listdir_miss']}）")
