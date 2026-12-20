# -*- coding: utf-8 -*-
"""架构治理第 10 批补充：pose_shot/asset_locate 下沉与 core 包引导不遮蔽顶层包回归。"""
import importlib
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class CoreSharedRound10ExtraTest(unittest.TestCase):
    def test_pose_shot_shim_and_caller_wire_to_core(self):
        old = (ROOT / "pose" / "pose_shot.py").read_text(encoding="utf-8")
        core = (ROOT / "core" / "pose_shot.py").read_text(encoding="utf-8")
        audit = (ROOT / "bind" / "bind_audit.py").read_text(encoding="utf-8")
        self.assertIn('import_module("core.pose_shot")', old)
        self.assertIn("from core import pose_util", core)
        self.assertNotIn("import pose_util", core.replace("from core import pose_util", ""))
        self.assertIn("from core import pose_shot", audit)
        self.assertNotIn("from pose import pose_shot", audit)

    def test_shot_base_and_hot_sidecar_wire_to_core(self):
        base = (ROOT / "shot" / "shot_base.py").read_text(encoding="utf-8")
        hot = (ROOT / "shot" / "shot_hot_sidecar_backfill.py").read_text(encoding="utf-8")
        self.assertIn("from core import view_selfcheck as V", base)
        self.assertNotIn("from view import view_selfcheck", base)
        self.assertIn("from core.asset_locate import", hot)
        self.assertNotIn("from tools.viewer import viewer_serve", hot)

    def test_asset_locate_glb_lookup(self):
        from core import asset_locate as al
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            adir = base / "assetA"
            (adir / "_rigcheck" / "dist").mkdir(parents=True)
            (adir / "model.glb").write_bytes(b"glb")
            (adir / "_rigcheck" / "dist" / "foo_rigged.glb").write_bytes(b"glb")
            (adir / "asset.json").write_text(
                '{"files": {"outfits": {"suit": {"glb": "assetA/alt.glb"}}}}',
                encoding="utf-8")
            (adir / "alt.glb").write_bytes(b"glb")
            bases = (str(base),)
            self.assertEqual(al.locate_asset_file("assetA", "model.glb", bases),
                             str(adir / "model.glb"))
            self.assertEqual(al.find_asset_glb("assetA", "alt", bases),
                             str(adir / "alt.glb"))
            fp, how = al.find_asset_glb_norm("assetA", "foo", bases)
            self.assertEqual((Path(fp).name, how), ("foo_rigged.glb", "rigged"))

    def test_core_bootstrap_does_not_shadow_domain_packages(self):
        importlib.import_module("core.bind_contract")
        importlib.import_module("core.limb_geom")
        importlib.import_module("core.rig_families")
        pose = importlib.import_module("pose")
        self.assertEqual(Path(pose.__file__).resolve(), (ROOT / "pose" / "__init__.py").resolve())
        for rel in ("core/limb_geom.py", "core/rig_families.py"):
            src = (ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn("_rc_sys.path.insert(0, _rc_p)", src)
            self.assertNotIn("_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))", src)


if __name__ == "__main__":
    unittest.main()
