# -*- coding: utf-8 -*-
"""test_shot_contract.py — 截图栈三条契约的负向测试（不渲图，纯 python）

覆盖：入口税（spec 非必填）、朝向必登记、朝向不二写、CAS 三元组不撞。
"""
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import shot as S  # noqa: E402


class EntryTax(unittest.TestCase):
    def test_spec_not_required(self):
        ap = S.build_parser()
        acts = [x for p in ap._subparsers._group_actions[0].choices.values() for x in p._actions]
        required = [x.dest for x in acts if x.required]
        self.assertEqual(required, ["asset"])


class FrontAxis(unittest.TestCase):
    def test_registered(self):
        self.assertEqual(S.resolve_front_axis({"asset": "千恋万花-丛雨"}), "+Y")

    def test_unregistered_raises(self):
        with self.assertRaises(SystemExit):
            S.resolve_front_axis({"asset": "不存在-资产"})

    def test_conflict_raises(self):
        with self.assertRaises(SystemExit):
            S.resolve_front_axis({"asset": "千恋万花-丛雨", "front_axis": "-Y"})

    def test_every_spec_resolves(self):
        for s in S.specs():
            S.resolve_front_axis(s)


class EngineVer(unittest.TestCase):
    def test_triple_has_code_sha(self):
        sha = S.engine_sha()
        self.assertNotEqual(sha, "")
        self.assertLessEqual(len(sha), 20)


class SingleCamera(unittest.TestCase):
    """自建相机只允许出现在定义处（render_common / shotlib），调用方一律调 create_ortho_cam。

    为什么（T2b，2026-12-08）：全仓 21 处 `bpy.data.cameras.new` 各自 3–4 行，
    谁抄漏 `type="ORTHO"` / 忘记 link / 忘记 scene.camera 都出不了图。
    """

    ALLOW = {"render_common.py", "shotlib.py", "test_shotlib.py", "test_shot_contract.py"}

    def test_no_selfbuilt_camera_in_cluster(self):
        import json
        from pathlib import Path
        files = json.loads(Path("configs/shot_cluster.json").read_text(encoding="utf-8"))
        files = files["files"] if isinstance(files, dict) else files
        if isinstance(files, dict):
            files = list(files)
        bad = []
        for n in files:
            p = Path(n)
            if p.name in self.ALLOW or not p.exists():
                continue   # 已退役文件留在冻结清单里记账，契约只约束仍在盘上的
            if "bpy.data.cameras.new" in p.read_text(encoding="utf-8", errors="ignore"):
                bad.append(n)
        self.assertEqual(bad, [], "这些文件自建相机，应改调 render_common.create_ortho_cam：%s" % bad)


class SpecCoverage(unittest.TestCase):
    """spec 集合必须覆盖正交四向：否则「旧四视图链退役」时会出现无人接管的视角。"""

    def test_ortho_four_covered(self):
        views = set()
        for sp in S.specs():
            views |= set(sp.get("views") or [])
        missing = sorted({"front", "left", "right", "back"} - views)
        self.assertEqual(missing, [], "spec 里缺这些视角，退役旧链会断：%s" % missing)

    def test_spec_budget_and_size(self):
        for sp in S.specs():
            self.assertIn(sp.get("shading", "gray"), ("gray", "material"), sp.get("name"))
            self.assertLessEqual(int(sp.get("size") or 512), 1024, sp.get("name"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
