"""Fresh bind inputs must not produce an empty success or drop a gate option."""
import json
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run  # noqa: E402
from tools.weight import weight_rebind  # noqa: E402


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

            with patch("infrastructure.registry.blender_path.try_find", return_value="blender"), \
                 patch("subprocess.run", side_effect=fake_run) as spawn:
                self.assertEqual(run.cmd_bindchain(a), 1)
            gate = spawn.call_args.args[0]
            self.assertEqual(gate[gate.index("--section-matrix") + 1], "0")
            self.assertEqual(gate[gate.index("--json") + 1], str(Path(tmp) / "out.gate.json"))

    def test_semantic_trial_attaches_contract_without_removing_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = Path(tmp) / "in.blend", Path(tmp) / "out.blend"
            src.touch()
            a = run.build_parser().parse_args([
                "bindchain", str(src), "--out", str(dst), "--keep-weights", "off", "--semantic-rig",
            ])

            def fake_run(argv, **kwargs):
                if "--audit-contract" in argv:
                    Path(argv[argv.index("--audit-contract") + 1]).write_text(
                        json.dumps({"parts": {"mesh": {"vertices": 10, "zero": 0, "over_limit": 0,
                                                      "off_sum": 0, "illegal": {}, "invalid_values": 0}}}))
                elif "--out" in argv:
                    Path(argv[argv.index("--out") + 1]).touch()
                return SimpleNamespace(returncode=int("bindgate" in argv), stdout="", stderr="")

            with patch("infrastructure.registry.blender_path.try_find", return_value="blender"), \
                 patch("subprocess.run", side_effect=fake_run) as spawn:
                self.assertEqual(run.cmd_bindchain(a), 1)
            invoked = [c.args[0] for c in spawn.call_args_list]
            self.assertIn("--semantic-rig", invoked[0])
            self.assertIn("--trace", invoked[0])
            self.assertIn("--strict-weight-budget", invoked[1])
            self.assertEqual(sum("--audit-contract" in argv for argv in invoked), 3)
            self.assertIn("bindgate", invoked[-1])

    def test_semantic_static_contract_cannot_pass_when_dynamic_gate_is_disabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = Path(tmp) / "in.blend", Path(tmp) / "out.blend"
            src.touch()
            a = run.build_parser().parse_args([
                "bindchain", str(src), "--out", str(dst), "--keep-weights", "off",
                "--semantic-rig", "--gate", "0",
            ])

            def fake_run(argv, **kwargs):
                if "--audit-contract" in argv:
                    out = Path(argv[argv.index("--audit-contract") + 1])
                    case = {"parts": {"mesh": {"vertices": 10, "zero": 2, "over_limit": 0,
                                              "off_sum": 0, "illegal": {}, "invalid_values": 0}}}
                    out.write_text(json.dumps(case))
                elif "--out" in argv:
                    Path(argv[argv.index("--out") + 1]).touch()
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            with patch("infrastructure.registry.blender_path.try_find", return_value="blender"), \
                 patch("subprocess.run", side_effect=fake_run):
                self.assertEqual(run.cmd_bindchain(a), 1)

    def test_semantic_rebuild_refuses_a_different_rig_on_a_mesh(self):
        arm = object()
        mods = [SimpleNamespace(type="ARMATURE", object=object())]
        mesh = SimpleNamespace(name="other-rig-mesh", modifiers=mods)
        with patch.object(weight_rebind, "_pick_arm", return_value=arm), \
             patch.object(weight_rebind, "_meshes", return_value=[mesh]), \
             patch.object(weight_rebind, "rebuild") as rebuild:
            self.assertEqual(weight_rebind.main(["--", "--semantic-rig", "--rebuild"]), 2)
            rebuild.assert_not_called()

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
