# -*- coding: utf-8 -*-
"""test_refintake.py — 参考图入库收口双硬闸的回归（2026-12-18）。

钉住的是 2026-12-18 事故本身：一批休闲裙四视图被直接覆盖进已提交且已进 G1 体检的
`蛋糕店员/参考图/三视图输入源/`，6 个文件静默换血。根因是写侧没有收口——本测试钉
`refintake` 的两道硬闸与三条放行路径：

1. 硬闸一·槽位冲突：目标槽已被 git 跟踪且内容不同 → 拒（rc≠0），不落盘；
   同内容 → no-op 放行（rc=0，changed=False）；--force → 放行（changed=True）。
2. 硬闸二·服装归属：新图与本装立绘 IoU 低、与别装已入库件 IoU 高且 margin≥0.05
   → 拒（疑似串槽）；--accept-mismatch → 放行且读数记 accept_mismatch=true。
3. 槽位映射：multiview_0/1/2/3 → front/left/back/right（官方键序），upscaled_* → tpose；
   文件名认不出 → 拒不猜；入库只落 `三视图输入源/` 单张，**不再自动拼 `整件三视图/` 拼图**
   （2026-12-31 起删掉拼图逻辑：多视图→单视图单行路，拼图只减不增）。
4. 落点自检：资产不在资源区仓 → 拒。

跑法：python _rigcheck\\tests\\test_refintake.py
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import riglib  # noqa: E402
from tools.asset import refintake  # noqa: E402


def _mk_image(path: Path, color=(200, 50, 50), cx=512, size=1024):
    from PIL import Image
    import numpy as np
    im = Image.new("RGB", (size, size), "white")
    a = np.array(im)
    a[300:700, cx - 100:cx + 100] = color
    Image.fromarray(a).save(path)


def _git(repo: Path, *args):
    riglib.git_triplet(repo, *args)


class _Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        # 资源区仓（remote 名含 rigcheck-assets 才过落点自检）
        _git(self.root, "init", "-q")
        _git(self.root, "config", "user.email", "t@t")
        _git(self.root, "config", "user.name", "t")
        _git(self.root, "remote", "add", "origin", "https://github.com/x/rigcheck-assets.git")
        self.asset = self.root / "测试资产"
        self.outfit = "常服"
        art = self.asset / self.outfit / "参考图" / "权威源立绘"
        art.mkdir(parents=True)
        # 本装立绘：中央红色块（与 front 夹具同位同色 → 归属 IoU=1.0）
        _mk_image(art / "测试-常服.png", (200, 50, 50), 512)
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-qm", "init")
        # 夹具图
        self.fix = self.root / ".fix"
        self.fix.mkdir()
        _mk_image(self.fix / "multiview_0_test.jpeg", (200, 50, 50), 512)   # front
        _mk_image(self.fix / "multiview_1_test.jpeg", (50, 200, 50), 300)   # left
        _mk_image(self.fix / "multiview_2_test.jpeg", (50, 50, 200), 512)   # back
        _mk_image(self.fix / "multiview_3_test.jpeg", (200, 200, 50), 700)  # right
        _mk_image(self.fix / "upscaled_test.jpeg", (100, 100, 100), 512)    # tpose

    def tearDown(self):
        self._td.cleanup()

    def _run(self, *argv):
        return refintake.main(["测试资产", "--root", str(self.root)] + list(argv))

    def _readout(self, outfit="常服"):
        p = self.asset / ".work" / "variants" / f"ref_intake_{outfit}.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


class TestSlotMap(_Base):
    def test_official_key_order(self):
        srcs = refintake.expand_srcs([str(self.fix / "*.jpeg")])
        cls = refintake.classify(srcs)
        self.assertEqual(set(cls["mapping"], ), {"front", "left", "back", "right", "tpose"})
        self.assertEqual(cls["mapping"]["front"].name, "multiview_0_test.jpeg")
        self.assertEqual(cls["mapping"]["left"].name, "multiview_1_test.jpeg")
        self.assertEqual(cls["mapping"]["back"].name, "multiview_2_test.jpeg")
        self.assertEqual(cls["mapping"]["right"].name, "multiview_3_test.jpeg")
        self.assertEqual(cls["mapping"]["tpose"].name, "upscaled_test.jpeg")
        self.assertEqual(cls["unknown"], [])

    def test_unknown_name_rejected(self):
        (self.fix / "random_name.jpeg").write_bytes(b"xx")
        srcs = refintake.expand_srcs([str(self.fix / "random_name.jpeg")])
        cls = refintake.classify(srcs)
        self.assertEqual(cls["mapping"], {})
        self.assertEqual(len(cls["unknown"]), 1)

    def test_multiview_out_of_range(self):
        srcs = [self.fix / "multiview_9_test.jpeg"]
        cls = refintake.classify(srcs)
        self.assertEqual(cls["mapping"], {})
        self.assertTrue(any("超出官方键序" in why for _, why in cls["unknown"]))


class TestSlotConflict(_Base):
    def test_committed_slot_different_content_rejected(self):
        # 蛋糕店员 left 槽已提交且内容不同 → 硬闸一拒
        cake = self.asset / "蛋糕店员" / "参考图" / "三视图输入源"
        cake.mkdir(parents=True)
        _mk_image(cake / "left.png", (50, 200, 50), 300)
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-qm", "cake")
        with self.assertRaises(SystemExit) as cm:
            self._run("--outfit", "蛋糕店员", "--zip", str(self.fix / "multiview_1_test.jpeg"))
        self.assertNotEqual(cm.exception.code, 0)
        # 拒落盘：left 槽内容未被换
        from PIL import Image
        import numpy as np
        a = np.array(Image.open(cake / "left.png").convert("RGB"))
        self.assertEqual(tuple(a[500, 300]), (50, 200, 50))

    def test_same_content_noop(self):
        # 第一次落盘（front.png 原不存在 → changed=True）；第二次同内容 → no-op
        self.assertEqual(self._run("--outfit", "常服", "--zip", str(self.fix / "multiview_0_test.jpeg")), 0)
        doc = self._readout()
        self.assertEqual(doc["staged"][0]["changed"], True)
        self.assertEqual(self._run("--outfit", "常服", "--zip", str(self.fix / "multiview_0_test.jpeg")), 0)
        self.assertEqual(self._readout()["staged"][0]["changed"], False)

    def test_force_overrides_committed(self):
        cake = self.asset / "蛋糕店员" / "参考图" / "三视图输入源"
        cake.mkdir(parents=True)
        _mk_image(cake / "left.png", (50, 200, 50), 300)
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-qm", "cake")
        self.assertEqual(self._run("--outfit", "蛋糕店员", "--zip", str(self.fix / "multiview_1_test.jpeg"),
                                   "--force"), 0)
        doc = self._readout("蛋糕店员")
        self.assertEqual(doc["staged"][0]["changed"], True)
        self.assertTrue(doc["force"])


class TestOutfitMatch(_Base):
    def test_cross_outfit_mismatch_rejected(self):
        # 蛋糕店员 left 槽已提交（绿块，与 left 夹具同位同色）
        cake = self.asset / "蛋糕店员" / "参考图" / "三视图输入源"
        cake.mkdir(parents=True)
        _mk_image(cake / "left.png", (50, 200, 50), 300)
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-qm", "cake")
        # 把 left 图喂给常服（本装立绘是红块，IoU 低；蛋糕店员 left IoU 高）→ 疑似串槽拒
        with self.assertRaises(SystemExit) as cm:
            self._run("--outfit", "常服", "--zip", str(self.fix / "multiview_1_test.jpeg"))
        self.assertNotEqual(cm.exception.code, 0)

    def test_accept_mismatch_records(self):
        cake = self.asset / "蛋糕店员" / "参考图" / "三视图输入源"
        cake.mkdir(parents=True)
        _mk_image(cake / "left.png", (50, 200, 50), 300)
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-qm", "cake")
        self.assertEqual(self._run("--outfit", "常服", "--zip", str(self.fix / "multiview_1_test.jpeg"),
                                   "--accept-mismatch"), 0)
        doc = self._readout("常服")
        self.assertTrue(doc["accept_mismatch"])
        row = next(r for r in doc["slot_rows"] if r["slot"] == "left")
        self.assertEqual(row["verdict"], "疑似串槽")

    def test_own_outfit_ok(self):
        self.assertEqual(self._run("--outfit", "常服", "--zip", str(self.fix / "multiview_0_test.jpeg")), 0)
        row = next(r for r in self._readout()["slot_rows"] if r["slot"] == "front")
        self.assertEqual(row["verdict"], "ok")
        self.assertGreater(row["own_ref_iou"], 0.9)

    def test_nonsquare_character_art_no_crash(self):
        # 权威源立绘是竖图（782×1450）与 1024² 四视图形状不同：不得抛 shape mismatch，归一网格后照常出读数
        from PIL import Image
        import numpy as np
        art = self.asset / self.outfit / "参考图" / "权威源立绘" / "测试-常服.png"
        im = Image.new("RGB", (782, 1450), "white")
        arr = np.array(im)
        arr[500:1000, 291:491] = (200, 50, 50)
        Image.fromarray(arr).save(art)
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-qm", "nonsquare")
        self.assertEqual(self._run("--outfit", "常服", "--zip", str(self.fix / "multiview_0_test.jpeg")), 0)
        row = next(r for r in self._readout()["slot_rows"] if r["slot"] == "front")
        self.assertEqual(row["verdict"], "ok")
        self.assertIsInstance(row["own_ref_iou"], float)
        self.assertGreater(row["own_ref_iou"], 0.3)


class TestLanding(_Base):
    def test_asset_not_in_repo_rejected(self):
        # 资产不在 git 仓内 → 落点自检拒
        orphan = self.root.parent / "orphan_asset"
        orphan.mkdir()
        try:
            with self.assertRaises(SystemExit):
                refintake.main(["orphan_asset", "--root", str(orphan), "--outfit", "常服",
                               "--zip", str(self.fix / "multiview_0_test.jpeg")])
        finally:
            import shutil
            shutil.rmtree(orphan, ignore_errors=True)


class TestOriginalBytes(_Base):
    def test_jpeg_bytes_preserved_not_png(self):
        # 2026-12-29：Tripo 导出以 JPEG 为主，refintake 旧行为 JPEG→PNG 把 2.2MB 胀成 4.9MB。
        # 新行为：原图字节直接落 .jpg，不解码重编码，不生成 PNG。
        self.assertEqual(self._run("--outfit", "常服", "--zip", str(self.fix / "*.jpeg"),
                                   "--accept-mismatch"), 0)
        dst = self.asset / "常服" / "参考图" / "三视图输入源"
        for slot, srcname in (("front", "multiview_0_test.jpeg"), ("tpose", "upscaled_test.jpeg")):
            self.assertTrue((dst / f"{slot}.jpg").is_file())
            self.assertFalse((dst / f"{slot}.png").is_file())
            self.assertEqual((dst / f"{slot}.jpg").read_bytes(),
                             (self.fix / srcname).read_bytes())

    def test_png_bytes_preserved(self):
        png = self.fix / "multiview_0_png.png"
        _mk_image(png, (200, 50, 50), 512)
        self.assertEqual(self._run("--outfit", "常服", "--zip", str(png)), 0)
        dst = self.asset / "常服" / "参考图" / "三视图输入源" / "front.png"
        self.assertTrue(dst.is_file())
        self.assertEqual(dst.read_bytes(), png.read_bytes())

    def test_existing_png_same_pixels_no_duplicate_on_jpeg_intake(self):
        # 旧资产槽位是 front.png，重跑同图 JPEG 源：逐像素相同 → no-op，不新增 front.jpg
        old = self.asset / "常服" / "参考图" / "三视图输入源" / "front.png"
        old.parent.mkdir(parents=True, exist_ok=True)
        # 模拟旧 refintake 产物：把同一张 JPEG 解码后存成 PNG（逐像素与 JPEG 解码一致）
        from PIL import Image
        Image.open(self.fix / "multiview_0_test.jpeg").convert("RGB").save(old, "PNG")
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-qm", "old png")
        self.assertEqual(self._run("--outfit", "常服", "--zip", str(self.fix / "multiview_0_test.jpeg")), 0)
        self.assertTrue(old.is_file())
        self.assertFalse((old.parent / "front.jpg").exists())
        self.assertFalse(self._readout()["staged"][0]["changed"])


class TestNoSheet(_Base):
    def test_no_sheet_made_when_four_views(self):
        self.assertEqual(self._run("--outfit", "常服", "--zip", str(self.fix / "*.jpeg"),
                                   "--accept-mismatch"), 0)
        slot = self.asset / "常服" / "参考图" / "三视图输入源"
        for name in ("front.jpg", "left.jpg", "back.jpg", "right.jpg", "tpose.jpg"):
            self.assertTrue((slot / name).is_file(), name)
        # 2026-12-31：refintake 不再生成四视图拼图，整件三视图/ 不应被创建
        self.assertFalse((self.asset / "常服" / "参考图" / "整件三视图").exists())
        self.assertFalse(hasattr(refintake, "make_sheet"))
        self.assertNotIn("sheet", self._readout())

    def test_gitkeep_removed(self):
        gk = self.asset / "常服" / "参考图" / "三视图输入源" / ".gitkeep"
        gk.parent.mkdir(parents=True, exist_ok=True)
        gk.write_text("")
        self.assertEqual(self._run("--outfit", "常服", "--zip", str(self.fix / "multiview_0_test.jpeg")), 0)
        self.assertFalse(gk.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
