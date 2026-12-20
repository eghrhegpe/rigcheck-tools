# -*- coding: utf-8 -*-
"""test_face_pressure.py — 面数三档防呆的判据钉住（2026-12-06）

纯函数测试：不读资产、不开 Blender。只回答三件事：
  ① 80k / 300k / 1M 三道线的边界落在哪一侧；
  ② 超 1M 时，绑定路线关闭但静态路线必须仍开放（判词里点名 bind=na）；
  ③ intent="static" 不许把高模判成 BLOCKED。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rigcheck_util import face_pressure, BUDGET_REV, BIND_WARN_TRI, BIND_BLOCK_TRI  # noqa: E402

fails = []


def check(name, cond, got=""):
    if cond:
        print(f"  √ {name}")
    else:
        fails.append(name)
        print(f"  × {name}  got={got!r}")


# ① 边界：档位线不误伤
check("79,999 → OK", face_pressure(79_999)[0] == "OK", face_pressure(79_999))
check("80,001 → WARN", face_pressure(80_001)[0] == "WARN", face_pressure(80_001))
check("300,000 → WARN", face_pressure(300_000)[0] == "WARN")
check("300,001 → WARN（代价高，文案区分）",
      face_pressure(300_001)[0] == "WARN" and "代价" in face_pressure(300_001)[2],
      face_pressure(300_001)[2])
check("1,000,000 → 不 BLOCKED", face_pressure(1_000_000)[0] == "WARN", face_pressure(1_000_000)[0])

# ② 1M 以上：关绑定、开静态
lv, note, act = face_pressure(1_000_001)
check("1,000,001 → BLOCKED", lv == "BLOCKED", lv)
check("BLOCKED 文案点名静态路线仍开放", "静态高模路线仍开放" in act, act)
check("BLOCKED 文案点名 bind=na", "bind=na" in act, act)
check("BLOCKED 文案指出回生成端控面是唯一绑定退路", "--face-count" in act, act)

# ③ 静态意图：不判死
check("1,000,001 static → OK", face_pressure(1_000_001, "static")[0] == "OK")
check("static 文案说明不进绑定链路", "bind=na" in face_pressure(1_000_001, "static")[2],
      face_pressure(1_000_001, "static")[2])
check("2,000,000 static → OK", face_pressure(2_000_000, "static")[0] == "OK")

# ④ 版本：阈值改过必须已升版
check("BUDGET_REV 已升到 2", BUDGET_REV == 2, BUDGET_REV)
check("三档常量有序", 0 < 80_000 < BIND_WARN_TRI < BIND_BLOCK_TRI,
      (BIND_WARN_TRI, BIND_BLOCK_TRI))

# ⑤ 接线：g1gate 的行里真的出现「关一条、开一条」，而不是只测纯函数
import unittest.mock as mock  # noqa: E402
from tools.gate import g1gate  # noqa: E402
from core import part_peek    # noqa: E402  （实现已下沉 core；patch 必须落在实现模块上）
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


def tri_row(tri, intent):
    fake = {"parts": [], "faces": tri, "verts": 10, "shells": 1, "shell_merges": {}}
    with mock.patch.object(part_peek, "analyze", return_value=fake), \
         mock.patch("tools.glb.glb_gate.gate", side_effect=RuntimeError("stub")), \
         mock.patch("tools.glb.glb_uv_peek.main", side_effect=RuntimeError("stub")):
        checks, _r = g1gate.gate_glb(__file__, intent)
    return {c["code"]: c for c in checks}["TRI_BUDGET"]


row = tri_row(1_500_000, "bind")
check("gate 行：150 万面 bind → BLOCKED", row["level"] == "BLOCKED", row["level"])
check("gate 行：文案带静态路线出口", "静态高模路线仍开放" in row["action"], row["action"])
row = tri_row(1_500_000, "static")
check("gate 行：150 万面 static → PASS", row["level"] == "PASS", row["level"])
check("gate 行：static 读数写明静态高模", "静态高模" in row["detail"], row["detail"])

print()
if fails:
    print(f"FAIL（{len(fails)} 项）：" + "、".join(fails))
    sys.exit(1)
print("PASS（面数三档防呆：纯函数边界 5 + 封路文案 4 + 静态免死 3 + 版本 2 + gate 行接线 4）")

# 成功路径也出结论：上面没退出就走这条（rc 语义不变，只多一行 RESULT）
raise SystemExit(emit_rc(0))
