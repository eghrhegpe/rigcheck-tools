"""Exercise the live tool registry and the two distinct CLI conventions."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import rigcheck_tools
from core import cli


class CommandContracts(unittest.TestCase):
    def test_every_runner_resolves(self):
        for name, entry in rigcheck_tools.TOOLS.items():
            with self.subTest(tool=name):
                self.assertIn(rigcheck_tools.runner_kind(entry), rigcheck_tools.KINDS)

    def test_unknown_runner_is_not_python(self):
        with self.assertRaises(ValueError):
            rigcheck_tools.runner_kind({"runner": "cli"})

    def test_probe_args(self):
        args = ["a.obj", "--dry-run", "--n", "-2", "--key=a=b", "b.obj", "--on"]
        self.assertEqual(cli.parse_probe_args(iter(args)), (
            ["a.obj", "b.obj"], {"dry_run": "1", "n": "-2", "key": "a=b", "on": "1"}))
        self.assertEqual(cli.parse_probe_args(["--x=1", "--x", "2"]), ([], {"x": "2"}))
        self.assertEqual(cli.parse_probe_args([]), ([], {}))
