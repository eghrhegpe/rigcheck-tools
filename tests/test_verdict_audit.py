# -*- coding: utf-8 -*-
"""test_verdict_audit.py — 出口体检的自检：出口表、覆盖判定、死出口能不能被抓到

钉三件事：
  1) 出口表来自 AST，不是人抄的：`_verdict` 有 11 条 return、12 个标签，
     且不能把 `sp.get("verdict")` 的键名当标签（首版就这么错过一次）。
  2) 死出口判定不靠真读数样本量：喂空 corpus 也不能把「网格里有反例」的出口判死。
  3) 判死是真判：把某个输入维度抽掉（split 不再有 PARTIAL），对应的纯出口必须变红。
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools.gate import verdict_audit as va  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

FAIL = []
N = [0]


def eq(name, a, b):
    N[0] += 1
    if a != b:
        FAIL.append(f"{name}: {a!r} != {b!r}")


def ok(name, cond):
    N[0] += 1
    if not cond:
        FAIL.append(name)


# ── 1. 出口表 ────────────────────────────────────────────────────────────────
sites = va.sites()
eq("出口条数", len(sites), 11)
labels = {lab for s in sites for lab in s["labels"]}
want = {"NOT_DELIVERED", "BLOCKED", "S3_PASS", "S3_PASS_WITH_LIMITS", "SPLIT_BLOCKED",
        "PASS_NO_DEFORM", "DEFORM_FAIL_KNOWN", "SPLIT_PARTIAL", "SPLIT_UNKNOWN", "PASS",
        "STAGE_UNKNOWN", "PASS_TIER_NA"}
eq("标签全集", labels, want)
ok("键名 verdict 没被当标签", "verdict" not in labels)
ok("三元出口两支都收到", {"S3_PASS", "S3_PASS_WITH_LIMITS"} <= labels)

# ── 2. 空 corpus 不能凭空判死 ────────────────────────────────────────────────
with tempfile.TemporaryDirectory() as td:
    res = va.audit(Path(td))
eq("空读数根下 corpus_n", res["corpus_n"], 0)
eq("空读数根下没有死出口", [r["line"] for r in res["sites"] if r["dead"]], [])
ok("网格仍覆盖全部出口", all(r["grid_witness"] for r in res["sites"]))

# ── 3. 抽掉一个输入维度，纯出口必须变红 ──────────────────────────────────────
_old = va.SPLITS
va.SPLITS = tuple(s for s in _old if not (isinstance(s, dict) and s.get("verdict") == "PARTIAL"))
try:
    with tempfile.TemporaryDirectory() as td:
        res2 = va.audit(Path(td))
finally:
    va.SPLITS = _old
# 按标签判，不按行号判：每加一个出口行号就会漂，这个台子不该因此重写
dead_sites = [r for r in res2["sites"] if r["dead"]]
dead_labels = {lab for r in dead_sites for lab in r["labels"]}
ok("SPLIT_PARTIAL 纯出口被抓成死出口", "SPLIT_PARTIAL" in dead_labels)
ok("共享出口没过判（PASS_NO_DEFORM 还在）", "PASS_NO_DEFORM" not in dead_labels)
ok("只有那一条死掉", len(dead_sites) == 1)

if FAIL:
    print(f"FAIL {len(FAIL)}")
    for f in FAIL:
        print("  ×", f)
    sys.exit(1)
print(f"PASS {N[0]} 项")

# 成功路径也出结论：上面没退出就走这条（rc 语义不变，只多一行 RESULT）
raise SystemExit(emit_rc(0))
