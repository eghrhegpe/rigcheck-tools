# -*- coding: utf-8 -*-
"""g1gate 表驱动检查行的约束测试。

两组同构行（结构层三行 STRUCT_*、逐件健康分级 PART_*）从手写 if/_row 收敛成
「规格表 + 循环」后，锁住：顺序/代码名/exec 一致、命中优先级不变、输出仍是
PASS / PASS_WITH_LIMITS / BLOCKED 三态。
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from tools.gate import g1gate  # noqa: E402


def test_structure_specs_drive_rows():
    specs = g1gate.STRUCTURE_ROW_SPECS
    assert g1gate.STRUCT_CODES == tuple(s[0] for s in specs)
    assert g1gate.STRUCT_CODES == ("STRUCT_PARTS_PRESENT", "STRUCT_HAND_COUNT", "STRUCT_HAND_SPLIT")
    checks = []
    g1gate.structure_rows(checks)
    assert [c["code"] for c in checks] == list(g1gate.STRUCT_CODES)
    assert [(c["level"], c["exec"]) for c in checks] == [
        ("PASS_WITH_LIMITS", "UNVERIFIED"),
        ("PASS_WITH_LIMITS", "SKIPPED"),
        ("PASS_WITH_LIMITS", "UNVERIFIED"),
    ], checks


def test_severity_specs_priority_and_codes():
    specs = g1gate.SEVERITY_ROW_SPECS
    assert [s[0] for s in specs] == ["ERR", "WARN"]
    assert [s[1] for s in specs] == ["PART_SUSPECT", "PART_WARN"]

    def rows(parts):
        c = []
        g1gate._suspect_rows(c, parts)
        return c

    # ERR 优先于 WARN（同时存在时只出 PART_SUSPECT 一行）
    c = rows([{"severity": "WARN", "severity_reason": "碎"},
              {"severity": "ERR", "severity_reason": "负体积"}])
    assert len(c) == 1 and c[0]["code"] == "PART_SUSPECT", c
    assert c[0]["level"] == "PASS_WITH_LIMITS"
    # 仅 WARN → PART_WARN
    c = rows([{"severity": "WARN", "severity_reason": "非流形 多"},
              {"severity": "INFO", "severity_reason": "接缝"}])
    assert len(c) == 1 and c[0]["code"] == "PART_WARN", c
    assert "接缝读数 1 件" in c[0]["detail"]
    # 无 ERR/WARN → PARTS_OK
    c = rows([{"severity": "INFO", "severity_reason": "开放薄面"}])
    assert len(c) == 1 and c[0]["code"] == "PARTS_OK" and c[0]["level"] == "PASS", c
    # 空网格 → PARTS_OK
    c = rows([])
    assert len(c) == 1 and c[0]["code"] == "PARTS_OK"


CASES = [("结构层规格表", test_structure_specs_drive_rows),
         ("逐件分级规格表", test_severity_specs_priority_and_codes)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try:
            fn()
            print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e))
            bad += 1
    print("g1gate 表 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)