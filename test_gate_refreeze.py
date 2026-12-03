# -*- coding: utf-8 -*-
"""test_gate_refreeze.py — 只补一格读数不许改交付状态（R41 / docs/738 方案 A 补丁）

**它钉什么**：
  ① 单传 `--gate` 刷新 glb_gate（不重跑 probe/anim）时，status 必须从**保留的
     checks** 推导：旧 PASS_WITH_LIMITS 不许降成 PASS；
  ② 新 gate FAIL 必须升成 BLOCKED（worst wins）；
  ③ 旧 anim_probe 超线、旧 bind 不是 ok 时同样不许把状态洗白；
  ④ 旧 reasons（deform/anim 维度判词）保留，已不成立的 gate 判词剔掉；
  ⑤ 旧 bind / known_limits / deform_probe 块原样保留，glb_gate 换新读数且带 tool_rev。

背景（2026-12-03 实测）：`manifest.py` 的 status 只按本次传入的 `--gate/--probe/--anim`
重算；单传 `--gate` 会把 PASS_WITH_LIMITS 洗成 PASS（deform/anim 段还在，判词却丢了）。
重冻结 8 件指针 GLB 若走这个入口，7 件资产的交付台账会当场降级且没有任何报错。

跑法：`python _rigcheck\\test_gate_refreeze.py`（或 `run.py selftest --only gate_refreeze`）
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
PY = sys.executable


def _mk(root: Path, *, status, bind="ok", checks, reasons=None, limits=None):
    d = root / "作品-角色"
    (d / "绑定成品").mkdir(parents=True)
    glb = d / "绑定成品" / "x.glb"
    glb.write_bytes(b"glTF")
    blend = d / "绑定成品" / "x.blend"
    blend.write_bytes(b"BLEND")
    doc = {
        "asset": "作品-角色", "kind": "character", "generated": "2026-12-02T00:00:00+08:00",
        "files": {"blend": str(blend), "glb": str(glb)},
        "bind": bind,
        "known_limits": ["旧限制"] if limits is None else limits,
        "geometry": {"triangles": 1000}, "rig": {"joints": 30},
        "checks": checks, "status": status,
        "reasons": ["形变超线：旧读数"] if reasons is None else reasons,
    }
    aj = d / "asset.json"
    aj.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    return d, glb, blend, aj


def _gate(glb: Path, verdict="PASS", findings=None) -> dict:
    return {
        "generated": "2026-12-03T00:00:00+00:00",
        "tool_rev": 1, "rule_deps": {"rig_families": "2026-12-03b"},
        # 记录级**不放** tool_rev/rule_deps：真 glb_gate 只把它们放在报告顶层。
        # 这里照实模拟，才能钉住 manifest 的顶层兜底（只认 rec 会恒写 null）。
        "records": [{
            "file": str(glb), "verdict": verdict, "findings": findings or [],
            "vertices": 100, "triangles": 200, "materials": 1, "images": 0,
            "height": 1.6, "up_extent": [1, 2, 3], "skins": 1, "joints": 30,
            "max_influences": 4, "weight_sum_range": [1.0, 1.0],
            "unweighted_vertices": 0, "animations": [], "morph_targets": 0,
            "src_sha256": "0" * 16,
        }],
    }


def _run(root: Path, aj: Path, glb: Path, blend: Path, gate_doc: dict):
    gp = root / "gate.json"
    gp.write_text(json.dumps(gate_doc, ensure_ascii=False), encoding="utf-8")
    return subprocess.run(
        [PY, str(HERE / "manifest.py"), "--asset", "作品-角色",
         "--blend", str(blend), "--glb", str(glb), "--gate", str(gp),
         "--out", str(aj)],
        cwd=str(root), capture_output=True, text=True,
        encoding="utf-8", errors="replace")


class GateOnlyStatus(unittest.TestCase):
    def _load(self, aj: Path) -> dict:
        return json.loads(aj.read_text(encoding="utf-8"))

    def test_keeps_pass_with_limits(self):
        """① 旧 deform 有超线 ⇒ 刷新 gate 后仍 PASS_WITH_LIMITS，且旧块原样保留。"""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _, glb, blend, aj = _mk(root, status="PASS_WITH_LIMITS", checks={
                "glb_gate": {"verdict": "PASS", "findings": []},
                "deform_probe": {"failed_poses": 3, "over_total": 120, "peak_mm": 88.0},
            })
            r = _run(root, aj, glb, blend, _gate(glb))
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            after = self._load(aj)
            self.assertEqual(after["status"], "PASS_WITH_LIMITS")
            # 保留的旧读数没被洗、新 gate 读数带版本号
            self.assertEqual(after["checks"]["deform_probe"]["failed_poses"], 3)
            self.assertEqual(after["checks"]["glb_gate"]["tool_rev"], 1)
            self.assertEqual(after["checks"]["glb_gate"]["rule_deps"],
                             {"rig_families": "2026-12-03b"})
            self.assertEqual(after["bind"], "ok")
            self.assertEqual(after["known_limits"], ["旧限制"])
            self.assertIn("形变超线：旧读数", after["reasons"])

    def test_new_gate_fail_blocks(self):
        """② 新 gate FAIL ⇒ BLOCKED（旧 PASS_WITH_LIMITS 不能被当成更坏之外的挡箭牌）。"""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _, glb, blend, aj = _mk(root, status="PASS_WITH_LIMITS", checks={
                "glb_gate": {"verdict": "PASS", "findings": []},
                "deform_probe": {"failed_poses": 3, "over_total": 120},
            })
            r = _run(root, aj, glb, blend, _gate(
                glb, verdict="FAIL",
                findings=[{"level": "FAIL", "code": "EMPTY_CHAIN",
                           "msg": "forearm 整族 0 权重"}]))
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            after = self._load(aj)
            self.assertEqual(after["status"], "BLOCKED")
            self.assertEqual(after["checks"]["glb_gate"]["verdict"], "FAIL")
            self.assertTrue(any("GLB 结构性错误" in x for x in after["reasons"]))
            self.assertIn("形变超线：旧读数", after["reasons"])   # 未重跑维度的判词也在

    def test_keeps_status_from_old_anim(self):
        """③ 旧 anim_probe 超线 ⇒ 刷新 gate 后仍 PASS_WITH_LIMITS（不许洗白）。"""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _, glb, blend, aj = _mk(root, status="PASS_WITH_LIMITS", checks={
                "glb_gate": {"verdict": "PASS", "findings": []},
                "anim_probe": {"gate_mm": 10.0,
                               "by_action": {"idle": {"max_mm": 25.0, "frames": 4}}},
            })
            r = _run(root, aj, glb, blend, _gate(glb))
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            after = self._load(aj)
            self.assertEqual(after["status"], "PASS_WITH_LIMITS")
            self.assertTrue(any("沿用上次 anim_probe" in x for x in after["reasons"]))

    def test_keeps_bind_bad(self):
        """④ 旧 bind=no-weights 且本次没传 --bind ⇒ 不许洗成 ok / 状态洗成 PASS。"""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _, glb, blend, aj = _mk(root, status="BLOCKED", bind="no-weights", checks={
                "glb_gate": {"verdict": "PASS", "findings": []},
            })
            r = _run(root, aj, glb, blend, _gate(glb))
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            after = self._load(aj)
            self.assertEqual(after["bind"], "no-weights")
            self.assertEqual(after["status"], "BLOCKED")

    def test_clean_asset_stays_pass(self):
        """⑤ 旧件本来就 PASS ⇒ 刷新 gate 不能被误升也不能被误降。"""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _, glb, blend, aj = _mk(root, status="PASS", checks={
                "glb_gate": {"verdict": "PASS", "findings": []},
            }, reasons=[])
            r = _run(root, aj, glb, blend, _gate(glb))
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            after = self._load(aj)
            self.assertEqual(after["status"], "PASS")
            self.assertNotIn("reasons", after)


if __name__ == "__main__":
    unittest.main(verbosity=2)
