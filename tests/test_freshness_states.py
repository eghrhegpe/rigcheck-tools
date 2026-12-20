# -*- coding: utf-8 -*-
"""test_freshness_states.py — 读数新鲜度的六个状态（docs/1067）

原来只有 `rev_skew`：判据版本不一致就一句「旧判据读数」。可版本差有两种性质——
只是修 bug/调阈值，和把某个指标换了含义（r2 的 sheet 从体积改厚度）。后者不是"旧"，
是"不可比"，页面上必须说清楚。

本文件先用假报告把六态钉住，再接真源件验一条 fresh。
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools.part import part_peek    # noqa: E402
from variant.variant_select import FRESH_STATES, readout_freshness  # noqa: E402

FAIL, N = [], [0]


def ok(name, cond, extra=""):
    N[0] += 1
    if not cond:
        FAIL.append(f"{name}{('：' + extra) if extra else ''}")


cur = part_peek.TOOL_REV

# 1) 状态名必须被 FRESH_STATES 收全，页面才认得
ok("FRESH_STATES 含换义态", "rev_retyped" in FRESH_STATES, str(FRESH_STATES))
ok("换义表非空", bool(part_peek.SEMANTIC_REVS), "part_peek.SEMANTIC_REVS 为空")
ok("换义表登记 r2", 2 in part_peek.SEMANTIC_REVS, str(part_peek.SEMANTIC_REVS))

with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    p = td / "a.obj"
    p.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", encoding="utf-8")
    import rigcheck_util
    sha = rigcheck_util.sha256_of(str(p), short=16)

    base = {"file": str(p), "src_sha": sha, "tool_rev": cur}
    st, why = readout_freshness(dict(base), cur)
    ok("同版同源 = fresh", st == "fresh", st)

    st, why = readout_freshness({**base, "tool_rev": cur - 1}, cur)
    ok("跨换义版本 = rev_retyped", st == "rev_retyped", st)
    ok("换义文案说清是哪一条", "薄片" in why, why)

    st, why = readout_freshness({**base, "tool_rev": cur + 1}, cur)
    ok("版本比现役新 = rev_skew", st == "rev_skew", st)

    st, _ = readout_freshness({**base, "src_sha": "0" * 16}, cur)
    ok("源件换过 = stale", st == "stale", st)

    st, _ = readout_freshness({**base, "src_sha": ""}, cur)
    ok("无指纹 = unpinned", st == "unpinned", st)

    st, _ = readout_freshness({**base, "file": str(td / "nope.obj")}, cur)
    ok("源件不在 = missing", st == "missing", st)

# 1b) 换义表必须由指标表的 since 派生：两边各写一份迟早漂移
since_revs = {m[5] for m in part_peek._METRICS if m[5] > 1}
ok("换义表与指标表一致", set(part_peek.SEMANTIC_REVS) == since_revs,
   f"{sorted(part_peek.SEMANTIC_REVS)} vs {sorted(since_revs)}")
ok("每个换义版本都有指标认领", all(any(m[5] == r for m in part_peek._METRICS)
                                for r in part_peek.SEMANTIC_REVS), "存在空换义版本")
ok("changed_metrics 报出 sheet", part_peek.changed_metrics(1) == ["sheet"],
   str(part_peek.changed_metrics(1)))
ok("现役版本不换义", part_peek.changed_metrics(cur) == [], str(part_peek.changed_metrics(cur)))
ok("换义文案带列名", "sheet" in (part_peek.semantic_gap(1) or [""])[0],
   str(part_peek.semantic_gap(1)))

# 1c) UV 读数同一套：r3 之前一律不可比
from tools.uv import uv_peek  # noqa: E402
ok("UV 换义表有 r3", bool(uv_peek.uv_semantic_gap(1)), "空")
ok("UV 现役版本无换义", uv_peek.uv_semantic_gap(uv_peek.UV_TOOL_REV) == [], "不该有")

# 2) 版本离得远、中间没有换义 → 仍只报"旧判据"，不滥用 rev_retyped
with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    p = td / "b.obj"
    p.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", encoding="utf-8")
    import rigcheck_util
    sha = rigcheck_util.sha256_of(str(p), short=16)
    st, _ = readout_freshness({"file": str(p), "src_sha": sha, "tool_rev": 2}, 4)
    ok("r2 到 r4 无换义 = rev_skew", st == "rev_skew", st)

if FAIL:
    print(f"FAIL {len(FAIL)}/{N[0]}")
    for x in FAIL:
        print("  ×", x)
    sys.exit(1)
print(f"PASS {N[0]} 项")
