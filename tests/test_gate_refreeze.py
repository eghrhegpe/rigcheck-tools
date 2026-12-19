# -*- coding: utf-8 -*-
"""test_gate_refreeze.py — 只补一格读数不许改交付状态（R41 / docs/738 方案 A 补丁）

**它钉什么**：
  ① 单传 `--gate` 刷新 glb_gate（不重跑 probe/anim）时，status 必须从**保留的
     checks** 推导：旧 PASS_WITH_LIMITS 不许降成 PASS；
  ② 新 gate FAIL 必须升成 BLOCKED（worst wins）；
  ③ 旧 anim_probe 超线、旧 bind 不是 ok 时同样不许把状态洗白；
  ④ 旧 reasons（deform/anim 维度判词）保留，已不成立的 gate 判词剔掉；
  ⑤ 旧 bind / known_limits / deform_probe 块原样保留，glb_gate 换新读数且带 tool_rev；
  ⑥ `--outfit` 子块走同一套 reasons 合并（旧 FAIL 判词不许残留）；
  ⑦ 旧 gate FAIL → 本次 PASS 时剔除失效的「GLB 结构性错误」；
  ⑧ 重跑 probe 且超线时 reasons 必须写明形变理由（status 与判词对齐）。

背景（2026-12-03 实测）：`tools/asset/manifest.py` 的 status 只按本次传入的 `--gate/--probe/--anim`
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

HERE = Path(__file__).resolve().parent.parent
PY = sys.executable
sys.path.insert(0, str(HERE))
from rigcheck_util import ensure_utf8_stdio   # noqa: E402
ensure_utf8_stdio()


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


def _run(root: Path, aj: Path, glb: Path, blend: Path, gate_doc: dict, extra=()):
    gp = root / "gate.json"
    gp.write_text(json.dumps(gate_doc, ensure_ascii=False), encoding="utf-8")
    return subprocess.run(
        [PY, str(HERE / "tools/asset/manifest.py"), "--asset", "作品-角色",
         "--blend", str(blend), "--glb", str(glb), "--gate", str(gp),
         *extra, "--out", str(aj)],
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

    def test_outfit_gate_only_drops_stale_glb_reason(self):
        """⑥ 服装子块 gate-only 刷新：旧 FAIL 的「GLB 结构性错误」须剔除，旧形变判词保留。"""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            d, glb, blend, aj = _mk(root, status="PASS_WITH_LIMITS", checks={
                "glb_gate": {"verdict": "PASS", "findings": []},
            })
            outfit = "幸福乐章"
            ob = d / "绑定成品" / f"o_{outfit}.glb"
            ob.write_bytes(b"glTF")
            doc = self._load(aj)
            doc["files"]["outfits"] = {outfit: {
                "blend": str(blend), "glb": str(ob), "bind": "ok",
                "status": "PASS_WITH_LIMITS",
                "checks": {
                    "glb_gate": {"verdict": "FAIL", "findings": []},
                    "deform_probe": {"failed_poses": 2, "over_total": 50},
                },
                "reasons": ["GLB 结构性错误，见 checks.glb_gate.findings",
                            "形变超线：旧读数"],
            }}
            aj.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
            r = _run(root, aj, glb, blend, _gate(ob), extra=[
                "--outfit", outfit, "--glb", str(ob)])
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            after = self._load(aj)["files"]["outfits"][outfit]
            self.assertEqual(after["status"], "PASS_WITH_LIMITS")
            self.assertEqual(after["checks"]["glb_gate"]["verdict"], "PASS")
            self.assertNotIn("GLB 结构性错误，见 checks.glb_gate.findings",
                             after["reasons"])
            self.assertIn("形变超线：旧读数", after["reasons"])

    def test_gate_fail_to_pass_drops_stale_glb_reason(self):
        """⑦ 旧 gate FAIL → 本次 PASS：失效的 GLB 判词剔除，形变判词仍在。"""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _, glb, blend, aj = _mk(root, status="PASS_WITH_LIMITS", checks={
                "glb_gate": {"verdict": "FAIL", "findings": []},
                "deform_probe": {"failed_poses": 2},
            }, reasons=["GLB 结构性错误，见 checks.glb_gate.findings",
                        "形变超线：旧读数"])
            r = _run(root, aj, glb, blend, _gate(glb))
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            after = self._load(aj)
            self.assertEqual(after["status"], "PASS_WITH_LIMITS")
            self.assertNotIn("GLB 结构性错误，见 checks.glb_gate.findings",
                             after["reasons"])
            self.assertIn("形变超线：旧读数", after["reasons"])

    def test_probe_over_line_writes_reason(self):
        """⑧ 重跑 probe 且超线 ⇒ reasons 必须写明形变维度的理由（status 与判词对齐）。"""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _, glb, blend, aj = _mk(root, status="PASS", checks={
                "glb_gate": {"verdict": "PASS", "findings": []},
            }, reasons=[])
            probe = {
                "armature": "rig", "tool_rev": "2026-12-03", "generated": "2026-12-03T00:00:00",
                "failed_poses": 2, "poses_run": 48, "gate_mm": 10.0, "height_m": 1.6,
                "all_poses": [
                    {"bone": "DEF-spine", "axis": "X", "deg": 45, "max_mm": 88.0, "gt_edge": 120},
                    {"bone": "DEF-thigh.L", "axis": "Z", "deg": -45, "max_mm": 40.0, "gt_edge": 30},
                ],
                "worst": [], "bone_axis": [], "roll_flags": [],
                "poses_blocked": 0, "blocked_bones": [], "named_poses": [],
            }
            pp = root / "probe.json"
            pp.write_text(json.dumps(probe), encoding="utf-8")
            r = _run(root, aj, glb, blend, _gate(glb), extra=["--probe", str(pp)])
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            after = self._load(aj)
            self.assertEqual(after["status"], "PASS_WITH_LIMITS")
            self.assertTrue(any("形变超线" in x for x in after["reasons"]))


    def test_deform_provenance_frozen_into_asset_json(self):
        """⑨ R38-F6：读数出处与非导出修改器必须随数固化。

        旧版 manifest 只抄 verdict/findings 之外的统计值，把探针采集的 non_exported_modifiers
        整段丢弃 → asset.json 看不出 over_total/peak_mm 量的是工程还是交付 GLB。
        """
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _, glb, blend, aj = _mk(root, status="PASS", checks={}, reasons=[])
            base = {"armature": "rig", "tool_rev": "2026-12-03", "poses_run": 48,
                    "failed_poses": 2, "gate_mm": 10.0, "height_m": 1.6, "worst": [],
                    "bone_axis": [], "roll_flags": [], "poses_blocked": 0, "blocked_bones": [],
                    "named_poses": [], "all_poses": [{"bone": "DEF-spine", "axis": "X", "deg": 45,
                                                      "max_mm": 88.0, "gt_edge": 120}]}
            pp = root / "probe.json"
            pd = dict(base, measured_from="blend", non_exported_modifiers=[
                {"mesh": "Body", "type": "CORRECTIVE_SMOOTH", "name": "CS"}])
            pp.write_text(json.dumps(pd), encoding="utf-8")
            r = _run(root, aj, glb, blend, _gate(glb), extra=["--probe", str(pp)])
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            dp = self._load(aj)["checks"]["deform_probe"]
            self.assertEqual(dp["measured_from"], "blend")
            self.assertEqual(dp["readout_caveat"], "blend_side_optimistic")
            self.assertEqual(dp["non_exported_modifiers"],
                             [{"mesh": "Body", "type": "CORRECTIVE_SMOOTH"}])
            # GLB 侧报告：出处 glb + 无修改器 ⇒ 不带偏乐观标记（别把合格件也标黑）
            pp.write_text(json.dumps(dict(base, measured_from="glb",
                                          non_exported_modifiers=[])), encoding="utf-8")
            r = _run(root, aj, glb, blend, _gate(glb), extra=["--probe", str(pp)])
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            dp = self._load(aj)["checks"]["deform_probe"]
            self.assertEqual(dp["measured_from"], "glb")
            self.assertNotIn("readout_caveat", dp)


if __name__ == "__main__":
    unittest.main(verbosity=2)
