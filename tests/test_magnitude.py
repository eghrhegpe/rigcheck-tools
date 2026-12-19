# -*- coding: utf-8 -*-
"""test_magnitude.py — 量级报告项回归（docs/738 方案 B / R39-F2）

钉住四件事：
  ① 超线边归一面数（over_total/千面）算得对，且**面数分母在输出里**；
  ② 「上一版」必须**同骨架**：不同 armature 的读数不进对比（两条流水线各自的数不可比）；
  ③ 「当前值自己那份读数」要排除（自己跟自己比 = 比值恒 1.0，会盖掉真历史读数）；
  ④ 回归判据确实能报出正例（同一资产同骨架，当前版峰值 ≥ 历史最好 ×1.5 → 报退化）。

全程用合成临时树，不依赖真件（真树的读数会被别的会话改动）。
"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from infrastructure.reports.magnitude import collect, REGRESS_RATIO  # noqa: E402

FAILS = []


def check(name, got, want):
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


def check_true(name, cond):
    if not cond:
        FAILS.append(f"{name}: 条件不成立")


def _reading(peak_mm, arm, blend="", gt=100):
    return {"all_poses": [{"max_mm": peak_mm, "gt_edge": gt}],
            "armature": arm, "blend": blend, "generated": "2026-12-01T00:00:00+08:00"}


def _asset_dir(root, name, peak_mm, arm, tri=10000, over=1000):
    d = root / name
    d.mkdir()
    (d / "asset.json").write_text(json.dumps({
        "asset": name, "geometry": {"triangles": tri},
        "checks": {"deform_probe": {"armature": arm, "peak_mm": peak_mm,
                                    "over_total": over, "probe_generated": "2026-12-02T00:00:00+08:00"}},
    }, ensure_ascii=False), encoding="utf-8")
    return d


class _Tree:
    def __init__(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        self.rep = self.root / "_rigcheck" / "reports"
        self.rep.mkdir(parents=True)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self._td.cleanup()
        return False


# ── ① 归一面数 + ② 同骨架过滤 + ③ 排除自身读数 ──
with _Tree() as _t:
    root, rep = _t.root, _t.rep
    # 资产 A：当前峰值 100，同骨架历史读数 40（真历史）、异骨架读数 10（不可比）、
    # 以及一份与当前同骨架同峰值的读数 100（= 当前读数自己）。
    _asset_dir(root, "资产A", 100, "RigA", tri=10000, over=2000)
    (rep / "资产A_hist.json").write_text(json.dumps(
        _reading(40, "RigA", blend="资产A/绑定成品/old.glb"), ensure_ascii=False), encoding="utf-8")
    (rep / "资产A_other_rig.json").write_text(json.dumps(
        _reading(10, "RigB", blend="资产A/绑定成品/other.glb"), ensure_ascii=False), encoding="utf-8")
    (rep / "资产A_self.json").write_text(json.dumps(
        _reading(100, "RigA", blend="资产A/绑定成品/cur.glb"), ensure_ascii=False), encoding="utf-8")

    doc = collect(root)
    a = doc["assets"][0]
    check("over_per_k-归一面数", a["over_per_k"], 200.0)          # 2000 边 / 10 千面
    check("三角面数进记录", a["triangles"], 10000)
    check("历史读数只留同骨架", len(a["prior_readings"]), 1)
    check("历史读数是那一份", a["prior_readings"][0]["rel"].endswith("资产A_hist.json"), True)
    check("best_prior=同骨架历史最好", a["best_prior_peak_mm"], 40)
    check("当前值自己那份已排除", a["ratio_vs_best_prior"], 2.5)   # 100/40
    check_true("比值 ≥1.5 判退化", a["regressed_vs_best_prior"] is True)

# ── ④ 正例：同资产同骨架，当前版明显比历史差 ⇒ 报退化 ──
with _Tree() as _t:
    root, rep = _t.root, _t.rep
    _asset_dir(root, "资产B", 300, "RigB", tri=50000, over=500)
    (rep / "资产B_hist.json").write_text(json.dumps(
        _reading(100, "RigB", blend="资产B/绑定成品/old.glb"), ensure_ascii=False), encoding="utf-8")
    a = collect(root)["assets"][0]
    check_true("正例：退化被报出", a["regressed_vs_best_prior"] is True)
    check("正例比值", a["ratio_vs_best_prior"], 3.0)

# ── 反例：当前版比历史好 ⇒ 不报退化 ──
with _Tree() as _t:
    root, rep = _t.root, _t.rep
    _asset_dir(root, "资产C", 50, "RigC", tri=50000, over=500)
    (rep / "资产C_hist.json").write_text(json.dumps(
        _reading(200, "RigC", blend="资产C/绑定成品/old.glb"), ensure_ascii=False), encoding="utf-8")
    a = collect(root)["assets"][0]
    check_true("反例：不报退化", a["regressed_vs_best_prior"] is False)

# ── 反例：没有同骨架历史 ⇒ 不报（无基线可比） ──
with _Tree() as _t:
    root, rep = _t.root, _t.rep
    _asset_dir(root, "资产D", 50, "RigD", tri=50000, over=500)
    (rep / "资产D_other.json").write_text(json.dumps(
        _reading(5, "RigX", blend="资产D/绑定成品/x.glb"), ensure_ascii=False), encoding="utf-8")
    a = collect(root)["assets"][0]
    check("无同骨架基线⇒无历史", a["best_prior_peak_mm"], None)
    check_true("无基线⇒不报退化", a["regressed_vs_best_prior"] is None)

# ── 回归倍数是常量（不随读数漂） ──
check("REGRESS_RATIO=1.5", REGRESS_RATIO, 1.5)

# ── ⑤ run.py 入口（R40：magnitude 原先只有直跑，命令表里不存在 = 按项目口径等于没入口）──
import subprocess  # noqa: E402

_help = subprocess.run(
    [sys.executable, str(Path(__file__).resolve().parent.parent / "run.py"), "magnitude", "--help"],
    capture_output=True, text=True, encoding="utf-8", errors="replace")
check("run.py magnitude 子命令存在", _help.returncode, 0)
check_true("help 含 --asset", "--asset" in _help.stdout)

if FAILS:
    print("FAIL")
    for f in FAILS:
        print("  -", f)
    sys.exit(1)
print(f"PASS（{12} 项：归一面数 + 同骨架过滤 + 排除自身 + 回归正反例 + run.py 入口）")
