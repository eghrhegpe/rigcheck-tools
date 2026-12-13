#!/usr/bin/env python3
"""判据变异探针：给每条判据一个**确定违规**的输入，断言它必须叫。

## 为什么需要这个

654 条 TOOLS / 30 项判据 / 423 个测试，但从没有一条记录说明「哪条判据真的命中过」。
判据从不报错有三种完全不同的原因：

  (a) 没违规            —— 健康
  (b) 已空跑            —— `here.glob("*.py")` 扫不到东西、`is_file()` 恒假、路径搬走后
                           `return []` 静默 skip。尺子还在，但量的是空气。
  (c) 判据写反          —— 条件反了 / 豁免正则吃掉了全部命中

`test_toollint_banner` 那次就是 (b)：`bind_gate.py` 移到 `bind/bind_gate.py` 之后整条判据
静默跳过，靠人肉发现的。**通过率与有效率不是同一个指标**——本探针量的是有效率。

## 它只回答一个问题

「给一条确定违规的输入，这条判据会不会叫？」

它**不**回答「判据覆盖得够不够」。判据在本探针通过，只说明这条判据不是死的。

## 不跑也算数

需要 bpy / 需要账仓快照 / 需要 git 历史的判据，在空目录上本就无从谈起，显式记 SKIP
并写明原因，**不计入通过**。任何「我不知道」都必须显式报告，不许冒充 PASS。

## 用法

    python3 gate_mutation_probe.py                    # 全跑
    python3 gate_mutation_probe.py --only except_pass  # 单跑一条
    python3 gate_mutation_probe.py --json out.json     # 另存机器可读结果

退出码：0 = 全部命中或合法 SKIP；1 = 有判据没叫（或有异常）。
"""
from __future__ import annotations

import argparse
import json as _json
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# ── 坏例表 ────────────────────────────────────────────────────────────────
# 每项：rule=名字（同时作坏例文件名）、fn=toollint_rules 里的函数、desc、body，
#       expect="hit"（有命中）| "clean"（不该命中，用于反例）
CASES: list[dict] = []


def case(rule: str, fn: str, desc: str, body: str, expect: str = "hit",
         skip: str = "", files: dict | None = None, name: str = "") -> None:
    """`name` 覆盖坏例文件名（默认 `_mutprobe_<rule>.py`）——判据按 `test_*.py` 筛的必须用它。"""
    CASES.append(dict(rule=rule, fn=fn, desc=desc, body=body, expect=expect,
                      skip=skip, files=files or {},
                      name=name or f"_mutprobe_{rule}.py"))


# 规则 26：except X: pass
case("except_pass", "check_except_pass",
     "窄类型 except 里只有 pass",
     'def f():\n    try:\n        x = int("a")\n    except ValueError:\n        pass\n')

# 规则 27：json.dump(obj, open(p,"w"))
case("inline_json_dump", "check_inline_json_dump",
     "json.dump 直接写 open(...) 的句柄（非 atomic）",
     'import json\n\ndef f():\n'
     '    with open("a.json", "w", encoding="utf-8") as fp:\n'
     '        json.dump({}, open("b.json", "w"))\n')

# 规则 28：open() 不在 with 里
case("open_without_with", "check_open_without_with",
     "裸 open 调用点不在 with 内",
     'def f():\n    return open("a.txt").read()\n')

# 规则 30：文本 open 无 encoding
case("open_no_encoding", "check_open_no_encoding",
     'open(p, "r") 不带 encoding',
     'def f():\n    with open("a.txt", "r") as fp:\n        return fp.read()\n')

# 规则 29：重复 def
case("dead_defs", "check_dead_defs",
     "同一模块里同名 def 定义两次（前一个永远不可达）",
     'def f():\n    return 1\n\n\ndef f():\n    return 2\n')

# 规则 20：死兜底
case("dead_fallback", "check_dead_fallback",
     "seq[0] or cand[0]：左空先抛 IndexError，右半永不求值",
     'def f(a, b):\n    return (a[0] or b[0])\n')

