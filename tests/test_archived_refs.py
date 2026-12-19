"""test_archived_refs.py — 搬迁账本（asset.json `files.archived`）的回归（2026-12-03）。

背景：把「无服装 token 的旧绑定件」搬进 `_待分线（无服装token）/` 会打断 45 篇历史文档里的
精确路径（实测 60 处）。改文档 = 改写当时的证据；不改 = `md_dangling` 涨红。
折中是搬迁时记一张账：`files.archived` 里 旧路径 → 新路径，闸门按账找新位置。

三条必须钉住的语义：
1. **有账且新位置在盘 → 不算悬空**（否则这套改造等于没做）；
2. **有账但新位置不在盘 → 照断**（账本不是免检令牌，写错要暴露）；
3. **没账 → 照旧断**（不能因为引入了这个机制就整体放宽）。

跑法：python _rigcheck\\run.py selftest --only archived_refs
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

from infrastructure.registry import status_scan as ss  # noqa: E402

ASSET = "千恋万花-丛雨"
ARCH = "绑定成品/_待分线（无服装token）"


class _Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        self.asset = self.root / ASSET
        (self.asset / "绑定成品").mkdir(parents=True)
        (self.root / "docs").mkdir()

    def tearDown(self):
        self._td.cleanup()

    def asset_json(self, archived=None):
        doc = {"files": {}}
        if archived is not None:
            doc["files"]["archived"] = archived
        (self.asset / "asset.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")

    def doc(self, text: str):
        (self.root / "docs" / "900-test.md").write_text(text, encoding="utf-8")

    def dangling(self):
        return ss.scan_md_pointers(self.root)


class TestArchived(_Base):
    def test_moved_with_book_entry_is_clean(self):
        """搬到新目录 + 记账 → 文档那行旧路径不再算悬空"""
        self.asset_json({"绑定成品/congyu_rigged_v2.glb": f"{ARCH}/congyu_rigged_v2.glb"})
        dst = self.asset / ARCH / "congyu_rigged_v2.glb"
        dst.parent.mkdir(parents=True)
        dst.write_bytes(b"x")
        self.doc(f"证据：`{ASSET}/绑定成品/congyu_rigged_v2.glb` 当时读数如此。\n")
        self.assertEqual(self.dangling(), [])

    def test_book_entry_without_target_still_dangles(self):
        """账本写了、新位置没文件 → 照断（账不是免检）"""
        self.asset_json({"绑定成品/congyu_rigged_v2.glb": f"{ARCH}/congyu_rigged_v2.glb"})
        self.doc(f"证据：`{ASSET}/绑定成品/congyu_rigged_v2.glb`。\n")
        out = self.dangling()
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["misses"][0]["kind"], "file_missing")

    def test_no_book_entry_still_dangles(self):
        """没记账 → 与改造前一致，照断"""
        self.asset_json()
        self.doc(f"证据：`{ASSET}/绑定成品/congyu_rigged_v2.glb`。\n")
        self.assertEqual(len(self.dangling()), 1)

    def test_asset_relative_key_also_works(self):
        """账本键写成资产级（千恋万花-丛雨/绑定成品/x）也要认"""
        self.asset_json({f"{ASSET}/绑定成品/ARP绑骨成品.blend": f"{ARCH}/ARP绑骨成品.blend"})
        dst = self.asset / ARCH / "ARP绑骨成品.blend"
        dst.parent.mkdir(parents=True)
        dst.write_bytes(b"x")
        self.doc("当时用了 `绑定成品/ARP绑骨成品.blend`。\n")
        self.assertEqual(self.dangling(), [])

    def test_tree_relative_both_sides(self):
        """账本键与文档引用都是树根相对（`资产/绑定成品/x`）—— 主仓实际写法

        真树踩过：旧实现把账本键剥成资产相对、值却留着资产前缀，
        而文档里的引用是树根相对，两边对不上 → 记了账照样报 10 条悬空。
        """
        self.asset_json({f"{ASSET}/绑定成品/congyu_animated.glb": f"{ASSET}/{ARCH}/congyu_animated.glb"})
        dst = self.asset / ARCH / "congyu_animated.glb"
        dst.parent.mkdir(parents=True)
        dst.write_bytes(b"x")
        self.doc(f"证据：`{ASSET}/绑定成品/congyu_animated.glb`。\n")
        self.assertEqual(self.dangling(), [])

    def test_dir_level_entry_covers_whole_subtree(self):
        """整目录搬迁：账本一条 `旧目录/ -> 新目录/` 要覆盖它下面任意文件。

        生成源一搬几千个文件（`生成源（tripo3d-p2）/智能网格/x.obj` 这种），
        逐文件记账不现实；档门只认「旧路径 → 新位置在盘」，前缀映射同样成立。
        """
        self.asset_json({"生成源（tripo3d-p2）/": "和服/生成源（tripo3d-p2）/"})
        dst = self.asset / "和服" / "生成源（tripo3d-p2）" / "智能网格" / "v1.obj"
        dst.parent.mkdir(parents=True)
        dst.write_text("v 0 0 0\n", encoding="utf-8")
        self.doc(f"证据：`{ASSET}/生成源（tripo3d-p2）/智能网格/v1.obj`。\n")
        self.assertEqual(self.dangling(), [])

    def test_dir_level_entry_without_target_still_dangles(self):
        """目录级账本写了但新目录不在盘 → 照断（不许拿前缀当免检）"""
        self.asset_json({"生成源（tripo3d-p2）/": "和服/生成源（tripo3d-p2）/"})
        self.doc(f"证据：`{ASSET}/生成源（tripo3d-p2）/智能网格/v1.obj`。\n")
        self.assertEqual(len(self.dangling()), 1)

    def test_broken_book_does_not_break_scan(self):
        """账本写成非 dict / 值不是字符串时不能炸，只当没记"""
        (self.asset / "asset.json").write_text(
            json.dumps({"files": {"archived": ["oops"]}}, ensure_ascii=False), encoding="utf-8")
        self.doc(f"证据：`{ASSET}/绑定成品/congyu_rigged_v2.glb`。\n")   # 别用 x.glb：那是占位名，会被 _example 放过
        self.assertEqual(len(self.dangling()), 1)



    def test_same_named_dir_in_two_assets_does_not_cross(self):
        """两个资产都搬过同名目录（生成源（混元3d-3.1）/）时，裸目录键会互相覆盖；
        文档指向 A 的件不能借 B 的账放行，必须用「资产名 + 目录」限定形命中 A 自己。"""
        bk = {"生成源（混元3d-3.1）/": "神刀服/生成源（混元3d-3.1）/"}
        self.asset_json(bk)
        dst = self.asset / "神刀服" / "生成源（混元3d-3.1）" / "原始"
        dst.mkdir(parents=True)
        (dst / "x.obj").write_bytes(b"x")
        b = self.root / "千恋万花-马庭芦花"
        (b / "绑定成品").mkdir(parents=True)
        (b / "asset.json").write_text(
            json.dumps({"files": {"archived": {
                "生成源（混元3d-3.1）/": "千恋万花-马庭芦花/和服/生成源（混元3d-3.1）/"}}},
                ensure_ascii=False), encoding="utf-8")
        self.doc(f"证据：`{ASSET}/生成源（混元3d-3.1）/原始/x.obj`。\n")
        self.assertEqual(self.dangling(), [])


if __name__ == "__main__":
    try:
        from rigcheck_util import ensure_utf8_stdio
        ensure_utf8_stdio()
    except Exception:
        pass
    unittest.main(verbosity=2)
