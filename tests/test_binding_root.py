"""test_binding_root.py — 分层第二根 + 槽位名单一事实源（2026-12-03，纯 stdlib）。

盯三件事：

1. **单一事实源真的收住了**：`绑定成品` 之前散在 5 个模块各写一遍字面量，
   现在只许 `slots.py` 有。测试直接扫源码——任何非测试 py 里再出现 `"绑定成品"` 字面量就红。
   （比"检查 import 了"更硬：import 了照样能写第二份字面量。）
2. **跨根解析成立**：资产与交付件分居两棵树时，`--binding-root` 让指针解析出第三个/第四个候选。
   两种写法都要能过：树根相对 `资产/绑定成品/x.glb`、资产相对 `绑定工作区（tripo-p2.0）/x.glb`。
3. **跨根不是免检**：绑定根给错（空目录）仍然报 `DELIVERABLE_MISSING`，
   否则这套改造等于"加个参数就全绿"。

跑法：python _rigcheck\\run.py selftest --only binding_root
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

from infrastructure.registry import slots        # noqa: E402
from infrastructure.registry import status_scan  # noqa: E402

ASSET = "测试资产"


def _codes(doc):
    return [f["code"] for a in doc["assets"] for f in a["flags"]]


def _assets_tree() -> tempfile.TemporaryDirectory:
    """资产根：只有参考图 + 生成源，交付件不在。"""
    td = tempfile.TemporaryDirectory()
    root = Path(td.name)
    a = root / ASSET
    (a / "三视图").mkdir(parents=True)
    gen = a / "校服" / "生成源（tripo3d-p2）"
    gen.mkdir(parents=True)
    (gen / "a.obj").write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", encoding="utf-8")
    (a / "asset.json").write_text(json.dumps({
        "asset": "t", "status": "S5",
        "files": {
            "glb": f"{ASSET}/{slots.DELIVER_CANON}/v4.glb",            # 树根相对（主仓实际写法）
            "outfits": {"校服": {"glb": "绑定工作区（tripo-p2.0）/school.glb"}},  # 资产相对 + 别名 + 线名
        },
    }, ensure_ascii=False), encoding="utf-8")
    return td, root


def _binding_tree() -> tempfile.TemporaryDirectory:
    td = tempfile.TemporaryDirectory()
    root = Path(td.name)
    (root / ASSET / slots.DELIVER_CANON).mkdir(parents=True)
    (root / ASSET / slots.DELIVER_CANON / "v4.glb").write_bytes(b"glTF" + b"\0" * 8)
    line = root / ASSET / "绑定工作区（tripo-p2.0）"
    line.mkdir(parents=True)
    (line / "school.glb").write_bytes(b"glTF" + b"\0" * 8)
    return td, root


class T1_单一事实源(unittest.TestCase):
    def test_one_definition(self):
        offenders = []
        for p in HERE.glob("*.py"):
            if p.name == "slots.py" or p.name.startswith("test_"):
                continue
            if '"绑定成品"' in p.read_text(encoding="utf-8", errors="replace"):
                offenders.append(p.name)
        self.assertEqual(offenders, [], f"这些文件还在自己写槽位名字面量：{offenders}")

    def test_consumers_share_object(self):
        self.assertIs(status_scan.DELIVER_DIRS, slots.DELIVER)
        self.assertTrue(slots.DELIVER_CANON in status_scan._ASSET_MARKERS)
        self.assertIs(status_scan.is_deliver_ptr, status_scan.is_deliver_ptr)  # 委托存在
        self.assertTrue(slots.is_deliver_ptr(f"{ASSET}/{slots.DELIVER_CANON}/x.glb"))

    def test_line_name(self):
        self.assertEqual(slots.deliver_line("绑定工作区（tripo-p2.0）"), "tripo-p2.0")
        self.assertEqual(slots.deliver_line(slots.DELIVER_CANON), "")


class T2_跨根解析(unittest.TestCase):
    def test_without_binding_root_is_red(self):
        ta, ra = _assets_tree()
        with ta:
            doc = status_scan.scan_tree(ra, invar=False)
        self.assertIn("DELIVERABLE_MISSING", _codes(doc))
        self.assertEqual(doc["red"], 2, _codes(doc))

    def test_with_binding_root_resolves(self):
        ta, ra = _assets_tree()
        tb, rb = _binding_tree()
        with ta, tb:
            doc = status_scan.scan_tree(ra, invar=False, bind_root=rb)
        self.assertEqual(doc["red"], 0, _codes(doc))
        a = doc["assets"][0]
        self.assertTrue(a["files"]["glb"]["exists"])
        self.assertTrue(a["outfit_files"]["校服"]["glb"]["exists"])
        self.assertEqual(a.get("out_of_layer"), 0)


    def test_workspace_relative_pointer_uses_dist_prefix_once(self):
        from rigcheck_util import VOLUME_DIST
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            assets = root / "rigcheck-assets"
            directory = assets / ASSET
            directory.mkdir(parents=True)
            dist = root / VOLUME_DIST
            dist.mkdir()
            raw = f"{VOLUME_DIST}/{ASSET}/{slots.DELIVER_CANON}/v4.glb"
            expected = root / raw
            for scan_root in (root, assets):
                with self.subTest(scan_root=scan_root):
                    missing_path, hit = status_scan._resolve_ptr(
                        scan_root, directory, raw, dist, ledger_home=dist)
                    self.assertIsNone(hit)
                    self.assertEqual(missing_path, expected.as_posix())

            expected.parent.mkdir(parents=True)
            expected.write_bytes(b"glTF" + b"\0" * 8)
            path, hit = status_scan._resolve_ptr(assets, directory, raw, dist, ledger_home=dist)
            self.assertEqual(hit, expected)
            self.assertEqual(path, expected.as_posix())


class T3_跨根不是免检(unittest.TestCase):
    def test_wrong_binding_root_still_red(self):
        ta, ra = _assets_tree()
        tb, rb = _binding_tree()
        empty = tempfile.TemporaryDirectory()
        with ta, tb, empty:
            doc = status_scan.scan_tree(ra, invar=False, bind_root=Path(empty.name))
        self.assertEqual(doc["red"], 2, _codes(doc))
        self.assertIn("DELIVERABLE_MISSING", _codes(doc))


def _slot_binding_tree(lines=("tripo-p2.0",)) -> tempfile.TemporaryDirectory:
    """绑定区按槽位分线：资产/服装/绑定工作区（线）/x.glb —— 与老指针路径完全不同。"""
    td = tempfile.TemporaryDirectory()
    root = Path(td.name)
    for line in lines:
        d = root / ASSET / "校服" / f"绑定工作区（{line}）"
        d.mkdir(parents=True)
        (d / "v4.glb").write_bytes(b"glTF" + b"\0" * 8)
        (d / "school.glb").write_bytes(b"glTF" + b"\0" * 8)
    return td, root


class T4_槽位回找(unittest.TestCase):
    """物理搬迁后不手改 asset.json：指针写老路径，文件在新槽位，靠槽位规则回找。"""

    def test_flat_pointer_found_in_slot_layout(self):
        ta, ra = _assets_tree()
        tb, rb = _slot_binding_tree()
        with ta, tb:
            doc = status_scan.scan_tree(ra, invar=False, bind_root=rb)
        a = doc["assets"][0]
        self.assertEqual(doc["red"], 0, _codes(doc))
        self.assertTrue(a["outfit_files"]["校服"]["glb"]["exists"])
        self.assertEqual(a["outfit_files"]["校服"]["glb"].get("resolved_by"), "槽位回找")

    def test_two_lines_same_name_is_ambiguous_not_picked(self):
        ta, ra = _assets_tree()
        tb, rb = _slot_binding_tree(lines=("tripo-p2.0", "混元3d-3.1"))
        with ta, tb:
            doc = status_scan.scan_tree(ra, invar=False, bind_root=rb)
        codes = _codes(doc)
        self.assertIn("DELIVER_AMBIGUOUS", codes)
        # 不猜：歧义件不算命中，该指针仍是红
        self.assertGreaterEqual(doc["red"], 1)

    def test_holding_area_is_not_claimed(self):
        """`_待分线` 这类收纳目录不参与回找——否则等于替人猜归属。"""
        ta, ra = _assets_tree()
        tb, rb = _slot_binding_tree()
        hold = rb / ASSET / "_待分线（无服装token）"
        hold.mkdir(parents=True)
        (hold / "v4.glb").write_bytes(b"glTF" + b"\0" * 8)
        with ta, tb:
            doc = status_scan.scan_tree(ra, invar=False, bind_root=rb)
        a = doc["assets"][0]
        self.assertTrue(a["files"]["glb"]["exists"])   # 命中槽位那份，不是收纳区那份
        self.assertNotIn("_待分线", a["files"]["glb"]["path"])



class T5_按线子目录(unittest.TestCase):
    """`绑定工作区（tripo-p2.0）` 这类带线名的交付目录必须被扫描侧认出来。

    真树踩过：slots.deliver_subdirs 只认精确名 `绑定成品`/`绑定工作区`，
    把丛雨三件搬进 `和服/绑定工作区（tripo-p2.0）/` 后版本链从 3 掉到 0，
    status 却仍报绿（PASS_WITH_LIMITS）——「看不见」比「报红」危险。
    """

    def test_deliver_subdirs_sees_line_suffix(self):
        import tempfile
        from pathlib import Path
        from infrastructure.registry import slots
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "和服"
            (d / "绑定工作区（tripo-p2.0）").mkdir(parents=True)
            (d / "绑定成品").mkdir()
            names = [n for n, _ in slots.deliver_subdirs(d)]
        self.assertEqual(names, ["绑定成品", "绑定工作区（tripo-p2.0）"])

    def test_is_deliver_dir_prefix_but_is_deliver_exact(self):
        from infrastructure.registry import slots
        self.assertTrue(slots.is_deliver_dir("绑定工作区（hunyuan3d-3.1）"))
        self.assertTrue(slots.is_deliver_dir("绑定成品"))
        self.assertFalse(slots.is_deliver_dir("绑定成品说明"))
        self.assertFalse(slots.is_deliver("绑定工作区（tripo-p2.0）"))   # 精确名不含线名

    def test_outfit_dir_with_line_subdir_counts_as_outfit(self):
        """服装层只有「参考图 + 绑定工作区（线）」时也要认成服装层（否则件全丢）"""
        import tempfile
        from pathlib import Path
        from infrastructure.registry import status_scan as ss
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "校服"
            (d / "参考图").mkdir(parents=True)
            (d / "绑定工作区（tripo-p2.0）").mkdir(parents=True)
            self.assertTrue(ss._is_outfit_dir(d))


class T6_线内版本链(unittest.TestCase):
    """按线分包后：版本链要能在服装层里发现件，且默认交付件的 referenced 不能假阴。

    真树踩过两次：
      ① deliver_subdirs 只认精确名 → 丛雨搬进 和服/绑定工作区（tripo-p2.0）/ 后版本链 3→0；
      ② 默认交付件按 primary_outfit（「常服」）匹配，而它实际在「和服」层 → ref 假阴。
    """

    def _tree(self):
        td = tempfile.TemporaryDirectory()
        root = Path(td.name)
        a = root / ASSET
        line = a / "和服" / "绑定工作区（tripo-p2.0）"
        line.mkdir(parents=True)
        (a / "和服" / "参考图").mkdir(parents=True)
        (line / "sym_animated.blend").write_bytes(b"BLENDER" + b"\0" * 8)
        (line / "sym_animated.glb").write_bytes(b"glTF" + b"\0" * 8)
        line2 = a / "校服" / "绑定工作区（tripo-p2.0）"
        line2.mkdir(parents=True)
        (a / "校服" / "参考图").mkdir(parents=True)
        (line2 / "school_v4.blend").write_bytes(b"BLENDER" + b"\0" * 8)
        (line2 / "school_v4.glb").write_bytes(b"glTF" + b"\0" * 8)
        (a / "asset.json").write_text(json.dumps({
            "asset": "t", "status": "S5", "primary_outfit": "常服",
            "files": {
                "blend": f"{ASSET}/和服/绑定工作区（tripo-p2.0）/sym_animated.blend",
                "glb": f"{ASSET}/和服/绑定工作区（tripo-p2.0）/sym_animated.glb",
                "outfits": {"校服": {"glb": "校服/绑定工作区（tripo-p2.0）/school_v4.glb"}},
            },
        }, ensure_ascii=False), encoding="utf-8")
        return td, root

    def test_versions_found_in_line_dir(self):
        td, root = self._tree()
        with td:
            doc = status_scan.scan_tree(root, invar=False)
        a = doc["assets"][0]
        names = sorted(v["name"] for v in a["versions"])
        self.assertEqual(names, ["school_v4", "sym_animated"])
        self.assertTrue(all("绑定工作区（tripo-p2.0）" in v["dir"] for v in a["versions"]))
        self.assertEqual({v["outfit"] for v in a["versions"]}, {"和服", "校服"})

    def test_default_deliver_referenced_despite_outfit_alias(self):
        td, root = self._tree()
        with td:
            doc = status_scan.scan_tree(root, invar=False)
        v = {x["name"]: x for x in doc["assets"][0]["versions"]}
        self.assertTrue(v["sym_animated"]["referenced"], "默认交付件被当成没引用（服装别名对不上）")
        self.assertTrue(v["school_v4"]["referenced"])

class T7_工程归属(unittest.TestCase):
    """交付文件按同一台账块配对，不能借另一套服装或另一版工程。"""

    def _scan(self, *, school_source, primary_outfit="私服", invar=False):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            d = root / ASSET
            casual = d / "私服" / slots.DELIVER_CANON
            school = d / "制服" / slots.DELIVER_CANON
            for folder in (casual, school):
                folder.mkdir(parents=True)
            (casual / "casual.blend").write_bytes(b"BLENDER")
            if school_source:
                (school / "school.blend").write_bytes(b"BLENDER")
            files = {
                "primary_outfit": primary_outfit,
                "stage": "S5",
                "blend": f"私服/{slots.DELIVER_CANON}/casual.blend",
                "glb": f"私服/{slots.DELIVER_CANON}/casual.glb",
                "outfits": {"制服": {
                    "stage": "S5",
                    "blend": f"制服/{slots.DELIVER_CANON}/school.blend",
                    "glb": f"制服/{slots.DELIVER_CANON}/school.glb",
                }},
            }
            (d / "asset.json").write_text(json.dumps({
                "asset": "test", "status": "PASS_WITH_LIMITS",
                "files": files,
            }, ensure_ascii=False), encoding="utf-8")
            doc = status_scan.scan_tree(root, invar=invar)
            self.assertEqual(len(doc["assets"]), 1)
            asset = doc["assets"][0]
            summary = next(line for line in status_scan.render(doc).splitlines()
                           if line.startswith(ASSET))
            return asset, summary

    def test_missing_school_source_remains_red_even_when_casual_can_rebuild(self):
        for primary_outfit in ("私服", "制服"):
            with self.subTest(primary_outfit=primary_outfit):
                asset, summary = self._scan(school_source=False, primary_outfit=primary_outfit)
                flags = {(f["level"], f["code"], f["msg"].split(" → ")[0])
                         for f in asset["flags"]}
                self.assertIn(("yellow", "GLB_REBUILDABLE", "files.glb"), flags)
                self.assertIn(("red", "DELIVERABLE_MISSING", "files.outfits.制服.blend"), flags)
                self.assertIn(("red", "DELIVERABLE_MISSING", "files.outfits.制服.glb"), flags)
                self.assertNotIn(("yellow", "GLB_REBUILDABLE", "files.outfits.制服.glb"), flags)
                self.assertIn("缺", summary)
                self.assertNotIn("可重建", summary)
                self.assertTrue(any("找回原文件" in a for a in asset["actions"]))
                self.assertTrue(any("glb-export" in a for a in asset["actions"]))

    def test_only_matching_sources_make_both_glbs_rebuildable(self):
        asset, summary = self._scan(school_source=True)
        self.assertIn("可重建", summary)
        self.assertEqual({f["msg"].split(" → ")[0] for f in asset["flags"]
                          if f["code"] == "GLB_REBUILDABLE"}, {"files.glb", "files.outfits.制服.glb"})
        self.assertFalse(any("找回原文件" in a for a in asset["actions"]))

    def test_invariant_layer_does_not_treat_out_of_layer_slots_as_lost(self):
        asset, summary = self._scan(school_source=False, invar=True)
        self.assertIn("层外", summary)
        self.assertFalse(any(f["code"] in {"GLB_REBUILDABLE", "DELIVERABLE_MISSING"}
                             for f in asset["flags"]))
        self.assertFalse(any("找回原文件" in a or "glb-export" in a for a in asset["actions"]))


if __name__ == "__main__":
    try:  # 与 run.py 子进程口径一致（docs/143：GBK 控制台）
        from rigcheck_util import ensure_utf8_stdio
        ensure_utf8_stdio()
    except Exception:
        pass
    unittest.main(verbosity=2)