# 规则 21：多边形面积对全部顶点对求和
case("polygon_area_fan", "check_polygon_area_fan",
     "双层 for + range(i+1, len(pts)) + cross(...)：把对角线项也算进面积",
     'def area(pts):\n    s = 0.0\n'
     '    for i in range(len(pts)):\n'
     '        for j in range(i + 1, len(pts)):\n'
     '            s += np.cross(pts[i], pts[j])\n'
     '    return s\n',
     files={"dummy_helper.py": "def cross(a, b):\n    return a[0] * b[1] - a[1] * b[0]\n"})

# 规则 22：固定 .tmp 名喂给 os.replace
case("atomic_tmp_unique", "check_atomic_tmp_unique",
     '固定 "x.tmp" 当临时名再用 os.replace：并发写同一目标互踩',
     'import os\n\ndef save(p, s):\n'
     '    tmp = p + ".tmp"\n'
     '    with open(tmp, "w", encoding="utf-8") as fp:\n'
     '        fp.write(s)\n'
     '    os.replace(tmp, p)\n')

# 规则 24：except Exception 后仅 pass（静默吞未知异常）
case("silent_broad_except", "check_silent_broad_except",
     "except Exception: pass —— 未知异常降级成「看起来正常」",
     'def f():\n    try:\n        g()\n    except Exception:\n        pass\n')

# 规则 19：test_*.py 的 __main__ 不把失败码传出去
case("test_exit_code", "check_test_exit_code",
     "__main__ 里只跑不收尾（没有 sys.exit / unittest.main）",
     'if __name__ == "__main__":\n    run_all()\n',
     name="test_mutprobe_exit.py")

# 已知盲区（expect=gap）：判据识别形态窄于缺陷形态，坏例不命中是**已知**的。
# 不记为失败（否则闸门永远红），也不记为通过——它进 GAP 清单，逼人决定补判据还是接受窄化。
case("polygon_area_bare_cross", "check_polygon_area_fan",
     "裸调用 cross(...)（from numpy import cross）：判据只认 xx.cross()，此处漏判",
     'from numpy import cross\n\ndef area(pts):\n    s = 0.0\n'
     '    for i in range(len(pts)):\n'
     '        for j in range(i + 1, len(pts)):\n'
     '            s += cross(pts[i], pts[j])\n'
     '    return s\n',
     expect="gap")

# 反例：干净文件必须不命中（防判据「无条件报红」）
case("_clean_open_ok", "check_open_without_with",
     "clean：open 在 with 里，不该命中",
     'def f():\n    with open("a.txt", encoding="utf-8") as fp:\n        return fp.read()\n',
     expect="clean")

case("_clean_except_ok", "check_except_pass",
     "clean：except 里 return，不是 pass，不该命中",
     'def f():\n    try:\n        return 1\n    except ValueError:\n        return 0\n',
     expect="clean")

case("_clean_encoding_ok", "check_open_no_encoding",
     "clean：带了 encoding，不该命中",
     'def f():\n    with open("a.txt", "r", encoding="utf-8") as fp:\n        return fp.read()\n',
     expect="clean")

# 需要外部环境的判据：显式 SKIP，写清原因，不计通过
case("hardcoded_asset_name", "check_hardcoded_asset_name",
     "代码字面量里出现资产名（需要账仓快照才能枚举资产名）",
     'X = "char_lian_default"\n',
     skip="需要 reports/ 账仓快照解析出资产名；空目录上 asset_names() 返回空，判据按设计自跳过")


def _hit(res, badname: str) -> bool:
    """判据返回 list of tuple / dict(new=...) 两种形态，都取第一列比文件名。"""
    if res is None:
        return False
    if isinstance(res, dict):
        res = res.get("new") or []
    if not isinstance(res, (list, tuple)):
        return False
    for x in res:
        if x and str(x[0]) == badname:
            return True
    return False


