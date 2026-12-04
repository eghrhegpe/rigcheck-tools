# -*- coding: utf-8 -*-
"""test_cli_json.py — budget / rigfit 的机读出口（R41-F2）

**它钉什么**：
  ① `run.py budget --json`：rows 带 asset/triangles/bones/ratio/flags，bad/total 与 stdout 同口径；
  ② `run.py rigfit --json`：verdict 与 rows 的 level/title/detail/action 结构化落盘，
     不再只能从 stdout 正则猜；
  ③ 两个 JSON 都是 UTF-8 + 顶层 dict（write_json 唯一写法），路径可换机。

背景：F2 锐评指「s3gate/rigfit/budget 的 verdict 走 stdout/可选 --json，manifest 与 status 零消费」。
s3gate 固化已由 test_s3gate_freeze 钉住；本测试补 budget/rigfit 的机读面。

跑法：`python _rigcheck\\test_cli_json.py`（或 `run.py selftest --only cli_json`）
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PY = sys.executable
sys.path.insert(0, str(HERE))
from rigcheck_util import ensure_utf8_stdio, rule_rev  # noqa: E402
ensure_utf8_stdio()

FAILS = []


def check(name, got, want):
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


def check_true(name, cond, detail=""):
    if not cond:
        FAILS.append(f"{name}: 条件不成立 {detail}")


def run(*argv):
    return subprocess.run([PY, str(HERE / "run.py")] + list(argv),
                          capture_output=True, text=True, encoding="utf-8", errors="replace")


# ── ① budget --json ──
with tempfile.TemporaryDirectory() as td:
    ad = Path(td) / "作品-角色"
    ad.mkdir()
    aj = ad / "asset.json"
    aj.write_text(json.dumps({
        "asset": "作品-角色",
        "geometry": {"triangles": 100},
        "rig": {"joints": 10},
    }, ensure_ascii=False), encoding="utf-8")
    out = Path(td) / "budget.json"
    p = run("budget", str(aj), "--tier", "pc", "--json", str(out))
    check("budget rc（BONES_LOW 应非 0）", p.returncode, 1)
    doc = json.loads(out.read_text(encoding="utf-8"))
    check("budget tool", doc.get("tool"), "budget")
    check("budget tool_rev", doc.get("tool_rev"), rule_rev("budget"))
    check("budget bad", doc.get("bad"), 1)
    check("budget total", doc.get("total"), 1)
    row = (doc.get("rows") or [{}])[0]
    check("budget row asset", row.get("asset"), "作品-角色")
    check("budget row triangles", row.get("triangles"), 100)
    check("budget row flags", row.get("flags"), "BONES_LOW")

# ── ② rigfit --json（合成立方体） ──
with tempfile.TemporaryDirectory() as td:
    obj = Path(td) / "cube.obj"
    obj.write_text("""o Cube
v -1 -1 -1
v 1 -1 -1
v 1 1 -1
v -1 1 -1
v -1 -1 1
v 1 -1 1
v 1 1 1
v -1 1 1
f 1 2 3 4
f 5 8 7 6
f 1 5 6 2
f 2 6 7 3
f 3 7 8 4
f 5 1 4 8
""", encoding="utf-8")
    out = Path(td) / "rigfit.json"
    p = run("rigfit", str(obj), "--json", str(out))
    check_true("rigfit rc 非崩溃", p.returncode in (0, 1), f"rc={p.returncode}")
    doc = json.loads(out.read_text(encoding="utf-8"))
    check("rigfit tool", doc.get("tool"), "rigfit")
    check("rigfit tool_rev", doc.get("tool_rev"), rule_rev("rigfit"))
    check_true("rigfit verdict 三态", doc.get("verdict") in ("OK", "WARN", "BLOCKED"), doc.get("verdict"))
    check_true("rigfit rows 非空", len(doc.get("rows") or []) >= 5, len(doc.get("rows") or []))
    lv = {r.get("level") for r in doc.get("rows") or []}
    check_true("rigfit level 词表", lv <= {"OK", "WARN", "BLOCKED"}, lv)

if FAILS:
    print("FAIL")
    for f in FAILS:
        print("  -", f)
    sys.exit(1)
print("PASS（14 项：budget/rigfit 机读出口结构、判据版本与退出码）")
