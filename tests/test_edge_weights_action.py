"""真实 Blender 入口：拉伸探针不得把未播放的动作报告成零拉伸。"""
from __future__ import annotations

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from infrastructure.registry import blender_path
from proc_io import run_capture

FIXTURE = """
import bpy, sys
from pathlib import Path
bpy.ops.wm.read_factory_settings(use_empty=True)
data = bpy.data.armatures.new("Rig")
arm = bpy.data.objects.new("Rig", data)
bpy.context.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode="EDIT")
for name, x in (("DEF-A", 0), ("DEF-B", 0.1)):
    bone = data.edit_bones.new(name)
    bone.head = (x, 0, 0)
    bone.tail = (x, 0, 1)
bpy.ops.object.mode_set(mode="OBJECT")
mesh = bpy.data.meshes.new("Patch")
mesh.from_pydata([(0,0,0), (0.1,0,0), (0,0,0.1),
                 (0.2,0,0), (0.2005,0,0), (0.2,0,0.0005)],
                [], [(0,1,2), (3,4,5)])
obj = bpy.data.objects.new("Patch", mesh)
bpy.context.collection.objects.link(obj)
mod = obj.modifiers.new("Armature", "ARMATURE")
mod.object = arm
obj.vertex_groups.new(name="DEF-A").add([0,2,3,4,5], 1, "REPLACE")
obj.vertex_groups.new(name="DEF-B").add([1], 1, "REPLACE")
bone = arm.pose.bones["DEF-B"]
def make_action(name, dx):
    arm.animation_data_create().action = None
    for frame, value in ((1, 0), (12, dx)):
        bone.location.x = value
        bone.keyframe_insert(data_path="location", index=0, frame=frame)
    action = arm.animation_data.action
    action.name = name
    action.use_fake_user = True
    return action
action = make_action("InNla", 0.1)
track = arm.animation_data.nla_tracks.new()
track.strips.new("InNla", 1, action)
track.mute = True
make_action("Direct", 0.2)
asset = Path(sys.argv[-1])
texture = asset.parent / "textures" / "albedo.png"
texture.parent.mkdir(exist_ok=True)
generated = bpy.data.images.new("Generated", width=1, height=1)
generated.filepath_raw = str(texture)
generated.file_format = "PNG"
generated.save()
bpy.data.images.remove(generated)
image = bpy.data.images.load(str(texture))
image.filepath = "//textures/albedo.png"
image.use_fake_user = True
bpy.ops.wm.save_as_mainfile(filepath=str(asset), relative_remap=False)
"""