def run_case(c: dict, fn_obj=None) -> dict:
    """`fn_obj` 用于自证测试注入假判据（不碰 toollint_rules 真身）。"""
    out = dict(rule=c["rule"], fn=c["fn"], desc=c["desc"], expect=c["expect"],
               ok=False, skip=c["skip"], ms=0.0, detail="")
    if c["skip"]:
        out["ok"] = True
        out["skip"] = c["skip"]
        return out

    import toollint_rules as R
    fn = fn_obj if fn_obj is not None else getattr(R, c["fn"], None)
    if fn is None:
        out["detail"] = f"toollint_rules 里没有 {c['fn']}"
        return out

    badname = c["name"]
    tmp = Path(tempfile.mkdtemp(prefix="mutprobe_"))
    try:
        (tmp / badname).write_text(c["body"], encoding="utf-8")
        for name, text in c["files"].items():
            (tmp / name).write_text(text, encoding="utf-8")
        t = time.perf_counter()
        try:
            res = fn(tmp)
        except Exception:                          # noqa: BLE001 —— 探针本身要报，不吞
            out["ms"] = (time.perf_counter() - t) * 1000
            out["detail"] = "判据抛异常：" + traceback.format_exc(limit=2).strip().splitlines()[-1]
            return out
        out["ms"] = (time.perf_counter() - t) * 1000
        hit = _hit(res, badname)
        if c["expect"] == "hit":
            out["ok"] = hit
            out["detail"] = "" if hit else "坏例未命中（判据可能已空跑或写反）"
        elif c["expect"] == "gap":
            out["ok"] = True
            if hit:
                out["detail"] = "判据已覆盖该形态，可把本项从 gap 升为 hit"
            else:
                out["detail"] = "已知盲区（判据识别形态窄于缺陷形态）"
        else:
            out["ok"] = not hit
            out["detail"] = "" if not hit else "干净输入被误报"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="判据变异探针")
    ap.add_argument("--only", default="", help="只跑名字含该子串的用例")
    ap.add_argument("--json", default="", help="结果另存为 JSON")
    ap.add_argument("-q", "--quiet", action="store_true", help="只打表格与总判词")
    a = ap.parse_args(argv[1:])

    picked = [c for c in CASES if a.only in c["rule"]] if a.only else list(CASES)
    if not picked:
        print(f"没有匹配 {a.only!r} 的用例")
        return 1

    t0 = time.perf_counter()
    rows = [run_case(c) for c in picked]
    total = time.perf_counter() - t0

    if not a.quiet:
        print(f"{'判据':<26}{'用例':<26}{'预期':<8}{'实测':<8}{'耗时':>8}  说明")
        print("-" * 104)
    for r in rows:
        got = "SKIP" if r["skip"] else ("命中" if r["ok"] and r["expect"] == "hit" else
                                        "未命中" if r["expect"] == "hit" else
                                        "盲区" if r["expect"] == "gap" else
                                        "干净")
        if not r["ok"]:
            got = "✗ 失败"
        print(f"{r['fn']:<26}{r['rule']:<26}{r['expect']:<8}{got:<8}{r['ms']:>7.0f}ms  {r['detail']}")

    bad = [r for r in rows if not r["ok"]]
    skipped = [r for r in rows if r["skip"]]
    gaps = [r for r in rows if r["expect"] == "gap" and not r["skip"]]
    hits_n = len([r for r in rows if r["ok"] and r["expect"] == "hit" and not r["skip"]])
    print()
    print(f"判据变异探针：{hits_n} 命中 / {len(bad)} 失败 / {len(gaps)} 已知盲区 / "
          f"{len(skipped)} SKIP，{total:.1f}s")
    if skipped:
        print("SKIP（不计通过，只记原因）：")
        for r in skipped:
            print(f"  - {r['rule']}: {r['skip']}")
    if gaps:
        print("已知盲区（判据抓不到，待决定补判据或接受窄化）：")
        for r in gaps:
            print(f"  - {r['rule']}（{r['fn']}）：{r['desc']}")
    if bad:
        print("失败项：")
        for r in bad:
            print(f"  - {r['rule']}（{r['fn']}）：{r['detail']}")

    if a.json:
        Path(a.json).write_text(_json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
