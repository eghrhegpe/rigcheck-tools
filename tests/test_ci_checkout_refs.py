"""Git snapshot replay and attestation, including negative controls."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".github" / "scripts"))
import checkout_refs as ci


class CheckoutRefs(unittest.TestCase):
    def test_floating_inputs_resolve_once_and_manual_refs_do_not_resolve(self):
        manual = dict(zip(ci.EXTERNAL, (x * 40 for x in "abcd")))
        with patch.object(ci, "remote_head", side_effect=lambda role: manual[role]) as lookup:
            self.assertEqual(ci.plan({}, "e" * 40), {**manual, "tools": "e" * 40})
            self.assertEqual(lookup.call_count, 4)
        with patch.object(ci, "remote_head", side_effect=AssertionError) as lookup:
            self.assertEqual(ci.plan(manual, "e" * 40), {**manual, "tools": "e" * 40})
            lookup.assert_not_called()
            with self.assertRaisesRegex(ValueError, "all four"):
                ci.plan({"docs": "a" * 40}, "e" * 40)
            smaller = {**manual, "assets": "refs/heads/master"}
            with self.assertRaisesRegex(ValueError, "assets"):
                ci.plan(smaller, "e" * 40)

    def test_record_rejects_wrong_sha_and_missing_nested_repo(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        with tempfile.TemporaryDirectory() as t, patch.dict(os.environ, env, clear=True):
            root = Path(t)
            docs = root / "main"
            docs.mkdir()
            subprocess.run(["git", "init", "-q", str(docs)], check=True)
            git = ["git", "-C", str(docs)]
            subprocess.run([*git, "-c", "user.name=T", "-c", "user.email=t@example.invalid",
                            "commit", "--allow-empty", "-qm", "fixture"], check=True)
            head = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
            self.assertEqual(ci.attest(root, {"docs": head})["repositories"]["docs"]["sha"], head)
            with self.assertRaisesRegex(ValueError, "mismatch"):
                ci.attest(root, {"docs": "b" * 40})
            (docs / "_rigcheck").mkdir()
            with self.assertRaisesRegex(ValueError, "wrong Git repository"):
                ci.attest(root, {"tools": head})


if __name__ == "__main__":
    unittest.main()
