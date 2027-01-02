# -*- coding: utf-8 -*-
"""test_deliver_shots.py — deliver --shots auto 的契约测试（不渲图，纯 python）

覆盖四条不能静默漂的约束：
1. 默认关：`deliver --shots` 缺省是 ""，不传就不该有任何副作用；
2. 不拦交付：渲染失败只返回 ok=False + error，绝不抛异常/改退出码；
3. 不吃生产台账：渲染走临时 `RIGCHECK_SPEC_HITS`，生产台账不涨；
4. 血缘入账：manifest 的 checks.shots 必须带 dir / 双 sha / epoch，缺文件时 ok=False。
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from deliver import deliver_shots as D  # noqa: E402
from tools.asset import manifest as M  # noqa: E402
import run as R  # noqa: E402


class Defaults(unittest.TestCase):
    def test_deliver_parser_defaults_off(self):
        """不 import parser 内部：直接读 CLI help——`{,auto}` 说明默认空（关），
        且三个 flag 都是可选项（没有 required）。"""
        import subprocess
        out = subprocess.run([sys.executable, str(HERE / "run.py"), "deliver", "--help"],
                             capture_output=True, text=True, timeout=60).stdout
        self.assertIn("--shots {,auto}", out)
        self.assertIn("--shots-size", out)
        self.assertIn("--shots-front-axis", out)
        self.assertNotIn("--shots {auto}  ", out)   # 不能变成必填 auto

class NewAssetDefault(unittest.TestCase):
    """留空 `--shots` 时：新件（asset.json 不存在）默认 auto，老件默认关。"""

    def test_resolver(self):
        from types import SimpleNamespace as N
        with tempfile.TemporaryDirectory() as td:
            old = Path(td) / "old.json"
            old.write_text("{}", encoding="utf-8")
            new = Path(td) / "new.json"
            self.assertEqual(R._resolve_shots_mode(N(shots="", out=str(new))), "auto")
            self.assertEqual(R._resolve_shots_mode(N(shots="", out=str(old))), "")
            self.assertEqual(R._resolve_shots_mode(N(shots="auto", out=str(old))), "auto")
            self.assertEqual(R._resolve_shots_mode(N(shots="", out="")), "")

    def test_help_mentions_new_asset(self):
        import subprocess
        out = subprocess.run([sys.executable, str(HERE / "run.py"), "deliver", "--help"],
                             capture_output=True, text=True, timeout=60).stdout
        self.assertIn("新件", out)

class Outdir(unittest.TestCase):
    def test_under_asset_dir(self):
        p = D.outdir_for("/x/千恋万花-鞍马小春/asset.json")
        self.assertEqual(p, Path("/x/千恋万花-鞍马小春/体检图/交付现状"))
        self.assertEqual(D.outdir_for("/x/asset.json", sub="别的").name, "别的")


class FailSoft(unittest.TestCase):
    def test_missing_glb_no_raise(self):
        with tempfile.TemporaryDirectory() as td:
            r = D.render(Path("/nonexistent/x.glb"), Path(td))
            self.assertFalse(r["ok"])
            self.assertIn("找不到", r["error"])
            # 失败也要落 deliver_shots.json，否则 manifest 那边只剩「没传」
            self.assertTrue((Path(td) / "deliver_shots.json").exists())

    def test_failed_render_leaves_no_contact(self):
        with tempfile.TemporaryDirectory() as td:
            r = D.render(Path("/nonexistent/x.glb"), Path(td))
            self.assertFalse((Path(td) / "contact_sheet.png").exists())
            self.assertIsNone(r.get("contact_sha256"))


class LedgerIsolation(unittest.TestCase):
    def test_render_uses_temp_ledger(self):
        """render() 必须给子进程塞 RIGCHECK_SPEC_HITS，并且渲完把临时账本删掉。

        不跑 blender：直接读源码是弱断言，这里用假 blender 路径跑一遍真实的 args 组装，
        断言「临时文件先存在、后消失」。"""
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "fake.glb"
            src.write_bytes(b"glTF")          # 存在即可，不看内容
            seen = {}

            real_capture = D.run_capture

            def fake_capture(argv, **kw):
                seen["argv"] = argv
                seen["env"] = kw.get("env") or {}
                class P: returncode = 1; stdout = ""; stderr = "fake"
                return P()

            D.run_capture = fake_capture
            try:
                D.render(src, Path(td) / "out")
            finally:
                D.run_capture = real_capture
            led = seen["env"].get("RIGCHECK_SPEC_HITS")
            self.assertTrue(led, "必须隔离账本")
            self.assertFalse(os.path.exists(led), "临时账本渲完要删掉")
            self.assertIn("--outdir", seen["argv"])


class ManifestBlock(unittest.TestCase):
    def _row(self, **kw):
        base = {"ok": True, "dir": "/x/体检图/交付现状",
                "contact": "/x/体检图/交付现状/contact_sheet.png",
                "contact_sha256": "a" * 64, "source_sha256": "b" * 64,
                "epoch": "e3", "size": 512, "sidecar": True,
                "views": ["contact_sheet.png", "f.png"], "taken_at": "2026-12-09T18:00:00"}
        base.update(kw)
        return base

    def test_maps_bloodline_fields(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "deliver_shots.json"
            p.write_text(json.dumps(self._row()), encoding="utf-8")
            b = M.shots_block(str(p))
            self.assertTrue(b["ok"])
            self.assertEqual(b["contact"], "contact_sheet.png")
            self.assertEqual(b["contact_sha256"], "a" * 64)
            self.assertEqual(b["source_sha256"], "b" * 64)
            self.assertEqual(b["epoch"], "e3")
            self.assertEqual(b["views"], 2)
            self.assertEqual(b["src_file"], "deliver_shots.json")

    def test_missing_file_is_not_ok(self):
        b = M.shots_block("/nonexistent/deliver_shots.json")
        self.assertFalse(b["ok"])
        self.assertIn("error", b)

    def test_failed_render_stays_failed(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "deliver_shots.json"
            p.write_text(json.dumps(self._row(ok=False, error="rc=1")), encoding="utf-8")
            b = M.shots_block(str(p))
            self.assertFalse(b["ok"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
