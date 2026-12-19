# -*- coding: utf-8 -*-
"""test_outfit_new.py — 新增服装层脚手架的回归（2026-12-16）。

钉住四件事：
1. 干跑不动盘；
2. --write 建槽位、把混放的立绘迁到新服装层，并经 manifest 同一写入路径登记 refs.outfits；
3. 旧账有 checks.*_note 字符串时先拒绝、不产生半成品，并提示 --repair-notes；
4. 非法服装名 / 已存在服装层 / 目标冲突一律拒绝，不覆盖。

跑法：python test_outfit_new.py
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from tools.asset import outfit_new as on  # noqa: E402
from tools.asset import manifest as M  # noqa: E402


class _Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.td = Path(self._td.name)
        self.root = self.td / "rigcheck-assets"
        self.dist = self.td / "rigcheck-dist"
        self.asset = self.root / "千恋万花-莲"
        self.ref = self.asset / "常服" / "参考图" / "权威源立绘"
        self.ref.mkdir(parents=True)
        (self.ref / "莲-水手服.png").write_bytes(b"main")
        (self.ref / "莲-休闲裙.png").write_bytes(b"dress")
        (self.ref / "莲-休闲裙-A姿正面.png").write_bytes(b"dress-a")
        self.ledger = self.dist / "千恋万花-莲" / "asset.json"
        self.ledger.parent.mkdir(parents=True)
        self.write_ledger({
            "asset": "ch_lian",
            "refs": {
                "character_art": "常服/参考图/权威源立绘/莲-水手服.png",
                "outfits": {
                    "常服": {
                        "character_art": "常服/参考图/权威源立绘/莲-水手服.png",
                        "views": {"front": "常服/参考图/三视图输入源/front.png"},
                    }
                },
            },
        })

    def tearDown(self):
        self._td.cleanup()

    def write_ledger(self, doc):
        self.ledger.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")

    def ledger_doc(self):
        return json.loads(self.ledger.read_text(encoding="utf-8"))

    def run_new(self, write=True, **kw):
        opts = dict(
            asset_dir=self.asset, outfit="休闲裙", ledger=self.ledger,
            art="常服/参考图/权威源立绘/莲-休闲裙.png",
            extras=["常服/参考图/权威源立绘/莲-休闲裙-A姿正面.png"],
            write=write,
        )
        opts.update(kw)
        return on.run(**opts)


class TestDryRun(_Base):
    def test_dry_run_does_not_touch_disk(self):
        self.run_new(write=False)
        self.assertFalse((self.asset / "休闲裙").exists())
        self.assertTrue((self.ref / "莲-休闲裙.png").is_file())
        self.assertNotIn("休闲裙", self.ledger_doc()["refs"]["outfits"])


class TestWrite(_Base):
    def test_scaffold_move_and_register(self):
        self.run_new(write=True)
        out = self.asset / "休闲裙" / "参考图"
        self.assertTrue((out / "权威源立绘" / "莲-休闲裙.png").is_file())
        self.assertFalse((self.ref / "莲-休闲裙.png").exists())
        self.assertTrue((out / "补充参考" / "莲-休闲裙-A姿正面.png").is_file())
        self.assertTrue((out / "三视图输入源" / ".gitkeep").is_file())
        refs = self.ledger_doc()["refs"]
        self.assertEqual(refs["outfits"]["休闲裙"]["character_art"],
                         "休闲裙/参考图/权威源立绘/莲-休闲裙.png")
        self.assertEqual(refs["outfits"]["常服"]["views"]["front"],
                         "常服/参考图/三视图输入源/front.png")
        self.assertEqual(refs["character_art"], "常服/参考图/权威源立绘/莲-水手服.png")
        errs, _ = M.validate_ledger(self.ledger_doc(), str(self.ledger), require_full=False)
        self.assertEqual(errs, [])

    def test_scaffold_without_art_skips_refs(self):
        self.run_new(write=True, art=None, extras=[])
        out = self.asset / "休闲裙" / "参考图"
        self.assertTrue((out / "权威源立绘" / ".gitkeep").is_file())
        self.assertNotIn("休闲裙", self.ledger_doc()["refs"]["outfits"])


class TestRejections(_Base):
    def test_bad_outfit_names(self):
        for bad in ("参考图", "补充参考", "选稿池", "_tmp", ".hidden", "a/b", " x", "", "常服"):
            if bad == "常服":
                continue
            with self.assertRaises(on.OutfitError, msg=bad):
                on.check_outfit_name(bad)

    def test_existing_outfit_dir_is_refused(self):
        (self.asset / "休闲裙").mkdir()
        with self.assertRaises(on.OutfitError):
            self.run_new(write=True)
        self.assertTrue((self.ref / "莲-休闲裙.png").is_file())

    def test_existing_target_file_is_refused(self):
        dst = self.asset / "休闲裙" / "参考图" / "权威源立绘" / "莲-休闲裙.png"
        dst.parent.mkdir(parents=True)
        dst.write_bytes(b"old")
        with self.assertRaises(on.OutfitError):
            self.run_new(write=True)
        self.assertEqual(dst.read_bytes(), b"old")
        self.assertTrue((self.ref / "莲-休闲裙.png").is_file())

    def test_legacy_note_blocks_before_any_move(self):
        doc = self.ledger_doc()
        doc["checks"] = {"clips_v21_note": "七条"}
        self.write_ledger(doc)
        with self.assertRaises(on.OutfitError) as cm:
            self.run_new(write=True)
        self.assertIn("repair-notes", str(cm.exception))
        self.assertFalse((self.asset / "休闲裙").exists())
        self.assertTrue((self.ref / "莲-休闲裙.png").is_file())

    def test_repair_then_outfit_new_succeeds(self):
        doc = self.ledger_doc()
        doc["checks"] = {"clips_v21_note": "七条"}
        self.write_ledger(doc)
        r = subprocess.run(
            [sys.executable, str(HERE / "tools/asset/manifest.py"), "--asset", "ch_lian",
             "--out", str(self.ledger), "--repair-notes"],
            capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.run_new(write=True)
        self.assertIn("休闲裙", self.ledger_doc()["refs"]["outfits"])
        self.assertEqual(self.ledger_doc()["checks"]["clips_v21_note"], {"note": "七条"})


if __name__ == "__main__":
    unittest.main(verbosity=2)