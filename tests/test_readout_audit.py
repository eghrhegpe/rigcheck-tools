# -*- coding: utf-8 -*-
"""test_readout_audit.py — 读数体检判据（系统 python，不碰 bpy）

钉住四件：缺版本必须红 / 版本非数字必须红 / 自由句 FAIL 只告警 / NaN 必须红。
"""
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from readout.readout_audit import audit_one  # noqa: E402


def write(doc):
    f = Path(tempfile.mkdtemp()) / "r.json"
    f.write_text(json.dumps(doc), encoding="utf-8")
    return f


CASES = [
    ({"rev": 4, "verdict": "OK"}, 0, 0, "合规"),
    ({"verdict": "OK"}, 1, 0, "缺版本 → 红"),
    ({"tool_rev": "response_probe/2", "verdict": "OK"}, 1, 0, "版本是字符串 → 红"),
    ({"rev": 2, "verdict": "FAIL G4 EYE"}, 0, 0, "FAIL + 大写标记 → 合规"),
    ({"rev": 2, "verdict": "FAIL 眼件没切"}, 0, 1, "FAIL 自由句 → 只告警"),
    ({"rev": 2, "verdict": "GREEN"}, 1, 0, "判词不在词表 → 红"),
    ({"rev": 2, "g1": {"verdict": "OK"}, "g2": {"verdict": "FAIL G2"}}, 0, 0, "逐闸判词 → 合规"),
]


def main(argv=None):
    bad = 0
    for doc, want_e, want_w, tag in CASES:
        r = audit_one(write(doc))
        if len(r["errors"]) != want_e or len(r["warns"]) != want_w:
            bad += 1
            print("FAIL %-26s want=(%d,%d) got=(%d,%d) %s"
                  % (tag, want_e, want_w, len(r["errors"]), len(r["warns"]),
                     r["errors"] + r["warns"]))
    # NaN 单独造（json 里写 NaN 是合法的，python 能读）
    f = Path(tempfile.mkdtemp()) / "nan.json"
    f.write_text('{"rev": 1, "verdict": "OK", "x": NaN}', encoding="utf-8")
    r = audit_one(f)
    if not any("非有限数" in e for e in r["errors"]):
        bad += 1
        print("FAIL NaN 未报")
    print("readout_audit 判据 %d 项%s" % (len(CASES) + 1, "全过" if not bad else "，坏 %d" % bad))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
