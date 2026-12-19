# -*- coding: utf-8 -*-
"""test_flowcheck_target.py — flowcheck 选件策略与判据口径（R41-F6）

**它钉什么**（0/10 假红 0/10 假通过的两类根因）：
  ① UV token 判定：`f 1//1`（v//vn）不算有 UV；`f 1/1`、`f 1/1/1` 才算；
  ② `obj_stats`：连通块用 0.1mm 焊后口径（`weld_components`），原始数只留 `components_raw`；
     无 vt 的 OBJ 岛数 = 0 且不算解析错；
  ③ S3 自洽检查：覆盖率 >0 但岛数 =0 → FAIL（解析假通过）；无 UV → 岛数 SKIP 不冒充 PASS；
  ④ 选件：有 `files.glb` 指针 → S3 判 GLB、OBJ 源只出信息行、拓扑 SKIP 不拦；
     无指针 → S3 判 OBJ、拓扑硬判（flowcheck 拦「带病进下一阶段」的本分）。

跑法：`python _rigcheck\\test_flowcheck_target.py`（或 `run.py selftest --only flowcheck_target`）
"""
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from tools.gate import flowcheck  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
ensure_utf8_stdio()

FAILS = []


def check(name, got, want):
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


def check_true(name, cond, detail=""):
    if not cond:
        FAILS.append(f"{name}: 条件不成立 {detail}")


def _write(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


# 两个合成 OBJ：
#   a) 无 vt，`f 1//1`（v//vn）+ 0.1mm 内两块重合顶点 → 焊后 1 块、UV 0
#   b) 有 vt，`f 1/1 2/2 3/3` → 焊后 1 块、UV 100%、1 岛
OBJ_NO_UV = """o X
v 0 0 0
v 1 0 0
v 0 1 0
v 0.00004 0 0
v 1.00004 0 0
v 0 1.00004 0
vn 0 0 1
f 1//1 2//2 3//3
f 4//1 5//2 6//3
"""
OBJ_WITH_UV = """o X
v 0 0 0
v 1 0 0
v 0 1 0
vt 0 0
vt 1 0
vt 0 1
f 1/1 2/2 3/3
"""


def rows_for(st, glb=None, s3=None, topo_hard=True):
    return flowcheck.check_stage(st, glb, s3_target=s3, topo_hard=topo_hard)

def get(rows, stage, needle):
    return next((r for r in rows if r[0] == stage and needle in r[1]), None)


# ── ① face_has_uv ──
check("f 1//1 不算 UV", flowcheck.face_has_uv("1//1".split()), False)
check("f 1/1 算 UV", flowcheck.face_has_uv("1/1".split()), True)
check("f 1/1/1 算 UV", flowcheck.face_has_uv("1/1/1".split()), True)
check("f 1 不算 UV", flowcheck.face_has_uv("1".split()), False)

# ── ② obj_stats 焊后口径 ──
with tempfile.TemporaryDirectory() as td:
    p = Path(td) / "a.obj"
    _write(p, OBJ_NO_UV)
    st = flowcheck.obj_stats(str(p))
    check("无UV件 uv_coverage=0", st["uv_coverage"], 0.0)
    check("无UV件 islands=0 非 ERR", st["uv_islands"], 0)
    check_true("无UV件 焊后块 < 原始块",
               st["components"] < st["components_raw"],
               f"{st['components']} vs {st['components_raw']}")
    q = Path(td) / "b.obj"
    _write(q, OBJ_WITH_UV)
    st2 = flowcheck.obj_stats(str(q))
    check("有UV件 uv_coverage=1.0", st2["uv_coverage"], 1.0)
    check("有UV件 islands=1", st2["uv_islands"], 1)

    # ── ③ S3 自洽 ──
    # 无 UV：岛数 SKIP（ok=None），覆盖率 FAIL
    rows = rows_for(st, s3="obj")
    r_cov = get(rows, "S3", "UV 覆盖率")
    r_isl = get(rows, "S3", "UV 岛数")
    check_true("无UV覆盖率 FAIL", r_cov is not None and r_cov[3] is False, str(r_cov))
    check_true("无UV岛数 SKIP", r_isl is not None and r_isl[3] is None, str(r_isl))
    # 覆盖率 >0 但岛数 0 = 解析矛盾 → FAIL（不许 PASS）
    bad = dict(st2)
    bad["uv_islands"] = 0
    rows = rows_for(bad, s3="obj")
    r_isl = get(rows, "S3", "UV 岛数（自洽性）")
    check_true("自洽矛盾 FAIL", r_isl is not None and r_isl[3] is False, str(r_isl))
    # 正常件：1 岛 PASS
    rows = rows_for(st2, s3="obj")
    r_isl = get(rows, "S3", "UV 岛数")
    check_true("1 岛 PASS", r_isl is not None and r_isl[3] is True, str(r_isl))
    # 碎岛：>60 FAIL
    bad = dict(st2)
    bad["uv_islands"] = 1000
    rows = rows_for(bad, s3="obj")
    r_isl = get(rows, "S3", "UV 岛数")
    check_true("1000 岛 FAIL", r_isl is not None and r_isl[3] is False, str(r_isl))

    # ── ④ 选件策略：s3_target=glb 时 OBJ 只信息、拓扑 SKIP；=obj 时硬判 ──
    frag = dict(st)
    frag["components"] = 100
    frag["components_raw"] = 5000
    rows = rows_for(frag, glb="/x/x.glb", s3="glb", topo_hard=False)
    r_t = get(rows, "S0/S1", "连通块")
    check_true("有指针拓扑 SKIP", r_t is not None and r_t[3] is None, str(r_t))
    r_o = get(rows, "S3", "OBJ 源 UV")
    check_true("有指针 OBJ UV 信息位", r_o is not None and r_o[3] is None, str(r_o))
    rows = rows_for(frag, glb=None, s3="obj", topo_hard=True)
    r_t = get(rows, "S0/S1", "连通块")
    check_true("无指针拓扑硬判 FAIL", r_t is not None and r_t[3] is False, str(r_t))

if FAILS:
    print("FAIL")
    for f in FAILS:
        print("  -", f)
    sys.exit(1)
print("PASS（18 项：UV token 判定 + 焊后口径 + S3 自洽 + 选件策略两态）")