class EdgeWeights(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.blender = blender_path.try_find()
        if not cls.blender:
            raise unittest.SkipTest("需要真实 Blender")
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name)
        cls.fixture = root / "fixture.blend"
        create = root / "make_fixture.py"
        create.write_text(FIXTURE, encoding="utf-8")
        p = cls.launch(create, cls.fixture)
        if p.returncode or not cls.fixture.is_file():
            raise RuntimeError(p.stdout + p.stderr)

    @classmethod
    def launch(cls, tool, *args):
        return run_capture([cls.blender, "-b", "-t", "2", "--factory-startup",
                            "--python-exit-code", "2", "-P", str(tool), "--",
                            *map(str, args)], cwd=HERE, timeout=30)

    def test_direct_action_and_nla_both_move_the_mesh(self):
        for action, expected in (("Direct", 200.0), ("InNla", 100.0)):
            with self.subTest(action=action):
                p = self.launch(HERE / "tools/weight/weight_edge_weights.py",
                                self.fixture, action, "12")
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                match = re.search(r"^\s+([\d.]+)mm\s+pos=", p.stdout, re.M)
                self.assertIsNotNone(match, p.stdout)
                self.assertAlmostEqual(float(match[1]), expected, places=1)

    def test_missing_action_or_frame_reports_the_required_arguments(self):
        p = self.launch(HERE / "tools/weight/weight_edge_weights.py", self.fixture)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("<blend> <action> <frame>", p.stdout + p.stderr)
        self.assertNotIn("IndexError", p.stdout + p.stderr)

    def test_island_route_writes_separate_candidate_only_when_changed(self):
        cli = HERE / "tools/gate/repair_run.py"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            dst = root / "candidate"
            def run(src, out, sig="skirt.tear"):
                return run_capture([sys.executable, str(cli), sig, "--blend", str(src),
                                    "--candidate-dir", str(out)], cwd=HERE, timeout=45)

            before = self.fixture.read_bytes()
            p = run(self.fixture, dst)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertEqual(json.loads(p.stdout)["status"], "candidate")
            self.assertEqual(self.fixture.read_bytes(), before)
            artifact = dst / "candidate.blend"
            self.assertTrue(artifact.is_file())
            self.assertEqual(json.loads((dst / "report.json").read_text())["tiny_faces_deleted"], 1)

            expr = "import bpy; print('CANDIDATE_FACES', len(bpy.data.objects['Patch'].data.polygons))"
            opened = run_capture([self.blender, "-b", "-t", "2", str(artifact),
                                  "--python-exit-code", "2", "--python-expr", expr],
                                 cwd=HERE, timeout=30)
            self.assertEqual(opened.returncode, 0, opened.stdout + opened.stderr)
            self.assertIn("CANDIDATE_FACES 1", opened.stdout)
            saved = artifact.read_bytes()
            self.assertNotEqual(run(self.fixture, dst).returncode, 0)
            self.assertEqual(artifact.read_bytes(), saved)

            noop = root / "no change"
            p = run(artifact, noop)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertEqual(json.loads(p.stdout)["status"], "no_change")
            self.assertFalse(noop.exists())

            unsupported = root / "unsupported"
            self.assertNotEqual(run(self.fixture, unsupported, "foot.cross").returncode, 0)
            self.assertFalse(unsupported.exists())

    def test_island_candidate_reports_unique_actual_faces_and_keeps_relative_texture(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "fixture.blend"
            create = root / "make.py"
            # 第二张面同时是微小单面岛和零面积面，实际只删一次。
            fixture = FIXTURE.replace("(0.2,0,0.0005)", "(0.201,0,0)")
            create.write_text(fixture, encoding="utf-8")
            p = self.launch(create, src)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            output_parent = root / "nested review"
            output_parent.mkdir()
            dst = output_parent / "candidate"
            cli = HERE / "tools/gate/repair_run.py"
            p = run_capture([sys.executable, str(cli), "skirt.tear", "--blend", str(src),
                             "--candidate-dir", str(dst)], cwd=HERE, timeout=45)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            report = json.loads((dst / "report.json").read_text())
            self.assertEqual((report["tiny_faces_deleted"], report["zero_faces_deleted"]), (1, 1))
            self.assertEqual(report["faces_removed"], 1)
            self.assertEqual(report["details"][0]["faces_removed"], 1)
            expr = ("import bpy; from pathlib import Path; i = bpy.data.images['albedo.png']; "
                    "assert i.filepath.startswith('//'); "
                    f"assert Path(bpy.path.abspath(i.filepath)).resolve() == Path({str(root / 'textures' / 'albedo.png')!r}).resolve(); "
                    "i.reload(); assert tuple(i.size) == (1, 1); "
                    "assert len(bpy.data.objects['Patch'].data.polygons) == 1")
            opened = run_capture([self.blender, "-b", "-t", "2", str(dst / "candidate.blend"),
                                  "--python-exit-code", "2", "--python-expr", expr],
                                 cwd=HERE, timeout=30)
            self.assertEqual(opened.returncode, 0, opened.stdout + opened.stderr)

    def test_unknown_action_fails_instead_of_printing_measurements(self):
        p = self.launch(HERE / "tools/weight/weight_edge_weights.py",
                        self.fixture, "DoesNotExist", "12")
        self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("DoesNotExist", p.stdout + p.stderr)
        self.assertNotIn("gate-ish", p.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
