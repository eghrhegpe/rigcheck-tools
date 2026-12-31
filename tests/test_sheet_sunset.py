# -*- coding: utf-8 -*-
"""tests/test_sheet_sunset.py — 四视图拼图/多视图只读扫描的回归（2026-12-31）

钉住四件事：
1) 分类口径：输入源有可用单图（front + ≥1 其它视角）+ 整件三视图/ 横版拼图 → REMOVABLE；
   只有 tpose 或只有 front 一张 → KEEP_NEED_SINGLE（拼图仍唯一视图来源，不能提醒删）；
   整件三视图/ 里只有疑似单张（方形、名字不带三视图/sheet）→ SINGLE_IN_SLOT，不计入可删。
2) 单图判定：三视图输入源/ 只认拆开的单张文件名（front/left/right/back/tpose 及中文别名），
   拼图名（三视图/四视图/合集/sheet）不算单图；非图片文件忽略。
3) 只读：扫描与 main() 前后文件集合、字节、mtime 不变（报告写到根外除外）。
4) 出口：--json 报告字段齐全；根不存在 → 退出码 2；终端文本含只读提示。

跑法：python _rigcheck\\run.py selftest --only sheet_sunset
"""
from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from PIL import Image  # noqa: E402

from tools.asset import sheet_sunset  # noqa: E402


def _img(path: Path, w: int, h: int, color=(120, 160, 200, 255)):
    path.parent.mkdir(parents=True, exist_ok=True)
    fmt = "PNG" if path.suffix.lower() in (".png",) else (
        "JPEG" if path.suffix.lower() in (".jpg", ".jpeg") else "WEBP")
    im = Image.new("RGBA" if fmt != "JPEG" else "RGB", (w, h), color if fmt != "JPEG" else color[:3])
    im.save(path, fmt)


def _outfit(root: Path, asset: str, outfit: str) -> Path:
    d = root / asset / outfit / "参考图"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _snap(root: Path):
    return {str(p.relative_to(root)): (p.stat().st_size, p.stat().st_mtime_ns)
            for p in sorted(root.rglob("*")) if p.is_file()}


class SheetSunsetTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "assets"
        r = self.root

        # 1) 可用单图（3 视角）+ 横版 jpg 拼图 → REMOVABLE
        ref = _outfit(r, "A-角色A", "制服")
        for v in ("front", "left", "back"):
            _img(ref / "三视图输入源" / f"{v}.png", 300, 500)
        _img(ref / "整件三视图" / "A-制服-四视图.jpg", 1600, 400)

        # 2) 只有 tpose 单图 + 拼图 → KEEP_NEED_SINGLE
        ref = _outfit(r, "A-角色A", "私服")
        _img(ref / "三视图输入源" / "tpose.webp", 300, 500)
        _img(ref / "整件三视图" / "A-私服-四视图.jpg", 1600, 400)

        # 3) 只有 front 一张（不足 2 视角）+ 拼图 → KEEP_NEED_SINGLE
        ref = _outfit(r, "A-角色A", "睡衣")
        _img(ref / "三视图输入源" / "front.png", 300, 500)
        _img(ref / "整件三视图" / "A-睡衣-三视图.png", 1600, 400)

        # 4) 拼图槽里只有方形疑似单张（名字不带三视图）→ SINGLE_IN_SLOT
        ref = _outfit(r, "A-角色A", "常服")
        _img(ref / "三视图输入源" / "front.png", 300, 500)
        _img(ref / "三视图输入源" / "left.png", 300, 500)
        _img(ref / "整件三视图" / "T姿正面.png", 400, 400)

        # 5) 拼图槽同时有横版拼图 + 方形疑似单张 → 仍 REMOVABLE，疑似单张单列
        ref = _outfit(r, "A-角色A", "体操服")
        _img(ref / "三视图输入源" / "front.png", 300, 500)
        _img(ref / "三视图输入源" / "back.png", 300, 500)
        _img(ref / "整件三视图" / "A-体操服-三视图.jpg", 1600, 400)
        _img(ref / "整件三视图" / "A-体操服-正面.png", 400, 400)
        (ref / "整件三视图" / "notes.txt").write_text("ignore me", encoding="utf-8")

        # 6) 无拼图槽（已干净）+ 旧名 views 容忍
        ref = _outfit(r, "B-角色B", "制服")
        _img(ref / "三视图输入源" / "front.png", 300, 500)
        _img(ref / "三视图输入源" / "back.png", 300, 500)

        # 7) 输入源里误放横版拼图名：不算单图（front 缺失）→ KEEP_NEED_SINGLE
        ref = _outfit(r, "B-角色B", "私服")
        _img(ref / "三视图输入源" / "A-私服-三视图.jpg", 1600, 400)
        _img(ref / "整件三视图" / "A-私服-三视图.jpg", 1600, 400)

        # 非服装目录 / 无 参考图 的目录：跳过
        (r / "A-角色A" / "说明.md").write_text("hi", encoding="utf-8")
        (r / "B-角色B" / "杂项").mkdir(parents=True, exist_ok=True)
        (r / "_archive").mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        self._tmp.cleanup()

    def _by_path(self, report):
        return {it["path"].replace("\\", "/"): it for it in report["items"]}

    def test_classification(self):
        rep = sheet_sunset.scan(self.root)
        items = self._by_path(rep)
        self.assertEqual(rep["tool"], "sheet_sunset")
        self.assertTrue(rep["read_only"])
        self.assertEqual(set(items), {
            "A-角色A/制服", "A-角色A/私服", "A-角色A/睡衣", "A-角色A/常服",
            "A-角色A/体操服", "B-角色B/私服",
        })
        self.assertNotIn("B-角色B/制服", items)  # 无拼图槽：不列提醒
        self.assertEqual(items["A-角色A/制服"]["status"], "REMOVABLE")
        self.assertTrue(items["A-角色A/制服"]["usable_single"])
        self.assertEqual(sorted(v["view"] for v in items["A-角色A/制服"]["views"]),
                         ["back", "front", "left"])
        self.assertEqual(len(items["A-角色A/制服"]["sheets"]), 1)
        self.assertEqual(items["A-角色A/制服"]["sheets"][0]["width"], 1600)

        self.assertEqual(items["A-角色A/私服"]["status"], "KEEP_NEED_SINGLE")
        self.assertIn("front", items["A-角色A/私服"]["reason"])
        self.assertFalse(items["A-角色A/私服"]["usable_single"])

        self.assertEqual(items["A-角色A/睡衣"]["status"], "KEEP_NEED_SINGLE")
        self.assertEqual(items["A-角色A/睡衣"]["view_keys"], ["front"])

        self.assertEqual(items["A-角色A/常服"]["status"], "SINGLE_IN_SLOT")
        self.assertEqual(items["A-角色A/常服"]["sheets"], [])
        self.assertEqual(len(items["A-角色A/常服"]["single_like"]), 1)

        self.assertEqual(items["A-角色A/体操服"]["status"], "REMOVABLE")
        self.assertEqual(len(items["A-角色A/体操服"]["sheets"]), 1)
        self.assertEqual(len(items["A-角色A/体操服"]["single_like"]), 1)

        # 拼图名不算单图：输入源里只有一张三视图.jpg → 无可用单图
        self.assertEqual(items["B-角色B/私服"]["status"], "KEEP_NEED_SINGLE")
        self.assertEqual(items["B-角色B/私服"]["view_keys"], [])

        s = rep["summary"]
        self.assertEqual(s["outfits_scanned"], 7)
        self.assertEqual(s["outfits_clean_no_sheet"], 1)
        self.assertEqual(s["status_counts"]["REMOVABLE"], 2)
        self.assertEqual(s["status_counts"]["KEEP_NEED_SINGLE"], 3)
        self.assertEqual(s["status_counts"]["SINGLE_IN_SLOT"], 1)
        self.assertEqual(s["removable_sheet_files"], 2)

    def test_read_only_and_json_and_text(self):
        before = _snap(self.root)
        rep = sheet_sunset.scan(self.root)
        self.assertEqual(before, _snap(self.root))
        out = Path(self._tmp.name) / "report.json"
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = sheet_sunset.main(["--root", str(self.root), "--json", str(out), "--list-limit", "0"])
        self.assertEqual(rc, 0)
        self.assertEqual(before, _snap(self.root))  # 报告写在根外，资产树未被改动
        data = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(data["summary"], rep["summary"])
        text = buf.getvalue()
        for needle in ("SHEET_SUNSET", "只读扫描", "REMOVABLE", "KEEP_NEED_SINGLE",
                       "SINGLE_IN_SLOT", "只输出移除提醒", "git rm"):
            self.assertIn(needle, text)

    def test_missing_root_returns_2(self):
        missing = Path(self._tmp.name) / "nope"
        err = io.StringIO()
        from contextlib import redirect_stderr
        with redirect_stderr(err):
            rc = sheet_sunset.main(["--root", str(missing)])
        self.assertEqual(rc, 2)
        self.assertIn("资产根不存在", err.getvalue())

    def test_view_key_aliases(self):
        self.assertEqual(sheet_sunset.view_key("front.webp"), "front")
        self.assertEqual(sheet_sunset.view_key("正面.png"), "front")
        self.assertEqual(sheet_sunset.view_key("T-POSE.jpg"), "tpose")
        self.assertIsNone(sheet_sunset.view_key("front_old.png"))
        self.assertIsNone(sheet_sunset.view_key("三视图.webp"))


if __name__ == "__main__":
    unittest.main()
