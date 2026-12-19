# -*- coding: utf-8 -*-
"""test_split_gate.py — split_gate 的判据钉住（docs/1018）

纯函数测试：不启 Blender、不读资产。每个用例只回答「哪种形态该过 / 该拦」。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from split import split_gate as g    # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402


def mk(name, verts=100, tris=50, bound=True, mats=("m",), uv=True):
    return {"name": name, "verts": verts, "tris": tris, "bound": bound,
            "materials": list(mats), "has_uv": uv}


def parts(n=10, **kw):
    out = [mk(f"part_{i}", mats=(f"m{i % 3}",), **kw) for i in range(n)]
    out += [mk("iris_L", 20, 10, mats=("eye",)), mk("iris_R", 20, 10, mats=("eye",))]
    return out


def test_pass_normal():
    r = g.judge(parts(), 3)
    assert r["verdict"] == "SPLIT_PASS", r
    # rev2 起 G3 会给一条「UV 未测」的 INFO（调用方没传 UV 时），不算红
    assert [c for c in r["codes"] if c["level"] == "ERROR"] == [], r["codes"]


def test_fail_monolith():
    r = g.judge([mk("Body", 5000, 9000, mats=("m",))], 1)
    codes = {c["code"] for c in r["codes"]}
    # T2（docs/1003）：整模/拆不开 → 生成端重出，不是硬拆
    assert r["verdict"] == "SPLIT_FAIL_REGEN", r
    assert "拆不开" in (r.get("regen") or [""])[0], r
    # G3 已换尺子（rev2）：材质数不再判，出现在 G3m 记账里
    assert {"G1", "G2", "G6", "G4", "G3m"} <= codes, codes
    assert "G3" not in codes or {c["code"]: c["level"] for c in r["codes"]}["G3"] != "ERROR"


def test_single_material_no_longer_blocks():
    """单图集天生材质 1，不许再因此拦（docs/1067 G3 判据错位）。"""
    r = g.judge(parts(), 1)
    assert r["ok"], r["codes"]
    lv = {c["code"]: c["level"] for c in r["codes"]}
    assert lv.get("G3m") == "INFO", r["codes"]
    assert lv.get("G3") != "ERROR", r["codes"]


def test_uv_overlap_blocks():
    r = g.judge(parts(), 1, uv={"cells": 100, "overlap_cells": 7, "parts_with_uv": 12,
                                "pairs": [(7, "a", "b")], "pairs_total": 1})
    assert not r["ok"], r["codes"]
    assert [c["code"] for c in r["codes"] if c["level"] == "ERROR"] == ["G3"], r["codes"]


def test_uv_absent_skips_instead_of_passing():
    """没有 UV 数据时不许把「空集」读成「零重叠」（ver3h 46 件全无 UV 的假绿）。"""
    for uv in (None, {"cells": 0, "overlap_cells": 0, "parts_with_uv": 0}):
        r = g.judge(parts(), 3, uv=uv)
        assert r["ok"], "没有 UV 不该拦"
        lv = {c["code"]: (c["level"], c["msg"]) for c in r["codes"]}
        assert lv["G3"][0] == "INFO" and "SKIP" in lv["G3"][1] or "未测" in lv["G3"][1], lv


def test_painted_eyes_is_warn_not_fail():
    """画眼（一件眼件都没有）不再拦交付形态：G4 降 WARN，判词仍是 PASS（docs/1099 rev3）。"""
    ps = [mk(f"part_{i}", mats=(f"m{i % 3}",)) for i in range(10)]
    r = g.judge(ps, 3)
    lv = {c["code"]: c["level"] for c in r["codes"]}
    assert lv.get("G4") == "WARN", r["codes"]
    assert r["verdict"] == "SPLIT_PASS", r
    assert r["stats"]["eye_mode"] == "painted"


def test_fake_eye_cards_rejected():
    """名字骗不过：4 顶点、无 UV、无材质/权重的空平面叫 eye_L/eye_R 仍然 FAIL。"""
    ps = [mk(f"part_{i}", mats=(f"m{i % 3}",)) for i in range(10)]
    ps += [mk("eye_L", 4, 1, uv=False, mats=()), mk("eye_R", 4, 1, uv=False, mats=())]
    r = g.judge(ps, 3)
    codes = {c["code"]: c["level"] for c in r["codes"]}
    assert codes.get("G4") == "ERROR", r["codes"]
    assert r["verdict"] == "SPLIT_FAIL"
    assert r["stats"]["eye_mode"] == "invalid"


def test_one_side_eyes_fail():
    ps = [mk(f"part_{i}", mats=(f"m{i % 3}",)) for i in range(10)]
    ps += [mk("iris_L", 20, 10, mats=("eye",))]
    r = g.judge(ps, 3)
    assert {c["code"]: c["level"] for c in r["codes"]}.get("G4") == "ERROR"
    assert r["stats"]["eye_mode"] == "one_side"


def test_aux_parts_not_counted():
    ps = parts() + [mk("WGT-RIG-hips", 4, 2), mk("WGT-RIG-head", 4, 2)]
    r = g.judge(ps, 3)
    assert r["stats"]["parts"] == 12, r["stats"]   # 10 + iris_L/R，WGT 不算


def test_unbound_cards_tolerated_but_not_body():
    ps = parts()
    ps[0]["bound"] = False                     # 一个身体件掉绑定 → 拦
    assert "G5" in {c["code"] for c in g.judge(ps, 3)["codes"]}

    ps = parts()
    for p in ps:
        if p["name"].startswith("iris"):
            p["bound"] = False                 # 只有眼部卡片掉 → 容差内
    assert g.judge(ps, 3)["ok"], g.judge(ps, 3)


def test_strict_rejects_any_unbound():
    ps = parts()
    for p in ps:
        if p["name"].startswith("iris"):
            p["bound"] = False
    assert not g.judge(ps, 3, strict=True)["ok"]


def test_big_head_part_blocked():
    ps = parts()
    ps[1]["verts"] = 4000                      # 单件吃掉大半顶点
    r = g.judge(ps, 3)
    assert "G2" in {c["code"] for c in r["codes"]}


# ── 12-06 归因：G1 成立 ⇒ 下游降到 INFO + cause，红项数 = 独立失因数 ──────────
def test_monolith_reports_one_independent_red():
    r = g.judge([mk("Body", 5000, 9000, mats=("m",))], 1)
    assert r["verdict"] == "SPLIT_FAIL_REGEN"
    assert r["stats"]["errors"] == 1, r["stats"]        # 13/13 件实测：5 条红其实 1 个失因
    assert r["stats"]["implied"] == 3                   # rev2：G3 不再由材质产生连带项
    red = [c["code"] for c in r["codes"] if c["level"] == "ERROR"]
    assert red == ["G1"]
    caused = [c for c in r["codes"] if c["level"] == "INFO" and c["code"] != "G3m"
              and "UV 分离未测" not in c["msg"]]
    assert all(c.get("cause") == "G1" for c in caused), caused


def test_g1_does_not_blindly_swallow_passing_checks():
    """7 件且顶点均分：G1 红，但 G2 本来就不该红——归因不许无脑短路。"""
    ps = [mk(f"part_{i}", 100, 50, mats=(f"m{i % 3}",)) for i in range(5)]   # 5 + 2 眼 = 7 件
    ps += [mk("iris_L", 20, 10, mats=("eye",)), mk("iris_R", 20, 10, mats=("eye",))]
    r = g.judge(ps, 3)
    codes = {c["code"]: c for c in r["codes"]}
    assert codes["G1"]["level"] == "ERROR"
    assert "G2" not in codes and "G4" not in codes      # 眼齐、无大头 → 不该有连带项
    assert r["stats"]["errors"] == 1


def test_independent_defects_stay_red_after_split():
    """拆够了以后的问题（材质/大头/缺眼）仍是独立红，不许被 G1 归因顺走。"""
    ps = parts()
    ps[1]["verts"] = 4000                                # 10+2 件，单件吃大半顶点
    r = g.judge(ps, 3)
    levels = {c["code"]: c["level"] for c in r["codes"] if c["level"] == "ERROR"}
    assert levels == {"G2": "ERROR"}, levels              # 只有 G2，且是红
    assert r["stats"]["errors"] == 1 and r["stats"]["implied"] == 0

    # 拆够了之后 UV 共用仍是独立红（材质数不再判）
    r = g.judge(parts(), 1, uv={"cells": 100, "overlap_cells": 5, "parts_with_uv": 12,
                                "pairs": [], "pairs_total": 1})
    levels = {c["code"]: c["level"] for c in r["codes"] if c["level"] == "ERROR"}
    assert levels == {"G3": "ERROR"}, levels
    assert r["stats"]["errors"] == 1 and r["stats"]["implied"] == 0


def test_uv_single_part_is_skip_not_pass():
    """只有 1 件有 UV 时「零重叠」是空的（单件无从重叠），必须 SKIP。"""
    r = g.judge(parts(), 3, uv={"cells": 50, "overlap_cells": 0, "parts_with_uv": 1,
                                "pairs": [], "pairs_total": 0})
    assert r["ok"]
    msg = {c["code"]: c["msg"] for c in r["codes"]}["G3"]
    assert "SKIP" in msg, msg
from infrastructure.ci import testkit  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


def test_regen_holes():
    r = g.judge(parts(), 3, topo={"holes": 1200, "edges": 40000, "faces": 20000,
                                  "nonmanifold": 0, "degenerate": 0, "watertight": True})
    assert r["verdict"] == "SPLIT_FAIL_REGEN", r
    assert "破洞" in r["regen"], r
    assert "G9" in {c["code"] for c in r["codes"]}


def test_regen_nonmanifold():
    r = g.judge(parts(), 3, topo={"holes": 0, "edges": 4000, "faces": 2000,
                                  "nonmanifold": 300, "degenerate": 0})
    assert r["verdict"] == "SPLIT_FAIL_REGEN", r
    assert "粘连" in r["regen"], r
    assert "G10" in {c["code"] for c in r["codes"]}


def test_regen_degenerate():
    r = g.judge(parts(), 3, topo={"holes": 0, "edges": 4000, "faces": 2000,
                                  "nonmanifold": 0, "degenerate": 100})
    assert r["verdict"] == "SPLIT_FAIL_REGEN", r
    assert "缺面" in r["regen"], r
    assert "G11" in {c["code"] for c in r["codes"]}


def test_normal_topo_stays_pass():
    r = g.judge(parts(), 3, topo={"holes": 0, "edges": 4000, "faces": 2000,
                                  "nonmanifold": 0, "degenerate": 0})
    assert r["verdict"] == "SPLIT_PASS", r


if __name__ == "__main__":
    ensure_utf8_stdio()
    raise SystemExit(emit_rc(testkit.sweep(globals(), prefix="test_", bad="FAIL {name}: {err}",
                                  err_fmt=str, summary="{n}/{total} 通过"))
)# ── T2 退回重生成出口（docs/1003）：破洞 / 粘连 / 缺面 ─────────────────────
