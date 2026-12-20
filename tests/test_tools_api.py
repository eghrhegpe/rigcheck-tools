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
from tools.viewer import viewer_serve as V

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
# 索引的收件口径 = 仓根一层的 .py。340 个测试搬进 tests/ 后，bb2a144 已把它们剔出去
# （根 821 + tests 338 分开算）。这条钉的是「口径没再次漂」：总数必须等于根目录 py 数。
# 口径：索引收根目录的 .py，但「哪些 `_` 开头的入索引」由台账决定（`_b4old_*` 一律不收）。
# 2026-12-11：`_bpy_piece.py` 已改名 `tools/part/bpy_piece.py`（它被 piece_texture 当内核调，不是一次性补丁）。
# 这里只钉「总数没有量级漂移」——精确等号要求测试把那条规则抄一遍，那是把实现写进测试。
_n_root = len(list(HERE.glob("*.py")))
# 2026-12-12：20 个旧批探针从根搬进 probes/ 后，索引总数仍含它们（854），根目录只剩 837，
# 旧判据 |total-root|<=3 会红 —— 但索引没错，是判据把「根目录」当成了「全部目录」。
# 真判据拆两条：① 索引至少覆盖根目录全部（不再冒充精确等号）；② 索引指的路径必须真存在。
ok("索引覆盖根目录全部", d["total"] >= _n_root - 3, f'{d["total"]} vs {_n_root}')
import rigcheck_tools as _T
_missing = [k for k, v in _T.TOOLS.items() if not (HERE / v["file"]).exists()]
ok("索引无幽灵文件", not _missing, str(_missing[:3]))
ok("索引不收 tests/ 下的测试", d["caps"].get("测试", 0) == 0, str(d["caps"].get("测试")))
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
