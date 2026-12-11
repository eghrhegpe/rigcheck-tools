# -*- coding: utf-8 -*-
"""test_tools_api — `/api/tools` 的取数判据（docs/1110 第 4 步：清单进控制台，不新建站点）

钉住三件事：
1. 真仓 016 生成块能解析出全部行（>400），每行带 能力域 / 在用 / 用途；
2. 块缺失 → 返回 error，不抛异常（控制台不该因为清单没生成就 500）；
3. 生成块格式变了（少一列）→ 行数塌缩，测试当场红（防静默失效）。
"""
import sys
from pathlib import Path
import tempfile

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import viewer_serve as V

FAIL, N = [], [0]


def ok(name, cond, extra=""):
    N[0] += 1
    if not cond:
        FAIL.append(f"{name}{('：' + extra) if extra else ''}")


d = V.tools_index_data()
ok("真仓能解析", d["error"] == "", d["error"])
ok("行数 > 400", d["total"] > 400, str(d["total"]))
ok("每行有 cap", all(r["cap"] for r in d["rows"]))
ok("每行有 use", all(r["use"] for r in d["rows"]))
# 340 个 test_*.py 迁进 tests/ 后，table --write 仍把它们收进索引（cap=测试，约 330 条）。
# 第一版我拍脑袋改成「== 0」，实测 330，错在拿假设当判据。
ok("能力域含测试", d["caps"].get("测试", 0) > 100, str(d["caps"].get("测试")))
ok("用途非空", all(r["purpose"] for r in d["rows"]))

with tempfile.TemporaryDirectory() as td:
    (Path(td) / "docs").mkdir()
    (Path(td) / "docs" / "016-x.md").write_text("# 空\n", encoding="utf-8")
    e = V.tools_index_data(td)
    ok("块缺失给 error 不抛", e["rows"] == [] and "没有" in e["error"], e["error"])
    ok("无 docs/016 也给 error", V.tools_index_data(str(Path(td) / "none"))["error"] != "")

print("%d/%d" % (N[0] - len(FAIL), N[0]))
for f in FAIL:
    print("FAIL", f)
sys.exit(1 if FAIL else 0)
