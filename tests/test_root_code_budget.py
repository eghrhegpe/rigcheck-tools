# -*- coding: utf-8 -*-
"""test_root_code_budget.py — 根目录 Python 代码「只减不增」棘轮。

背景：根级平铺 595 个 .py / 6.76MB / 14.3 万行，顶层体量已经影响到阅读与迁移；
2026-12-19 先把 13 个等价性探针迁入 probes/，随后用这份基线把「只减不增」钉住：

  - 统计范围：仓库根目录 `*.py`（不递归；子目录由各自族目录管理）
  - 三个维度越线即红：文件数 / 字节数 / 总行数
  - 收紧生效：任何一项变少都合法；基线文件可以随后下调
  - 上调必须留痕：
      RIGCHECK_UPDATE_ROOT_CODE_BUDGET=1 RIGCHECK_BUDGET_REASON="<为什么>" \
          python3 tests/test_root_code_budget.py

跑法：python3 tests/test_root_code_budget.py
"""
from __future__ import annotations

import datetime as _dt
import json
import os as _os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from core.verdict import emit_rc  # noqa: E402

BASE = HERE / "baselines" / "root_code_budget.json"


def measure():
    files = sorted(p for p in HERE.iterdir() if p.is_file() and p.suffix == ".py")
    nbytes = sum(p.stat().st_size for p in files)
    nlines = sum(len(p.read_text(encoding="utf-8", errors="replace").splitlines()) for p in files)
    return {"files": len(files), "bytes": nbytes, "lines": nlines}


def main():
    cur = measure()
    base = json.loads(BASE.read_text(encoding="utf-8")) if BASE.exists() else {"history": []}

    if _os.environ.get("RIGCHECK_UPDATE_ROOT_CODE_BUDGET") == "1":
        reason = (_os.environ.get("RIGCHECK_BUDGET_REASON") or "").strip()
        if not reason:
            print("重基线需要 RIGCHECK_BUDGET_REASON=<理由>（记账用，禁无声上调）")
            return 1
        row = dict(cur, date=_dt.date.today().isoformat(), reason=reason)
        new = dict(cur, history=(base.get("history") or []) + [row])
        BASE.write_text(json.dumps(new, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"根目录代码预算已更新：{cur['files']} 文件 / {cur['bytes']} 字节 / {cur['lines']} 行"
              f"（reason：{reason}）")
        return 0

    fails = []
    for key, label, unit in (("files", "文件数", "个"), ("bytes", "字节数", "B"), ("lines", "行数", "行")):
        cap = base.get(key)
        if cap is None:
            fails.append(f"基线缺少 {key} 字段")
        elif cur[key] > cap:
            fails.append(f"{label}增长：{cur[key]}{unit} > 基线 {cap}{unit}（超 {cur[key] - cap}{unit}）")
    for h in (base.get("history") or []):
        if not (h.get("reason") or "").strip():
            fails.append("history 里有一条空理由的重基线记录")
    if fails:
        print(f"FAIL {len(fails)} 项：")
        for f in fails:
            print("  -", f)
        print("放宽前先迁出根目录文件或说明理由："
              "RIGCHECK_UPDATE_ROOT_CODE_BUDGET=1 RIGCHECK_BUDGET_REASON=\"...\" python3 tests/test_root_code_budget.py")
        return 1
    print(f"PASS 根目录代码不增长（{cur['files']} 文件 / {cur['bytes']} 字节 / {cur['lines']} 行 ≤ "
          f"{base.get('files')} / {base.get('bytes')} / {base.get('lines')}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
