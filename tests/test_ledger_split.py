# -*- coding: utf-8 -*-
"""台账拆分后的不变量（2026-12-11）。

背景：`rigcheck_tools.py` 曾是 1,819 行、日改 50 次的单点——因为**所有新登记都是
`TOOLS["x"] = {...}` 这种追加语句，永远落在同一文件末尾**。
现在尾部追加区搬进 `ledger/appended.py`，字面量区留原处，`TOOLS` 仍是唯一出口。

本文件守五件事：
1. `TOOLS` 至少 500 条（拆分不能悄悄丢数据）；
2. 每条都有 file / purpose（purpose 是给人看的，缺了等于没登记）；
   2b. 有 `__main__` 的脚本不许写 runner=None——那等于把能跑的登记成跑不了；
3. `ledger.appended.apply` 是从空字典可重放的纯函数（顺序与内容都可复算）；
4. **`rigcheck_tools.py` 不许再长回去**——行数超过 1,350 就是有人又把追加塞进字面量区了。
"""
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
if not (HERE / "rigcheck_tools.py").is_file():
    HERE = HERE.parent

if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from infrastructure.registry import ledger_appended  # noqa: E402
import rigcheck_tools as RT  # noqa: E402

MAX_MAIN_LINES = 1350


def case_size():
    return len(RT.TOOLS) >= 500


def case_fields():
    """runner=None 是合法值（纯库），所以只要求 file / purpose 在。"""
    miss = [k for k, v in RT.TOOLS.items() if not v.get("file") or not v.get("purpose")]
    if miss:
        print("    缺字段:", miss[:5])
        return False
    return True


def case_runnable_not_marked_lib():
    """有 `__main__` 的脚本，账上不许写 runner=None。

    这条是从现场长出来的：`batch_shots_backfill` / `hot_sidecar_backfill` / `frame_worst` /
    `apply_align_card` 四个都能直跑，但账上 runner=None（=纯库），于是 `run.py tools`
    把它们当库、`toollint` 也不查它们的宿主与退出码——能跑的东西被登记成跑不了。
    """
    bad = []
    for k, v in RT.TOOLS.items():
        if v.get("runner") is not None:
            continue
        f = pathlib.Path(v["file"])
        if not f.is_file():
            f = HERE / "tests" / f.name
        if f.is_file() and "__main__" in f.read_text(encoding="utf-8", errors="ignore"):
            bad.append(k)
    if bad:
        print("    有 __main__ 却记成纯库:", bad[:5])
    return not bad


def case_appended_replayable():
    """从空字典重放一遍追加区，应与 TOOLS 里那部分完全一致。"""
    fresh = {}
    ledger_appended.apply(fresh)
    a = {k: v for k, v in RT.TOOLS.items() if k in fresh}
    return a == fresh and len(fresh) > 100


def _literal_zone_lines():
    """`TOOLS = {` 到它闭合的 `}` 有多少行。

    为什么量这一段、不量整文件：1350 是给"字面量区"定的——当时整文件 ≈ 字面量区。
    现在整文件还包含头部逻辑与 ledger_appended 再导出（约 97 行），再导出每增一条台账
    都会占一行，直接量整文件等于把"再导出"也算成"追加搬回来了"，量错对象。
    （先搬 PUBLIC_LAYER、再把两条新件送回 apply 后实测：字面量区 1266 行，整文件 1363。）
    """
    src = (HERE / "rigcheck_tools.py").read_text(encoding="utf-8").splitlines()
    start = next(i for i, l in enumerate(src) if l.startswith("TOOLS = {"))
    depth = 0
    for i in range(start, len(src)):
        depth += src[i].count("{") - src[i].count("}")
        if depth == 0 and i > start:
            return i - start + 1
    raise AssertionError("TOOLS 字面量区没有闭合")


def case_main_not_growing():
    """结构护栏：追加区不许搬回字面量区。"""
    zone = _literal_zone_lines()
    total = len((HERE / "rigcheck_tools.py").read_text(encoding="utf-8").splitlines())
    if zone > MAX_MAIN_LINES:
        print(f"    TOOLS 字面量区 {zone} 行 > {MAX_MAIN_LINES}（整文件 {total}）："
              f"新条目请写进 ledger_appended.apply")
    return zone <= MAX_MAIN_LINES


CASES = [("台账规模 ≥ 500", case_size),
         ("每条都有 file/purpose", case_fields),
         ("能直跑的不许记成纯库", case_runnable_not_marked_lib),
         ("追加区可从空字典重放", case_appended_replayable),
         ("rigcheck_tools.py 不再长回去", case_main_not_growing)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        ok = fn()
        print(("  OK " if ok else "  FAIL ") + name)
        bad += 0 if ok else 1
    print("台账拆分不变量 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    raise SystemExit(1 if bad else 0)
