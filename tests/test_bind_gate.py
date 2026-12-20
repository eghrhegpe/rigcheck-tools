# -*- coding: utf-8 -*-
"""test_bind_gate.py — 闸门纯判据（系统 python 直接跑，不需要 bpy）

这四道闸是给「静默失败」用的，判据本身必须钉死：阈值边界错一格，
就会把死 rig 放过（今天的三次假绿都是这么来的）。
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from bind import bind_gate as bg    # noqa: E402
import rigcheck_util as u  # noqa: E402

OK, BAD = 0, []


def check(name, cond, detail=""):
    global OK
    if cond:
        OK += 1
    else:
        BAD.append((name, detail))


# G1 最大件占比
check("G1 边界：刚好 0.40 放行", bg.share_verdict(0.40, 0.40) == "OK")
check("G1 0.401 判 FAIL", bg.share_verdict(0.401, 0.40) == "FAIL")
check("G1 校服实测 0.525 判 FAIL", bg.share_verdict(0.525, 0.40) == "FAIL")
check("G1 整模 0.95 判 FAIL", bg.share_verdict(0.95, 0.40) == "FAIL")

# G2 覆盖率
check("G2 1.00 放行", bg.coverage_verdict(1.0, 0.99) == "OK")
check("G2 0.99 放行", bg.coverage_verdict(0.99, 0.99) == "OK")
check("G2 0.953 判 FAIL", bg.coverage_verdict(0.953, 0.99) == "FAIL")
check("G2 0.00 判 FAIL（整模 heat 全灭）", bg.coverage_verdict(0.0, 0.99) == "FAIL")

# G3 死骨
check("G3 2.0mm 放行", bg.motion_verdict(2.0, 2.0) == "OK")
check("G3 1.99mm 判 DEAD", bg.motion_verdict(1.99, 2.0) == "DEAD")
check("G3 0.3mm 判 DEAD", bg.motion_verdict(0.3, 2.0) == "DEAD")

# G4 单骨吞权重
check("G4 0.24 放行（校服头骨那档）", bg.owner_verdict(0.24, 0.30) == "OK")
check("G4 0.35 报警", bg.owner_verdict(0.35, 0.30) == "WARN")

# 位移：纯平移 3mm
a = [[0, 0, 0], [0, 0, 1]]
b = [[0.003, 0, 0], [0.003, 0, 1]]
check("位移 3mm 读得准", abs(bg.max_disp(a, b) - 3.0) < 1e-6, "%.4f" % bg.max_disp(a, b))
check("零位移读 0", bg.max_disp(a, a) == 0.0)
check("形状不匹配不炸", bg.max_disp(a, [[0, 0, 0]]) == 0.0)
check("空集不炸", bg.max_disp([], []) == 0.0)

# 阈值默认值不能被悄悄改（改口径要用户拍板）
check("默认阈值写死", (bg.DEFAULT_PROBES[0] == "DEF-upper_arm.L"
                     and len(bg.DEFAULT_PROBES) == 9), str(bg.DEFAULT_PROBES))


# ── G6 动作抽检（2026-12-06）：闸门里必须有一道问「动起来对不对」 ──
_src = (HERE / "bind/bind_gate.py").read_text(encoding="utf-8") if "HERE" in dir() else ""
check("GATE_REV 升到 4（G6 + G7 + G8）", "GATE_REV = 4" in _src, "版本没随新闸变化")
check("G6 阈值取自 rig_profile（不另立一套）",
      "rp.ACCEPT_STRETCH_SKIN" in _src and "rp.ACCEPT_STRETCH_HAIR" in _src
      and "rp.ACCEPT_STRETCH_CLOTH" in _src)
check("G6 用 p99.9 判词（不看单边最大值）", "ps.verdict(rows6, lim6)" in _src)
check("G6 扫完清姿势", "ps._clear(arm)" in _src)
check("G6 进 FAIL 汇总", '("G6", g6)' in _src)
check("汇总按前缀匹配（G6 返回 FAIL SKIN+CLOTH，等值比较会漏）",
      "def fail_codes(" in _src and 'startswith("FAIL")' in _src)
_bg = __import__("importlib").import_module("bind_gate") if "HERE" in dir() else None
if _bg:
    check("fail_codes：FAIL SKIN+CLOTH 进汇总", _bg.fail_codes((("G6", "FAIL SKIN+CLOTH"),)) == ["G6"])
    check("fail_codes：SKIP/OK 不进汇总",
          _bg.fail_codes((("G7", "SKIP"), ("G1", "OK"))) == [])
    _sum1 = _bg.gate_verdict_summary((("G6", "OK"), ("G6t", "FAIL CLOTH")),
                                     (("G6", "OK"), ("G6t", "FAIL CLOTH")))
    check("G6t FAIL 显式进 FAIL 汇总（不再靠改写 g6 隐式合并）", _sum1["fail"] == ["G6t"], str(_sum1))
    _sum2 = _bg.gate_verdict_summary((("G6", "OK"), ("G6t", "WARN SKIN")),
                                     (("G6", "OK"), ("G6t", "WARN SKIN")))
    check("G6t WARN 进 warns 列表", _sum2["warns"] == ["G6t"], str(_sum2))
    _sum3 = _bg.gate_verdict_summary((("G1", "OK"), ("G6t", "OK")), (("G4", "OK"),))
    check("全 OK 无 fail/warn", _sum3 == {"fail": [], "warns": []}, str(_sum3))
check("G6t 进 FAIL 汇总（显式项）", '("G6t", g6t)' in _src)
check("G6t 不再靠 g6 改写合并", 'g6t.startswith("FAIL") and g6 != "FAIL"' not in _src)
check("G6 可关（流水线提速）", '"deform-check"' in _src)


# 作用域闸：gate 不能只看主骨架网格而静默漏掉未绑定件/其他骨架件
check("GATE 作用域：未绑定进 FAIL 汇总", '("UNBOUND", "FAIL")' in _src)
check("GATE 作用域：其他骨架进 FAIL 汇总", '("OTHER_ARMATURE", "FAIL")' in _src)
check("GATE 作用域：报告带 scope 字段", '"scope": {"verdict": _scope_v' in _src)

# ── G7 穿透（2026-12-07）：补 G6 的盲区「整件搬错」，但前提必须先查 ──
_pu = (HERE / "core" / "mesh_penetration_util.py").read_text(encoding="utf-8") if "HERE" in dir() else ""
check("GATE_REV 升到 4（G8 真实动作参与度）", "GATE_REV = 4" in _src)
check("G7 阈值默认 3 对（hair 类变号）", '"pen-hair-max", 3' in _src)
check("G7 计入 FAIL 汇总", '("G7", g7)' in _src)
check("G7 可关", '"pen-check"' in _src)
check("穿透前提不成立时 SKIP 而不是 OK",
      'return "SKIP"' in _pu and "件间无贴合面" in _pu and "无 hair 类件" in _pu)

# Explicitly test coverage, not just the presence of "SKIP" in the script.
from mesh import mesh_penetration_util as _penetration
_cell = {"bone": "DEF-upper_arm.L", "x": 60, "z": 0, "by_klass": {"hair": 0},
         "flips": 0, "max_mm": 0.0}
check("G7 no executed probes is not green",
      _penetration.verdict([], n_links=3, n_hair_pieces=1, n_hair_links=3)[0] == "SKIP")
check("G7 body-only links cannot support hair QA",
      _penetration.verdict([_cell], n_links=3, n_hair_pieces=1, n_hair_links=0)[0] == "SKIP")
check("G7 measured directional hair links with no flips keep OK",
      _penetration.verdict([_cell], n_links=3, n_hair_pieces=1, n_hair_links=1)[0] == "OK")
_cell_bad = _cell | {"by_klass": {"hair": 4}, "flips": 4}
check("G7 four flips still fail at the same threshold",
      _penetration.verdict([_cell_bad], n_links=8, n_hair_pieces=1, n_hair_links=4)[0] == "FAIL")

# T1 动作烟测前置（docs/1108）+ 同件指纹（docs/1109 §二）：U2 没跑烟测 → 不许进 U3/U4
import hashlib as _hashlib  # noqa: E402
import shutil as _shutil  # noqa: E402
import tempfile as _tempfile  # noqa: E402

_tmp = Path(_tempfile.mkdtemp(prefix="smoke_ev_"))
try:
    _blend = _tmp / "x.blend"
    _blend.write_bytes(b"evidence-v1\n")
    _sha = _hashlib.sha256(_blend.read_bytes()).hexdigest()[:12]

    def _ev(g6="OK", g8="SKIP", blend="x.blend", blend_sha=_sha):
        # 指纹落在 bindgate 块（与 run.py --register 写的位置一致），不塞进 motion_smoke
        return {"bindgate": {
            "rev": u.rule_rev("bind_gate"),
            "verdict": "OK",
            "motion_smoke": {"ran": True, "g6": g6, "g8": g8, "clip": 1},
            "blend": blend, "blend_sha": blend_sha,
        }}

    smoke_ok, _why = u.motion_smoke_ok({"bindgate": {"verdict": "OK"}})
    check("烟测未跑 → 不得 U3", smoke_ok is False)
    smoke_ok, _why = u.motion_smoke_ok(_ev(g8="SKIP"), _tmp)
    check("G6 跑过、G8 无 clip、指纹同 → 放行", smoke_ok is True, _why)
    smoke_ok, _why = u.motion_smoke_ok(_ev(g6="FAIL"), _tmp)
    check("烟测 G6 FAIL → 不得 U3", smoke_ok is False)

    _blend.write_bytes(b"evidence-v2-after-rebake\n")   # 重刷权重：同路径、新字节
    smoke_ok, _why = u.motion_smoke_ok(_ev(), _tmp)
    check("重刷权重后旧 ran 不得放行（指纹不一致）",
          smoke_ok is False and "不一致" in _why, _why)
    smoke_ok, _why = u.motion_smoke_ok(_ev(blend_sha=""), _tmp)
    check("旧证据缺 blend_sha → 不放行", smoke_ok is False, _why)
    smoke_ok, _why = u.motion_smoke_ok(_ev(blend=""), _tmp)
    check("旧证据缺 blend 路径 → 不放行", smoke_ok is False, _why)
    _blend.unlink()
    smoke_ok, _why = u.motion_smoke_ok(_ev(), _tmp)
    check("证据指向的 blend 丢失 → 不放行", smoke_ok is False, _why)
finally:
    _shutil.rmtree(_tmp, ignore_errors=True)

_src_run = (HERE / "run.py").read_text(encoding="utf-8")
check("--register 写 12 位 blend_sha（比对口径同源）",
      "sha256_of(blend, short=12)" in _src_run)
check("--register 只落主件（副件不覆盖主账）", "REGISTER_REFUSE" in _src_run)
check("--register 拒收非 reports/bindgate 读数", "不在 _rigcheck/reports/bindgate/" in _src_run)
check("--register 落 failed 清单（报告没了也能读出哪条红）", '"failed": failed' in _src_run)

# G6t 躯干弯折的探针规格（纯函数）
_tb, _dg = bg.torso_spec("DEF-spine.002,DEF-spine.003", "30,45", {"DEF-spine.002", "DEF-spine.003"})
check("G6t 取到两根存在骨", _tb == ["DEF-spine.002", "DEF-spine.003"], str(_tb))
check("G6t 角度正负都扫", _dg == [-30, 30, -45, 45], str(_dg))
_tb2, _ = bg.torso_spec("DEF-spine.002,DEF-nope", "45", {"DEF-spine.002"})
check("G6t 剔掉不存在的骨（不许静默放过）", _tb2 == ["DEF-spine.002"], str(_tb2))
check("G6t 坏角度被忽略", bg.torso_spec("", "abc,45", set(bg.TORSO_BONES))[1] == [-45, 45])
from tools.rig.rig_bind_semantics import Bone as _TorsoBone, inspect as _inspect_torso

for _names in [
    ("DEF-hips", "DEF-spine", "DEF-chest", "DEF-neck"),
    ("mixamorig:Hips", "mixamorig:Spine", "mixamorig:Spine1", "mixamorig:Neck"),
    ("Hip", "Spine01", "Spine02", "Neck"),
]:
    _rig = _inspect_torso([_TorsoBone(n, _names[i - 1] if i else None, (0, 0, i / 10))
                          for i, n in enumerate(_names)])
    check("Generic torso uses deform ancestry", bg.torso_spec(None, "30", set(_names), rig=_rig)[0]
          == list(_names[1:3]), str(_names))
    check("Explicit missing request never falls back",
          bg.torso_spec("no_such_bone", "30", set(_names), rig=_rig)[0] == [])
    _broken = _inspect_torso([_TorsoBone(_names[1], None, (0, 0, 0)),
                             _TorsoBone(_names[2], None, (0, 0, 1))])
    check("Unrelated spine names are not a chain",
          bg.torso_spec(None, "30", set(_names), rig=_broken)[0] == [])
check("Arm-only green is not torso coverage", bg.torso_coverage("OK", [], [-30, 30], 0)[0] == "SKIP")
check("Arm-only red remains red", bg.torso_coverage("FAIL CLOTH", [], [-30, 30], 0)[0] == "FAIL CLOTH")
check("Named probes with no measured rows do not pass",
      bg.torso_coverage("OK", ["DEF-spine"], [-30, 30], 0)[1]["reason"] == "no_torso_rows")
check("Measured rows retain the verdict",
      bg.torso_coverage("OK", ["DEF-spine"], [-30, 30], 2)[0] == "OK")

# 落点判据本体（纯函数，不经 Blender）
check("读数在 reports/bindgate/ → 收", u.is_reports_under("reports/bindgate/a.json", "bindgate"))
check("_rigcheck 前缀也认", u.is_reports_under("_rigcheck/reports/bindgate/a.json", "bindgate"))
check("散在 docs/ → 拒", not u.is_reports_under("docs/bindgate.json", "bindgate"))
check("仓外绝对路径 → 拒", not u.is_reports_under("/tmp/s3_fn/bindgate.json", "bindgate"))
check("reports 根下但不在 bindgate/ → 拒", not u.is_reports_under("reports/other/a.json", "bindgate"))
check("bindgate2 不算 bindgate/", not u.is_reports_under("reports/bindgate2/a.json", "bindgate"))


# G6t 双判：p99.9 + 尖刺占比（0.5%）——小春 9.03% vs 好件 ≤0.01%
from pose import pose_sweep as _ps


def _rw(p999, rate, cls="cloth", part="cloth_top"):
    return [{"bone": "DEF-spine.003", "x": 70, "z": 0, "part": part, "class": cls,
             "ratio": p999, "p999": p999, "spikes": 0, "spike_rate": rate, "at": [0, 0, 0]}]


_lim, _sp = {"cloth": 3.0}, {"cloth": 0.005}
check("尖刺 9% → FAIL", _ps.verdict(_rw(2.0, 0.09), _lim, _sp)[1].startswith("FAIL"))
check("尖刺 0.01% → OK", _ps.verdict(_rw(2.0, 0.0001), _lim, _sp)[1] == "OK")
check("p99.9 5× → FAIL", _ps.verdict(_rw(5.0, 0.0), _lim, _sp)[1].startswith("FAIL"))
check("不传 spike_limits → 老行为", _ps.verdict(_rw(2.0, 0.09), _lim)[1] == "OK")

# ── 形变模型自报（ADR §二十.11）───────────────────────────────────────
# 多段 B-Bone 的骨架（Rigify 8/10 段）与自建 geo_rig（0 段）**不是同一把尺**：
# 顶点按参数落到某一段拿该段矩阵，相邻顶点跨段就跳变（unicorn cloth_top 4.34× 的真因）。
check("deform: 多段 B-Bone 骨架默认 bbone", bg.resolve_deform_model("", 52) == "bbone")
check("deform: 没有 B-Bone 的骨架默认 lbs", bg.resolve_deform_model("", 0) == "lbs")
check("deform: 显式 lbs 覆盖缺省", bg.resolve_deform_model("lbs", 52) == "lbs")
check("deform: 显式 bbone 覆盖缺省", bg.resolve_deform_model("bbone", 0) == "bbone")

# R44：G7 长发-手臂碰撞豁免（纯函数，不依赖 Blender）
_rows = [{"bone": "DEF-upper_arm.L", "by_klass": {"hair": 3, "skin": 1},
          "hair_dragged": 2, "flips": 4},
         {"bone": "DEF-spine.004", "by_klass": {"hair": 1}, "hair_dragged": 0, "flips": 1}]
_out, _n = bg.apply_hair_arm_exempt([dict(r, by_klass=dict(r["by_klass"])) for r in _rows], 0.0)
check("G7 豁免: 臂骨格 hair 账搬进 *_exempt", _n == 3 and _out[0]["by_klass"]["hair"] == 0
      and _out[0]["hair_exempt"] == 3 and _out[1]["by_klass"]["hair"] == 1)
check("G7 豁免: hair_dragged 同步归零",
      _out[0]["hair_dragged"] == 0 and _out[0]["hair_dragged_exempt"] == 2)
_out2, _n2 = bg.apply_hair_arm_exempt([dict(_rows[0], by_klass=dict(_rows[0]["by_klass"]))], 5.0)
check("G7 豁免: 长发真吃了臂骨权重时不动账", _n2 == 0 and _out2[0]["by_klass"]["hair"] == 3)

# R45：并集口径（纯函数，不依赖 Blender）——拆件前后必须读出同一套数
import numpy as _np
import measure_metrics as _mm
_l0 = _np.array([0.01, 0.02, 0.02, 0.05, 0.001])   # 最后一条是退化边，必须被过滤
_l1 = _np.array([0.03, 0.05, 0.052, 0.16, 0.9])
_one = _mm.union_metrics([(_l0, _l1)])
check("union: 与整件一次量读数一致", abs(_one["n"] - 4) == 0 and _one["n"] == 4)
_two = _mm.union_metrics([(_l0[:2], _l1[:2]), (_l0[2:], _l1[2:])])
check("union: 拆成两件后 p99.9/尖刺不变（分组不抬高百分位）",
      abs(_one["p999"] - _two["p999"]) < 1e-9
      and abs(_one["spike_rate"] - _two["spike_rate"]) < 1e-12
      and _one["spikes"] == _two["spikes"] == 3)
check("union: 退化边不计入 n", _one["n"] == 4)

# G2b 件级零权重（2026-12-09）：方向和 fit_probe 的骨→件 EMPTY 对称
_v, _z, _p = bg.part_weight_verdict([("hair_long_L", 7136, 7136), ("head", 0, 4501)])
check("G2b: 整件零权重判 FAIL 且点名该件", _v == "FAIL" and [r[0] for r in _z] == ["hair_long_L"])
_v, _z, _p = bg.part_weight_verdict([("eye_R", 52, 52)])
# 2026-12-10 口径改：整件零权重与大小无关、一律算全零（min_verts 只管「部分零权重」）。
# 本条 2026-12-09 写的是「52 顶点挂饰件豁免」，实现改后它一直红——而这个文件当时
# 判据全在顶层、又没有 __main__ 守卫，CI 的 discover 只看到一个导入错，没人改。
check("G2b: 52 顶点整件全零也判红（12-10 起与大小无关）",
      _v == "FAIL" and [r[0] for r in _z] == ["eye_R"])
_v, _z, _p = bg.part_weight_verdict([("body", 650, 1309)])
check("G2b: 一半零权重只记账不判红", _v == "OK" and not _z and len(_p) == 1)
_v, _z, _p = bg.part_weight_verdict([("p199", 199, 199), ("p200", 200, 200)])
check("G2b: 199 / 200 顶点整件全零都判红（min_verts 只管部分零权重）",
      _v == "FAIL" and [r[0] for r in _z] == ["p199", "p200"])
_v, _z, _p = bg.part_weight_verdict([("a", 300, 300), ("b", 250, 250), ("c", 0, 400)])
check("G2b: 多件零权重全点名", _v == "FAIL" and len(_z) == 2)

# G8 选片（2026-12-09）：别人的动作不能拿来判自己
class _Slot:
    def __init__(self, ident):
        self.identifier = ident


class _Act:
    def __init__(self, name, idents):
        self.name = name
        self.slots = [_Slot(i) for i in idents]


_acts = [_Act("walk_cycle", ["OBMatsuri_Rig"]), _Act("idle", ["OBMatsuri_Rig"]),
         _Act("agree_retarget", ["OBKoharu_Sym_Rig"]), _Act("legacy_pose", [])]
_own = bg.own_clip_actions(_acts, "Koharu_Tripo_Refit_Rig")
check("G8: 只留下属于本骨架的 action（别人的 slot 全挡）",
      [a.name for a in _own] == ["legacy_pose"])
_own2 = bg.own_clip_actions(_acts, "Matsuri_Rig")
check("G8: 换成 matsuri 骨架时，走路片能选上",
      sorted(a.name for a in _own2) == ["idle", "legacy_pose", "walk_cycle"])
_pick = bg.pick_clip_actions(_acts, "Matsuri_Rig", None, 2)
check("G8: 默认选片走路优先", _pick and _pick[0].name == "walk_cycle" and len(_pick) == 2)
_pick2 = bg.pick_clip_actions(_acts, "Koharu_Tripo_Refit_Rig", ["agree_retarget"])
check("G8: --clip-pick 显式给名时原样透传（允许借名复查）",
      [a.name for a in _pick2] == ["agree_retarget"])
check("G8: 没有本骨架的片子时选空 → 上层判 SKIP",
      bg.pick_clip_actions([_Act("x", ["OBOther"])], "Koharu_Tripo_Refit_Rig") == [])

# 收口放在最后：上面 T1 段若早退，那几条「烟测未跑 → 不得 U3」永远不会影响 rc
# （2026-12-08 实测：旧版在 G7 段后就 sys.exit，T1 三条只打印断言、从不计红）
if BAD:
    print("FAIL %d 项：" % len(BAD))
    for n, d in BAD:
        print("  -", n, d)
    sys.exit(1)
# G9 骨架摊派（ADR §二十.65）
check("G9 0 断链判 OK", bg.chain_verdict(0) == "OK")
check("G9 默认模式：10 断链只 WARN", bg.chain_verdict(10) == "WARN")
check("G9 fail 模式：10 断链判 FAIL", bg.chain_verdict(10, "fail") == "FAIL")
check("G9 off 模式：记 SKIP", bg.chain_verdict(10, "off") == "SKIP")

# G6 绝对下限（ADR §二十.65 十一）
_w = lambda mm: {"skin": {"abs_p999_mm": mm}, "hair": None, "cloth": None}
check("G6abs 2.40x/5mm 降 WARN", bg.abs_floor_verdict("FAIL SKIN", _w(5.0), 8.0) == "WARN SKIN")
check("G6abs 2.40x/9mm 仍 FAIL", bg.abs_floor_verdict("FAIL SKIN", _w(9.0), 8.0) == "FAIL SKIN")
check("G6abs 2.40x/11.5mm 仍 FAIL", bg.abs_floor_verdict("FAIL SKIN", _w(11.52), 8.0) == "FAIL SKIN")
check("G6abs floor=0 不降级", bg.abs_floor_verdict("FAIL SKIN", _w(1.0), 0.0) == "FAIL SKIN")
check("G6abs 混合类有一类超线就 FAIL",
      bg.abs_floor_verdict("FAIL SKIN+CLOTH",
                           {"skin": {"abs_p999_mm": 4.0}, "cloth": {"abs_p999_mm": 9.0}}, 8.0)
      == "FAIL SKIN+CLOTH")
check("G6abs OK 不动", bg.abs_floor_verdict("OK", _w(1.0), 8.0) == "OK")

# G6 探针预设（ADR §二十.65 十三）：默认两骨不变，core/wide 才覆盖腿与腰
_sum4 = _bg.gate_verdict_summary((("G9", "SKIP"),),
                                 (("G9", "SKIP"), ("G10", "SKIP"), ("G6", "WARN SKIN")))
check("SKIP 不进 warns，WARN 才进", _sum4["warns"] == ["G6"], str(_sum4))
check("G3/G6 并发临时文件名按 pid 隔离",
      _bg.engine_tmp_path(111) != _bg.engine_tmp_path(222)
      and "111" in _bg.engine_tmp_path(111) and _bg.engine_tmp_path(111).endswith(".glb"))
check("G6 默认探针预设覆盖四肢与腰（wide）",
      bg.DEFAULT_DEFORM_BONES == "wide" and len(bg.expand_probes(bg.DEFAULT_DEFORM_BONES)) == 10)
check("探针预设 arm 两骨", bg.expand_probes("arm") == ["DEF-upper_arm.L", "DEF-upper_arm.R"])
check("探针预设 core 含髋与腰",
      bg.expand_probes("core") == ["DEF-upper_arm.L", "DEF-upper_arm.R",
                                   "DEF-thigh.L", "DEF-thigh.R", "DEF-spine.005"])
check("探针预设 wide 十骨含腰",
      len(bg.expand_probes("wide")) == 10 and "DEF-spine.005" in bg.expand_probes("wide"))
check("探针逗号表原样解析", bg.expand_probes("DEF-thigh.L, DEF-spine.005")
      == ["DEF-thigh.L", "DEF-spine.005"])

# G10 手指计数（ADR §二十.65 十九）
_i = lambda l, r: [{"side": "L", "digits": l}, {"side": "R", "digits": r}]
check("G10 5/5 判 OK", bg.finger_gate_verdict(_i(5, 5)) == "OK 5")
check("G10 6/6 默认只有 WARN", bg.finger_gate_verdict(_i(6, 6)).startswith("WARN"))
check("G10 6/6 fail 模式判 FAIL", bg.finger_gate_verdict(_i(6, 6), 5, "fail").startswith("FAIL"))
check("G10 少指也报", bg.finger_gate_verdict(_i(4, 5)).startswith("WARN"))
check("G10 off 记 SKIP", bg.finger_gate_verdict(_i(6, 6), 5, "off") == "SKIP")
check("G10 无手件 SKIP", bg.finger_gate_verdict([]) == "SKIP")
_w = lambda l, r, wl, wr: [{"side": "L", "digits": l, "web": {"max_ratio": wl}},
                          {"side": "R", "digits": r, "web": {"max_ratio": wr}}]
check("G10 5/5 但蹼 0.71 → OK（未过 0.85）", bg.finger_gate_verdict(_w(5, 5, 0.38, 0.71)) == "OK 5")
check("G10 5/5 但蹼 0.92 → WARN 连蹼", "连蹼" in bg.finger_gate_verdict(_w(5, 5, 0.38, 0.92)))
check("G10 蹼阈值可调 0.6", "连蹼" in bg.finger_gate_verdict(_w(5, 5, 0.38, 0.71), 5, "warn", 0.6))
check("G10 fail 模式连蹼也 FAIL", bg.finger_gate_verdict(_w(5, 5, 0.38, 0.92), 5, "fail").startswith("FAIL"))
check("G10 14 根记低置信而不是多指 9 根", "低置信" in bg.finger_gate_verdict(_i(10, 14)))
# 反向判据（ADR 十九补八）：指尖数做对但几何弄脏 → 必须 FAIL，不能靠「变 5 了」过关
_g = lambda verdict, p95, sx: [{"side": "L", "digits": 5, "geo": {"verdict": verdict}},
                               {"side": "R", "digits": 5,
                                "geo": {"verdict": verdict, "edge": {"p95": p95},
                                        "self_intersect": sx}}]
check("G10 5/5 且几何 FAIL → FAIL 改件脏", bg.finger_gate_verdict(_g("FAIL", 2.6, 2)).startswith("FAIL"))
check("G10 5/5 且几何 PASS → OK 5", bg.finger_gate_verdict(_g("PASS", 1.0, 0)) == "OK 5")
check("G10 8 根仍按多指报（不触发低置信）", "低置信" not in bg.finger_gate_verdict(_i(8, 8)))

# Phase B1 helpers：选项默认值 / 权重统计 / 刚体行 / 自动切面，纯 Python 假对象可测
_o0, _c0 = bg.parse_gate_options([])
check("B1 默认阈值集中解析", _c0["max_share"] == 0.40 and _c0["min_cov"] == 0.99
      and _c0["min_move"] == 2.0 and _c0["max_owner"] == 0.30
      and _c0["chain_mode"] == "warn" and _c0["g6_abs"] == 8.0
      and _c0["probes"] == list(bg.DEFAULT_PROBES)
      and _c0["probe_empty"] == set() and not _c0["quiet"] and not _c0["engine"], str(_c0))
_o1, _c1 = bg.parse_gate_options(
    ["--", "--max-share", "0.5", "--quiet", "--engine", "1",
     "--probe-bones", "A, B", "--probe-empty", "X", "--chain-mode", "FAIL"])
check("B1 显式选项覆盖默认值", _c1["max_share"] == 0.5 and _c1["quiet"] and _c1["engine"]
      and _c1["probes"] == ["A", "B"] and _c1["probe_empty"] == {"X"}
      and _c1["chain_mode"] == "fail", str(_c1))
check("B1 finger-mode off 走纯 Python 路径", bg.run_finger_gate({"finger-mode": "off"})
      == ([], "SKIP", "off"))

class _GR:
    def __init__(self, group, weight):
        self.group = group
        self.weight = weight

class _V:
    def __init__(self, index, groups):
        self.index = index
        self.groups = groups

class _VG:
    def __init__(self, name):
        self.name = name

class _MD:
    def __init__(self, vs):
        self.vertices = vs

class _M:
    def __init__(self, name, groups, vs):
        self.name = name
        self.vertex_groups = [_VG(g) for g in groups]
        self.data = _MD([_V(i, gs) for i, gs in enumerate(vs)])

_good, _worst, _stuck = bg.weight_coverage(
    [_M("m1", ["DEF-a", "other"], [[_GR(0, 1.0)], [_GR(0, 0.0)], [_GR(1, 1.0)]])],
    {"DEF-a"})
check("B1 weight_coverage 只认变形骨正权重", _good == 1 and _worst == ("m1", 2, 3), (_good, _worst))
check("B1 weight_coverage 记录零权重位掩码", _stuck["m1"].tolist() == [False, True, True], str(_stuck))
_tot = bg.deform_owner_totals(
    [_M("m1", ["DEF-a", "other"], [[_GR(0, 1.0), _GR(1, 2.0)], [_GR(0, 0.5), _GR(5, 9.0)]])],
    {"DEF-a"})
check("B1 deform_owner_totals 累加变形骨并跳过越界组", _tot == {"DEF-a": 1.5}, str(_tot))
_rr, _dr = bg.rigid_part_rows([
    _M("empty", [], []),
    _M("m1", ["A", "B"], [[_GR(0, 1.0)], [_GR(0, 1.0)], [_GR(0, 0.6), _GR(1, 0.4)]]),
])
check("B1 rigid_part_rows 空件跳过、单骨件计数", _rr == [("m1", 2, 3)], str(_rr))
check("B1 rigid_part_rows 主导骨比例", _dr == [("m1", 0.8, 3, "A")], str(_dr))

# G3 helper：探针期静音约束并在 finally 恢复；缺骨/expected_empty 不判死
class _C:
    def __init__(self):
        self.mute = False

class _PB:
    def __init__(self):
        self.constraints = [_C()]
        self.rotation_mode = "QUATERNION"
        self.matrix_basis = [1.0, 2.0]
        self.rotation_euler = (0.0, 0.0, 0.0)

class _Arm:
    def __init__(self):
        self.pose = type("_Pose", (), {"bones": {"DEF-hand.L": _PB()},
                                      "get": lambda self, k: self.bones.get(k)})()
        self.pose.__dict__["bones"] = self.pose.bones
        self._pb = self.pose.bones["DEF-hand.L"]

class _FakeBpy:
    def __init__(self):
        self.context = type("_Ctx", (), {})()
        self.context.view_layer = type("_VL", (), {"update": staticmethod(lambda: None)})()
        self.context.evaluated_depsgraph_get = staticmethod(lambda: None)

_bg_bpy = bg.bpy
_bg_eval = bg._eval_pts
_arm3 = _Arm()
_pb3 = _arm3._pb
_calls3 = []
def _fake_eval(meshes, dg):
    _calls3.append(1)
    return [[[0.0, 0.0, 0.0]]] if len(_calls3) % 2 else [[[0.01, 0.0, 0.0]]]
bg.bpy = _FakeBpy()
bg._eval_pts = _fake_eval
try:
    _g3, _m3, _d3, _mut3 = bg.run_bone_live_gate(
        _arm3, [], ["DEF-hand.L", "DEF-missing"], {"EXP"}, 20.0, 2.0, 1)
    check("B1 G3 helper 缺骨不判死且记录类型",
          _g3 == "OK" and len(_d3) == 0
          and [m[4] for m in _m3] == ["deform", "missing"], str(_m3))
    check("B1 G3 helper 探针静音数、姿态与约束恢复",
          _mut3 == 1 and _pb3.rotation_mode == "QUATERNION"
          and _pb3.matrix_basis == [1.0, 2.0]
          and _pb3.constraints[0].mute is False, (_mut3, _pb3.rotation_mode))
    _calls3.clear()
    bg._eval_pts = lambda meshes, dg: [[[0.0, 0.0, 0.0]]]
    _g3d, _m3d, _d3d, _ = bg.run_bone_live_gate(
        _arm3, [], ["DEF-hand.L", "EXP"], set(), 20.0, 2.0, 1)
    check("B1 G3 helper 零位移判死骨", _g3d == "FAIL" and _d3d == ["DEF-hand.L"], str(_m3d))
    _g3e, _m3e, _d3e, _ = bg.run_bone_live_gate(
        _arm3, [], ["EXP"], {"EXP"}, 20.0, 2.0, 1)
    check("B1 G3 helper expected_empty 记 SKIP 不判死",
          _g3e == "OK" and _d3e == [] and _m3e[0][4] == "expected_empty", str(_m3e))
finally:
    bg.bpy = _bg_bpy
    bg._eval_pts = _bg_eval

import core as _core_pkg  # noqa: E402
_has_sc = hasattr(_core_pkg, "section_compare")
_old_sc = getattr(_core_pkg, "section_compare", None)
_core_pkg.section_compare = type("_FakeSC", (), {
    "hottest_z": staticmethod(lambda part, bone, deg: (None, 0)),
    "render_slice": staticmethod(lambda *a, **k: ""),
})()
try:
    check("B1 auto_section 无热边返回二元组不炸", bg.auto_section(
        {}, "part", "bone", 30, "/tmp/x.png") == ("", None))
finally:
    if _has_sc:
        _core_pkg.section_compare = _old_sc
    else:
        delattr(_core_pkg, "section_compare")

# B1.2 G9 helper：统计正权重骨、找断链、标签表只豁免链内零权重过桥
class _GB:
    def __init__(self, name, parent=None):
        self.name = name
        self.parent = parent

_r0 = _GB("root")
_a0 = _GB("A", _r0)
_b0 = _GB("B", _a0)
_c0 = _GB("C", _a0)
_m0 = _GB("MCH")
_d0 = _GB("D")
_arm9 = type("_Arm9", (), {"data": type("_D", (), {"bones": [_r0, _a0, _b0, _c0, _m0, _d0]})()})()
_vg = [type("_G9", (), {"name": n})() for n in ("A", "B", "C", "D")]
_vts = [
    type("_V", (), {"groups": [type("_GR", (), {"group": 0, "weight": 1.0})(),
                               type("_GR", (), {"group": 1, "weight": 0.5})(),
                               type("_GR", (), {"group": 2, "weight": 1.0})(),
                               type("_GR", (), {"group": 3, "weight": 0.0})()]})(),
]
_mesh9 = type("_M9", (), {"vertex_groups": _vg, "data": type("_MD", (), {"vertices": _vts})()})()
_w9, _bad9 = bg.skeleton_chain_gate(_arm9, [_mesh9], None)
check("B1.2 skeleton_chain_gate 权重骨与断链",
      _w9 == {"A", "B", "C"} and _bad9 == [["C", "A", 1]], (_w9, _bad9))

_old_bt = getattr(_core_pkg, "bone_tags", None)
_core_pkg.bone_tags = type("_BT", (), {
    "load": staticmethod(lambda p: {}),
    "built_tags": staticmethod(lambda d: [{"joints": ["C", "A"]}]),
})()
try:
    _w9e, _bad9e = bg.skeleton_chain_gate(_arm9, [_mesh9], "fake.json")
    check("B1.2 skeleton_chain_gate 链内标签豁免",
          _w9e == {"A", "B", "C"} and _bad9e == [], _bad9e)
finally:
    if _old_bt is None:
        delattr(_core_pkg, "bone_tags")
    else:
        _core_pkg.bone_tags = _old_bt

_rep_state = {
    "wsrc": "artist", "fail": [], "warns": ["G5"],
    "max_share": 0.4, "min_cov": 0.9, "min_move": 2.0, "min_verts": 10,
    "max_owner": 0.6, "probe_deg": 30.0,
    "arm": type("_ArmR", (), {"name": "Rig"})(), "meshes": [1], "total": 4,
    "_scope": {"unbound": [], "other": []}, "_scope_v": "OK", "o": {"finger-expect": 5},
    "g1": "OK", "big": 1, "g2": "OK", "cov": 1.0, "worst": None,
    "g3": "OK", "moves": [("DEF-hand.L", 10.0, 2, "DEF-hand.L", "deform")],
    "probe_empty": {"EXP"}, "dead": [],
    "g4": "OK", "owner": 0.25, "top": [("B", 1.0)],
    "g5": [], "height": 1.6, "g2b": "OK", "part_zero": [], "part_partial": [],
    "g8": "SKIP", "clip_info": {},
    "g10": "OK", "finger_mode": "warn", "finger_rows": [],
    "g9": "OK", "chain_mode": "warn", "weighted": {"A", "B"}, "chain_bad": [],
    "engine": False, "dm": "lbs", "union_all": False, "union": False,
    "union_class": "cloth", "bb_multi": [],
    "g6": "SKIP", "g6_raw": "SKIP", "g6_shot": "", "worst6": {}, "rows6": [],
    "g6t": "SKIP", "torso_probe": {"reason": ""}, "tclasses": {"cloth"},
    "worst_t": {}, "wt": {}, "wpart": "", "wbone": "",
    "sect_png": "", "sect_mat": "", "mat_cells": "", "mat_rows": [], "rows_t": [],
    "tb": [], "arm_b": [], "arm_parts": [], "pb_all": {}, "_bmap": {},
    "g7": "SKIP", "pen": {},
    "g6r": "OK", "rigid_share": 0.0, "raw_share": 0.0, "g6r_raw": "OK",
    "acc_rows": [], "acc_share": 0.0, "acc_verdict": "OK",
    "rigid_parts": [("acc", 3)], "dom_bad": [("acc", 0.125, 3)],
}
_doc = bg.build_gate_report(bg.GateReportState(**_rep_state))
check("B1.2 build_gate_report 顶层与核心字段",
      _doc["rev"] == bg.GATE_REV and _doc["weights_source"] == "artist"
      and _doc["verdict"] == "OK" and _doc["fail"] == []
      and _doc["g1"] == {"verdict": "OK", "max_share": 0.25, "parts": 1, "verts": 4}
      and _doc["g4"]["top"] == [["B", 1.0]], _doc["g1"])
check("B1.2 build_gate_report 嵌套读数与判定",
      _doc["g3"]["moves"]["DEF-hand.L"] == {"max_mm": 10.0, "n_moved": 2,
                                            "as": "DEF-hand.L", "bone_type": "deform"}
      and _doc["g9"] == {"verdict": "OK", "mode": "warn", "weighted": 2, "broken": []}
      and _doc["g6r"]["dom_parts"] == [{"part": "acc", "share": 0.125, "verts": 3}]
      and _doc["g10"]["expect"] == 5
      and _doc["g2b"] == {"verdict": "OK", "zero_parts": [], "partial_parts": []},
      _doc["g9"])
_fail_state = dict(_rep_state, fail=["G3"])
_docf = bg.build_gate_report(bg.GateReportState(**_fail_state))
check("B1.2 build_gate_report FAIL 状态", _docf["verdict"] == "FAIL" and _docf["fail"] == ["G3"])

# B1.3 阶段结果显式化：G6r 严格/策略分离、豁免记录、G8 未启用状态、汇总结论
_rmesh = _M("solo", ["A"], [[_GR(0, 1.0)], [_GR(0, 1.0)]])
_rig = bg.run_rigid_gate([_rmesh], 2, warn=0.03, fail=0.10, part_min_verts=1,
                         accessory_ext=0.0)
check("B1.3 run_rigid_gate 输出严格读数/策略判词/豁免结构",
      _rig.raw_verdict == "FAIL" and _rig.verdict == "FAIL"
      and _rig.raw_parts == [("solo", 2)] and _rig.rigid_parts == [("solo", 2)]
      and set(_rig.exemptions) == {"tags", "head", "accessories", "distal"}
      and any("GATE G6r rigid_parts FAIL" in line for line in _rig.logs),
      (_rig.raw_verdict, _rig.verdict, _rig.exemptions))
_clip_off = bg.run_clip_gate(None, [], enabled=False)
check("B1.3 run_clip_gate 未启用时明确 SKIP 且不执行",
      _clip_off.verdict == "SKIP" and _clip_off.ran is False
      and _clip_off.used == [] and _clip_off.skipped == [], vars(_clip_off))
class _ArmSum:
    def get(self, k):
        return "rebuild" if k == "rigcheck_weights_source" else None
_sum = bg.summarize_gate_verdict(
    {"unbound": [], "other": []}, g1="OK", g2="OK", g2b="OK", g3="OK", g4="WARN",
    g5=[("x", 0.5)], g6="OK", g6t="SKIP", g6r="WARN", g7="SKIP", g8="OK",
    g9="OK", g10="SKIP", arm=_ArmSum())
check("B1.3 summarize_gate_verdict 输出阻断/警告/来源与日志",
      _sum.fail == [] and _sum.warns == ["G4", "G5", "G6r"]
      and _sum.weights_source == "rebuild"
      and _sum.log == "GATE verdict OK（G4/G5/G6r WARN）｜weights_source=rebuild", str(_sum))

# B1.5 G6t 阶段显式化：禁跑仍返回完整默认结构与件->骨集合，不丢报告字段
_tm = type("_TM", (), {"name": "cloth_x", "vertex_groups": [
    type("_TG", (), {"name": "DEF-spine"})(),
    type("_TG", (), {"name": "DEF-upper_arm.L"})(),
]})()
_tg = bg.run_torso_gate(None, [_tm], enabled=False, deform_enabled=True)
check("B1.5 run_torso_gate 未启用时显式 SKIP 且保留报告默认字段",
      _tg.verdict == "SKIP" and _tg.worst == {} and _tg.rows == []
      and _tg.bones == [] and _tg.probe["status"] == "unmeasured"
      and _tg.probe["reason"] == "disabled" and _tg.classes == {"cloth"}
      and _tg.pb_all == {"cloth_x": {"DEF-spine", "DEF-upper_arm.L"}}
      and _tg.wt == {} and _tg.worst_part == "" and _tg.worst_bone == ""
      and _tg.section_png == "", vars(_tg))
_tg2 = bg.run_torso_gate(None, [_tm], enabled=True, deform_enabled=False)
check("B1.5 run_torso_gate deform 关闭时不扫描",
      _tg2.verdict == "SKIP" and _tg2.probe["reason"] == "disabled", vars(_tg2))

# B1.6 静态门禁阶段显式化：G1/G2/G2b/G4/G5 与 G3/G10 日志格式
_p1 = bg.run_partition_gate([_M("a", [], [[], []]), _M("b", [], [[]])], 3, 0.40)
check("B1.6 run_partition_gate 读数与判词",
      _p1.big == 2 and _p1.total == 3 and abs(_p1.share - 2 / 3) < 1e-9
      and _p1.verdict == "FAIL" and _p1.log.startswith("GATE G1 part_share FAIL"),
      vars(_p1))
_hm = _M("m1", ["DEF-a", "other"], [[_GR(0, 1.0)], [_GR(0, 0.0)], [_GR(1, 1.0)]])
_h1 = bg.run_heat_coverage_gate([_hm], {"DEF-a"}, 3, 0.99)
check("B1.6 run_heat_coverage_gate 读数和零权重掩码",
      _h1.good == 1 and _h1.worst == ("m1", 2, 3) and _h1.verdict == "FAIL"
      and _h1.stuck["m1"].tolist() == [False, True, True]
      and "GATE G2 heat_cov FAIL" in _h1.log, vars(_h1))
_pw = bg.run_part_weight_gate([_hm], {"m1": bg.np.array([True, True, True])}, 200)
check("B1.6 run_part_weight_gate 整件零权重判红",
      _pw.verdict == "FAIL" and _pw.part_zero == [("m1", 3, 3)]
      and _pw.log.startswith("GATE G2b part_weights FAIL"), vars(_pw))
_ow = bg.run_owner_share_gate(
    [_M("m1", ["DEF-a", "other"], [[_GR(0, 1.0), _GR(1, 2.0)], [_GR(0, 0.5)]])],
    {"DEF-a"}, 0.30)
check("B1.6 run_owner_share_gate 读数与判词",
      _ow.verdict == "WARN" and _ow.owner == 1.0 and _ow.top == [("DEF-a", 1.5)]
      and _ow.log.startswith("GATE G4 owner_share WARN"), vars(_ow))
class _Z:
    def __init__(self, z): self.z = z
class _Mat1:
    def __matmul__(self, v): return v
class _MZ:
    def __init__(self):
        self.matrix_world = _Mat1()
        self.data = _MD([_V(0, []), _V(1, [])])
        self.data.vertices[0].co = _Z(0.0)
        self.data.vertices[1].co = _Z(1.0)
_bone_ok = type("_B", (), {"name": "A", "length": 0.5, "use_deform": True})()
_bone_long = type("_B", (), {"name": "LONG", "length": 0.9, "use_deform": True})()
_arm_ext = type("_A", (), {"data": type("_D", (), {"bones": [_bone_ok, _bone_long]})()})()
_ex = bg.run_bone_extent_gate(_arm_ext, [_MZ()], {"A"}, engine=False)
check("B1.6 run_bone_extent_gate 身高与可疑骨",
      abs(_ex.height - 1.0) < 1e-9 and _ex.verdict == "WARN"
      and _ex.suspicious == [("LONG", 0.9)]
      and _ex.log.startswith("GATE G5 bone_extent WARN"), vars(_ex))
check("B1.6 format_bone_live_log 保留阈值与死骨明细",
      "GATE G3 bone_live FAIL 转 20°" in bg.format_bone_live_log(
          "FAIL", [("DEF-a", 0.1, 1, None, "deform")], ["DEF-a"], 2, 20.0, 2.0, 20)
      and "探针期静音 2 个约束" in bg.format_bone_live_log(
          "FAIL", [("DEF-a", 0.1, 1, None, "deform")], ["DEF-a"], 2, 20.0, 2.0, 20))
check("B1.6 format_finger_count_log 无手件",
      bg.format_finger_count_log("SKIP", []).startswith("GATE G10 finger_count SKIP｜无手件"))

# B1.7 入口装配阶段显式化：形变模型选择、G9 链门禁封装
_bb = type("_BB", (), {"name": "DEF-spine", "bbone_segments": 8, "use_deform": True})()
_arm_dm = type("_ADM", (), {"data": type("_DDM", (), {"bones": [_bb]})()})()
_dm1 = bg.configure_deform_model(_arm_dm, {})
check("B1.7 configure_deform_model 多段 B-Bone 默认 bbone",
      _dm1.model == "bbone" and _dm1.bbone_multi == [("DEF-spine", 8)]
      and _bb.bbone_segments == 8 and "GATE deform_model bbone" in _dm1.log, vars(_dm1))
_dm2 = bg.configure_deform_model(_arm_dm, {"deform-model": "lbs"})
check("B1.7 configure_deform_model lbs 折叠 B-Bone",
      _dm2.model == "lbs" and _bb.bbone_segments == 1
      and "已折叠为单段" in _dm2.log, vars(_dm2))
_arm9.data.bones  # 已存在的 G9 假骨架
_w9c, _b9c = bg.skeleton_chain_gate(_arm9, [_mesh9], None)
_ch = bg.run_chain_gate(_arm9, [_mesh9], None, "warn")
check("B1.7 run_chain_gate 输出判词/权重骨/断链与日志",
      _ch.verdict == "OK" and _ch.weighted == _w9c and _ch.broken == _b9c
      and _ch.log.startswith("GATE G9 skeleton_chain OK"), vars(_ch))

print("OK %d 项（G1/G2/G2b/G3/G4/G6abs/G9 边界 + 位移读数 + T1 烟测同件指纹 + B1 helper）" % OK)
