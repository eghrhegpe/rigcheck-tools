"""Fresh bind inputs must not produce an empty success or drop a gate option."""
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run  # noqa: E402
from weight import weight_rebind  # noqa: E402


class TestBindchainContract(unittest.TestCase):
    def test_bindgate_receives_requested_section_matrix_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            blend = Path(tmp) / "candidate.blend"
            blend.touch()
            a = run.build_parser().parse_args([
                "bindgate", "--blend", str(blend), "--section-matrix", "0",
            ])
            with patch.object(run, "in_blender", return_value=SimpleNamespace(returncode=1)) as start:
                self.assertEqual(run.cmd_bindgate(a), 1)
            argv = start.call_args.args[2]
            self.assertEqual(argv[argv.index("--section-matrix") + 1], "0")

    def test_bindchain_keeps_gate_evidence_when_section_matrix_is_disabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "in.blend"
            dst = Path(tmp) / "out.blend"
            src.touch()
            a = run.build_parser().parse_args([
                "bindchain", str(src), "--out", str(dst), "--keep-weights", "off",
                "--section-matrix", "0",
            ])

            def fake_run(argv, **kwargs):
                if "bindgate" not in argv:
                    Path(argv[argv.index("--out") + 1]).touch()
                return SimpleNamespace(returncode=1 if "bindgate" in argv else 0, stdout="", stderr="")

            with patch("blender_path.try_find", return_value="blender"), \
                 patch("subprocess.run", side_effect=fake_run) as spawn:
                self.assertEqual(run.cmd_bindchain(a), 1)
            gate = spawn.call_args.args[0]
            self.assertEqual(gate[gate.index("--section-matrix") + 1], "0")
            self.assertEqual(gate[gate.index("--json") + 1], str(Path(tmp) / "out.gate.json"))

    def test_rebuild_refuses_armature_with_no_associated_mesh(self):
        with patch.object(weight_rebind, "_pick_arm", return_value=object()), \
             patch.object(weight_rebind, "_meshes", return_value=[]), \
             patch.object(weight_rebind, "report"), \
             patch.object(weight_rebind, "rebuild") as rebuild:
            rc = weight_rebind.main(["--", "--rebuild", "--out", "unused.blend"])
            self.assertEqual(rc, 2)
            rebuild.assert_not_called()


if __name__ == "__main__":
    unittest.main()
