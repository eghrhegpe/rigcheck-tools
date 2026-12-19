# -*- coding: utf-8 -*-
"""tools/geometry/mutation.py — 注入式反证的守卫：证明「注入真的发生过」。

## 为什么需要它

2026-12-13 自交检测第一次反证：把 `max(bary) > BARY_INSIDE` 改回 `and`，预期测试变红，
**没红**。原因是那行在重构中已经变成 `bx = max(...)`，`str.replace` 静默无操作
——测试照绿，而我在提交信息里写了「反证成立」。

一份假的反证记录比没有反证更糟：它让人以为这里有防线。

## 五步，缺一步就抛

1. **注入前**：`old` 必须在文件里。找不到 = 反证写错了（不是代码变了），必须当场报。
2. **注入后**：文件内容必须真的变了（sha256 不同）。
3. **跑断言**：调用方负责断言「注入后测试必须失败」——本模块不跑测试。
4. **恢复后**：sha256 必须回到注入前。
5. **退出时**：若文件仍是注入态，强制恢复并抛错（工作树不许留残留）。

## 用法

    with mutation.inject("tools/geometry/self_intersect.py", "max(", "min(") as m:
        rc = run_tests()
        assert rc != 0, "注入后测试没红——反证无效"
    # 退出后自动恢复；m.before_sha == m.restored_sha 已在 __exit__ 里断言

不方便用上下文时，用 `verify()` 一次跑完「注入 → 回调 → 恢复」并返回三元组。
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/geometry)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.abspath(__file__)))  # noqa: E402
from proc_io import run_capture  # noqa: E402
from paths_hash import text_digest  # noqa: E402  摘要唯一实现


import contextlib
import io
from pathlib import Path


class MutationError(AssertionError):
    """反证本身无效（目标不存在 / 没改变 / 恢复失败 / 留残留）。"""


class Mutation:
    """一次注入的凭据：注入前后的 sha、以及恢复后的 sha（用于断言）。"""

    def __init__(self, path: Path, before: str, after_sha: str):
        self.path = path
        self.before_sha = text_digest(before)
        self.injected_sha = after_sha
        self.restored_sha = ""

    def assert_injected(self) -> None:
        if self.injected_sha == self.before_sha:
            raise MutationError(f"{self.path.name}：注入前后 sha 相同——注入没有发生")

    def assert_restored(self) -> None:
        if self.restored_sha != self.before_sha:
            raise MutationError(
                f"{self.path.name}：恢复后 sha 与注入前不一致"
                f"（{self.restored_sha[:12]} != {self.before_sha[:12]}）——工作树有残留")


@contextlib.contextmanager
def inject(path, old: str, new: str, *, count: int = 1, encoding: str = "utf-8"):
    """上下文式注入。`old` 必须唯一出现（或显式 count），退出时自动恢复并断言。"""
    p = Path(path)
    before = p.read_text(encoding=encoding)
    n = before.count(old)
    if n == 0:
        raise MutationError(
            f"注入目标不存在于 {p.name}：{old[:70]!r}\n"
            "  → 这是**反证写错了**，不是代码变了。先确认要改的那行现在长什么样，"
            "别把「替换没匹配」当成「代码已修好」。")
    if n != count:
        raise MutationError(
            f"注入目标在 {p.name} 出现 {n} 次，期望 {count} 次：{old[:70]!r}\n"
            "  → 多处命中会让「注入后测试变红」无法归因到你想改的那一处。")
    after = before.replace(old, new, count)
    if after == before:
        raise MutationError(f"{p.name}：替换后内容未变（new 与 old 等价？）")

    m = Mutation(p, before, text_digest(after))
    m.assert_injected()
    p.write_text(after, encoding=encoding)
    try:
        yield m
    finally:
        cur = p.read_text(encoding=encoding)
        if text_digest(cur) != m.before_sha:
            p.write_text(before, encoding=encoding)       # 无条件恢复：哪怕回调里又改过
        m.restored_sha = text_digest(p.read_text(encoding=encoding))
        m.assert_restored()


def verify(path, old: str, new: str, run, *, expect_fail: bool = True):
    """一次性验证：注入 → 跑 `run()` → 恢复。`run` 返回测试的 rc 或布尔。

    返回 (mutation, ok, detail)。ok=False 表示反证无效（而不是「代码有问题」）。
    """
    with inject(path, old, new) as m:
        res = run()
        rc = res if isinstance(res, int) else (0 if res else 1)
        failed = rc != 0
        if expect_fail and not failed:
            return m, False, "注入后测试仍通过——反证无效（可能改的不是关键路径，或断言太弱）"
        if not expect_fail and failed:
            return m, False, "注入后测试失败，但本项期望它不受影响"
    return m, True, "注入生效、测试按预期变化、已恢复"


def main(argv):
    """CLI：tools/geometry/mutation.py <file> <old> <new> -- <cmd...>（跑完恢复，rc=0 表示反证有效）。"""
    import subprocess
    import sys
    if "--" not in argv:
        print("用法：python3 tools/geometry/mutation.py <file> <old> <new> -- <命令…>")
        return 2
    i = argv.index("--")
    path, old, new = argv[1], argv[2], argv[3]
    cmd = argv[i + 1:]
    out = io.StringIO()

    def run():
        r = run_capture(cmd, encoding="utf-8", errors="replace")
        out.write(r.stdout[-2000:] + r.stderr[-1000:])
        return r.returncode

    try:
        m, ok, detail = verify(path, old, new, run)
    except MutationError as e:
        print(f"× 反证无效：{e}")
        return 2
    print(("√ " if ok else "× ") + detail)
    print(f"  before={m.before_sha[:12]} injected={m.injected_sha[:12]} restored={m.restored_sha[:12]}")
    if not ok:
        print("  注入期间输出尾部：\n" + (out.getvalue()[-600:] or "（空）"))
    return 0 if ok else 1


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv))
