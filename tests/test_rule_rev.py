# -*- coding: utf-8 -*-
"""test_rule_rev.py — 判据版本随读数固化（R39-F1 / docs/738 方案 A）

钉住四件事：
  ① `read_const` 用 AST 读字面量，**不被注释里的同名常量骗到**（正则会骗）；
  ② 每个判据文件都有 rev 常量，且 `rigcheck_util.rule_rev` 读得到；
  ③ status_scan 对冻结副本的三种情形分别报：
     缺版本号 ⇒ RULE_REV_UNKNOWN（黄）／版本号与当前工具不符 ⇒ RULE_REV_OLD（黄）／
     一致 ⇒ 不报（**不得**把「读不到版本」当成「一致」）；
  ④ 判据侧依赖（rule_deps）漂移也报 RULE_REV_OLD。

为什么是黄旗不是红闸：判据一改，旧读数的**数值**仍然有效，过期的只是**判词**；
另开硬红闸会重犯「8/8 全红 = 零区分力」的病（docs/738 §四方案 A）。
"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from rigcheck_util import read_const, rule_rev, RULE_SOURCES  # noqa: E402
from infrastructure.registry.status_scan import scan_asset  # noqa: E402

FAILS = []


def check(name, got, want):
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


def check_true(name, cond):
    if not cond:
        FAILS.append(f"{name}: 条件不成立")


# ── ① read_const：AST，不是正则 ──
with tempfile.TemporaryDirectory() as td:
    p = Path(td) / "fake.py"
    p.write_text(
        '# FOO = "注释里的假值"\n'      # 注释里的同名常量不该被读出来
        'X = "注释里的 FOO = 1"\n'      # 字符串里的也不该
        'FOO = "真值"\n',
        encoding="utf-8")
    check("read_const-跳过注释与字符串", read_const(p, "FOO"), "真值")
    check("read_const-找不到返回None", read_const(p, "NOPE"), None)
    check("read_const-文件不存在返回None", read_const(Path(td) / "nope.py", "FOO"), None)

# ── ② 每个判据文件都有 rev 常量 ──
for _k in RULE_SOURCES:
    _v = rule_rev(_k)
    check_true(f"rule_rev-{_k}-有值", _v is not None)

# ── ②b 缓存随判据文件改动失效（不靠调用方记得 cache_clear）──
import os  # noqa: E402
import rigcheck_util as _u  # noqa: E402

with tempfile.TemporaryDirectory() as td:
    p = Path(td) / "fake_gate.py"
    p.write_text("GATE_REV = 3\n", encoding="utf-8")
    _orig_src = dict(_u.RULE_SOURCES)
    _orig_td = _u.tools_dir
    _u.RULE_SOURCES["__tmp_rev"] = ("fake_gate.py", "GATE_REV")
    _u.tools_dir = lambda: Path(td)
    try:
        check("rule_rev-初值", _u.rule_rev("__tmp_rev"), 3)
        st = p.stat()
        p.write_text("GATE_REV = 4\n", encoding="utf-8")
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 1))
        check("rule_rev-改文件后缓存失效", _u.rule_rev("__tmp_rev"), 4)
    finally:
        _u.RULE_SOURCES.clear()
        _u.RULE_SOURCES.update(_orig_src)
        _u.tools_dir = _orig_td

# ── ②c 旧 basename 落空时，兜底扫描必须能进两层族目录（tools/glb/x.py）──
with tempfile.TemporaryDirectory() as td:
    nested = Path(td) / "tools" / "glb"
    nested.mkdir(parents=True)
    (nested / "stale_name.py").write_text("GATE_REV = 7\n", encoding="utf-8")
    _orig_td2 = _u.tools_dir
    _u.tools_dir = lambda: Path(td)
    try:
        check("rule_source_path-两层族目录兜底",
              _u._rule_source_path("stale_name.py").resolve(), (nested / "stale_name.py").resolve())
    finally:
        _u.tools_dir = _orig_td2

# ── ③ / ④ status_scan 的三种情形 ──
_cur_gate = rule_rev("glb_gate")
_cur_fam = rule_rev("rig_families")


def flags_for(checks):
    """造一个合成资产目录，跑 scan_asset，取回它的旗标 code 列表。"""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        ad = root / "假资产"
        ad.mkdir()
        (ad / "asset.json").write_text(json.dumps({
            "asset": "fake", "status": "PASS_WITH_LIMITS", "generated": "2026-12-03T00:00:00",
            "known_limits": ["x"], "files": {}, "checks": checks,
        }, ensure_ascii=False), encoding="utf-8")
        rec = scan_asset(root, ad)
        return [f["code"] for f in rec.get("flags") or []]


_f_unknown = flags_for({"glb_gate": {"verdict": "PASS", "findings": []}})
check_true("缺tool_rev⇒RULE_REV_UNKNOWN", "RULE_REV_UNKNOWN" in _f_unknown)

_f_old = flags_for({"glb_gate": {"verdict": "PASS", "findings": [], "tool_rev": "1999-01-01"}})
check_true("版本不符⇒RULE_REV_OLD", "RULE_REV_OLD" in _f_old)

_f_ok = flags_for({"glb_gate": {"verdict": "PASS", "findings": [], "tool_rev": _cur_gate}})
check_true("版本一致⇒不报漂移", "RULE_REV_OLD" not in _f_ok)

_f_dep_old = flags_for({"glb_gate": {"verdict": "PASS", "findings": [],
                                    "tool_rev": _cur_gate,
                                    "rule_deps": {"rig_families": "1999-01-01"}}})
check_true("判据侧依赖漂移⇒RULE_REV_OLD", "RULE_REV_OLD" in _f_dep_old)

_f_dep_ok = flags_for({"glb_gate": {"verdict": "PASS", "findings": [],
                                    "tool_rev": _cur_gate,
                                    "rule_deps": {"rig_families": _cur_fam}}})
check_true("判据侧依赖一致⇒不报", "RULE_REV_OLD" not in _f_dep_ok)

if FAILS:
    print("FAIL")
    for f in FAILS:
        print("  -", f)
    sys.exit(1)
print("PASS（AST 读常量 + rev 常量齐备 + 缓存随文件失效 + 三种漂移情形 + 判据侧依赖）")
