"""test_reports_root.py — reports 根与资产根分离：换根不换结果（2026-12-04 六仓分治）。

真树踩坑：`scan_tree` 把资产目录从主仓根挪进 `rigcheck-assets/` 后，传给 `scan_asset`
的 `root` 变成资产子仓根；而 reports 只住主仓 `_rigcheck/reports/`。旧代码用
`root / "_rigcheck" / "reports" / "uv" / <资产>` 拼路径 → 磁盘 146 份读数全数成 0，
viewer 把 UV / 贴图页整页置灰，且全程无一处报错。

本件钉三件事：
  1. 单源 `reports_root()` 指向工具仓，不随资产根漂；
  2. 从枢纽根与资产子仓根扫同一份资产，`uv_reports` 必须一致且非零（换根不换结果）；
  3. 权威根无读数但别的根有 → 打 `UV_REPORTS_PATH_MISMATCH`，错位不再静默。

跑法：python _rigcheck\\run.py selftest --only reports_root
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import rigcheck_util  # noqa: E402
import status_scan    # noqa: E402

ASSET = "测试资产"


def _asset_json(parent: Path) -> Path:
    """造一个最小资产目录（asset.json 即 `_is_asset_dir` 的硬信号）。"""
    a = parent / ASSET
    a.mkdir(parents=True, exist_ok=True)
    (a / "asset.json").write_text(json.dumps({
        "asset": "t", "status": "S5",
        "files": {"glb": f"{ASSET}/绑定成品/v1.glb"},
    }, ensure_ascii=False), encoding="utf-8")
    return a


def _uv_json(home: Path) -> None:
    home.mkdir(parents=True, exist_ok=True)
    (home / "a_uv.json").write_text(
        json.dumps({"tool": "glb_uv_peek", "islands": 12}), encoding="utf-8")


def _codes(doc: dict) -> list[str]:
    return [f["code"] for a in doc["assets"] for f in a["flags"]]


class T1_单源指向工具仓(unittest.TestCase):
    def test_reports_root_default_is_tool_repo(self):
        self.assertEqual(rigcheck_util.reports_root(),
                         rigcheck_util.REPO_ROOT / "_rigcheck" / "reports")

    def test_reports_root_accepts_injected_tool_root(self):
        self.assertEqual(rigcheck_util.reports_root(Path("/tmp/tool")),
                         Path("/tmp/tool") / "_rigcheck" / "reports")

    def test_no_bare_reports_join_in_status_scan(self):
        """除错位哨兵的反查外，非 util 模块不许再按任意根拼 reports。"""
        offenders = []
        for ln in (HERE / "status_scan.py").read_text(encoding="utf-8").splitlines():
            if ('root / "_rigcheck" / "reports"' in ln
                    and "stray" not in ln and "单仓布局" not in ln):
                offenders.append(ln.strip())
        self.assertEqual(offenders, [], f"还在裸拼 reports 路径：{offenders}")


class T2_换根不换结果(unittest.TestCase):
    """枢纽根 `status .` 与叶子仓 `status rigcheck-assets` 必须看到同一份读数。"""

    def test_hub_and_leaf_root_see_same_uv_count(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            tool = base / "hub"                 # 工具仓根（同时是枢纽根）
            leaf = tool / "rigcheck-assets"     # 资产子仓根
            _asset_json(leaf)
            _uv_json(tool / "_rigcheck" / "reports" / "uv" / ASSET)

            hub_doc = status_scan.scan_tree(tool, invar=False, tool_root=tool)
            leaf_doc = status_scan.scan_tree(leaf, invar=False, tool_root=tool)

            for name, doc in (("枢纽根", hub_doc), ("资产子仓根", leaf_doc)):
                self.assertEqual(len(doc["assets"]), 1, f"{name} 没扫到资产")
                a = doc["assets"][0]
                self.assertEqual(a["uv_reports"], 1, f"{name} 的 UV 读数被数丢了")
                self.assertNotIn("UV_REPORTS_PATH_MISMATCH", _codes(doc))


class T3_错位不静默(unittest.TestCase):
    """权威根无读数、资产根下有 → 报黄，把「路径错」从「数据空」里分出来。"""

    def test_uv_under_asset_root_flags_mismatch(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            tool = base / "tool"
            leaf = base / "rigcheck-assets"
            _asset_json(leaf)
            # 读数错落在资产根自己拼的 _rigcheck/reports/uv 下（六仓分治前的老写法）
            _uv_json(leaf / "_rigcheck" / "reports" / "uv" / ASSET)

            doc = status_scan.scan_tree(leaf, invar=False, tool_root=tool)
            rec = doc["assets"][0]
            self.assertEqual(rec["uv_reports"], 0)
            self.assertIn("UV_REPORTS_PATH_MISMATCH", _codes(doc))
            self.assertIn("_rigcheck/reports/uv",
                          next(f["msg"] for f in rec["flags"]
                               if f["code"] == "UV_REPORTS_PATH_MISMATCH"))

    def test_genuinely_empty_stays_quiet(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            tool = base / "tool"
            leaf = base / "rigcheck-assets"
            _asset_json(leaf)
            doc = status_scan.scan_tree(leaf, invar=False, tool_root=tool)
            self.assertEqual(doc["assets"][0]["uv_reports"], 0)
            self.assertNotIn("UV_REPORTS_PATH_MISMATCH", _codes(doc))


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()          # GBK 控制台直跑：断言消息里的 ✓⚠→ 会抛 UnicodeEncodeError（docs/143 #6）
    unittest.main(verbosity=2)
