"""test_stage_ledger.py — 阶段指针进台账后的判据网（docs/1005 §七之三，纯 stdlib，不开 Blender）。

盯三件事：

1. **写入口**：`tools/asset/manifest.py --stage` 只改阶段键、metadata-only，护栏与 `--primary-outfit` 同严
   （带交付参数拒、`--outfit` 指向不存在的块拒、形如 `S3.5` 才收，`s3.5` 归一化）。
2. **不被洗**：`_file_block` 的保全键集含 `stage` —— 重跑 deliver 只更新读数，不能把阶段指针清没
   （与 `gen_*`、冻结指纹同律；AGENTS「重跑 deliver 洗掉 known_limits」那族教训的延伸）。
3. **读出口**：`scan_asset` 的 `stage_ledger` / `outfit_stages` 与两个黄码
   （`STAGE_LEDGER_CONFLICT` / `STAGE_LEDGER_MISSING`）；半阶段台账（S3.5）与只能写整数的
   `说明.md` 模板**不算冲突**，只出行动提示——否则每次写半步都假红一片。

跑法：`python _rigcheck\\test_stage_ledger.py`（或 `run.py selftest --only stage_ledger`）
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

from tools.asset import manifest      # noqa: E402
from infrastructure.registry import status_scan   # noqa: E402

PY = sys.executable

SHUOMING = "# 测试角色\n\n**当前 S{stage} 完**（PASS_WITH_LIMITS）。\n\n## 下一步\n\nS{next} 干点别的。\n"


def _mk(root: Path, files: dict, stage_txt: int = 4) -> Path:
    d = root / "作品-角色"
    (d / "绑定成品").mkdir(parents=True)
    glb = d / "绑定成品" / "x.glb"
    glb.write_bytes(b"glTF")
    blend = d / "绑定成品" / "x.blend"
    blend.write_bytes(b"BLEND")
    doc = {
        "asset": "ch_x", "kind": "character", "generated": "2026-12-02T00:00:00+08:00",
        "files": {"blend": str(blend), "glb": str(glb), **files},
        "bind": "ok", "known_limits": [], "geometry": {}, "rig": {},
        "checks": {}, "status": "PASS_WITH_LIMITS", "reasons": [], "refs": {},
    }
    (d / "asset.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    (d / "说明.md").write_text(SHUOMING.format(stage=stage_txt, next=stage_txt + 1), encoding="utf-8")
    return d


def _run(root: Path, *extra):
    return subprocess.run([PY, str(HERE / "tools/asset/manifest.py"), "--asset", "作品-角色",
                           "--out", "作品-角色/asset.json", *extra],
                          cwd=str(root), capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def _codes(root: Path) -> tuple[list, dict]:
    d = root / "作品-角色"
    rec = status_scan.scan_asset(root, d)
    return [f["code"] for f in rec["flags"]], rec


class StageWrite(unittest.TestCase):
    def test_writes_top_level_and_normalizes(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _mk(root, {})
            r = _run(root, "--stage", "s3.5")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            fl = json.loads((root / "作品-角色/asset.json").read_text(encoding="utf-8"))["files"]
            self.assertEqual(fl["stage"], "S3.5")           # 归一化：补 S、大写

    def test_refuses_with_delivery_args(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            d = _mk(root, {})
            r = _run(root, "--stage", "S4", "--glb", str(d / "绑定成品" / "x.glb"))
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("不与其他写参数同用", r.stdout + r.stderr)

    def test_refuses_missing_outfit_block(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _mk(root, {})
            r = _run(root, "--stage", "S4", "--outfit", "水手服")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("没有 files.outfits.水手服", r.stdout + r.stderr)

    def test_outfit_stage_is_surgical(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _mk(root, {"outfits": {"水手服": {"glb": "作品-角色/绑定成品/x.glb"}}})
            r = _run(root, "--stage", "S3.5", "--outfit", "水手服")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            fl = json.loads((root / "作品-角色/asset.json").read_text(encoding="utf-8"))["files"]
            self.assertEqual(fl["outfits"]["水手服"]["stage"], "S3.5")
            self.assertIsNone(fl.get("stage"))               # 顶层不被旁套写脏

    def test_file_block_keeps_stage(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            glb, blend = p / "a.glb", p / "a.blend"
            glb.write_bytes(b"x"), blend.write_bytes(b"y")
            blk = manifest._file_block(str(blend), str(glb), {"stage": "S5", "gen_obj": "x.obj"})
            self.assertEqual(blk["stage"], "S5")             # 重跑 deliver 不许洗阶段
            self.assertEqual(blk["gen_obj"], "x.obj")


class StageRead(unittest.TestCase):
    def test_missing_when_no_key(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _mk(root, {})
            codes, _ = _codes(root)
            self.assertIn("STAGE_LEDGER_MISSING", codes)

    def test_hint_is_copy_pasteable(self):
        """提示语照抄必须能跑：`tools/asset/manifest.py` 的 `--asset` 是必填参数，漏了就 argparse 直接退。

        2026-12-03 实测踩过：照抄 status 的提示只会得到 `error: the following arguments
        are required: --asset`，等于把修法写成一段跑不通的命令。
        """
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _mk(root, {})
            _, rec = _codes(root)
            hints = [f["msg"] for f in rec["flags"] if f["code"] == "STAGE_LEDGER_MISSING"]
            self.assertTrue(hints)
            for h in hints:
                if "tools/asset/manifest.py" in h:
                    self.assertIn("--asset", h, h)

    def test_match_is_quiet(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _mk(root, {"stage": "S4"}, stage_txt=4)
            codes, rec = _codes(root)
            self.assertNotIn("STAGE_LEDGER_CONFLICT", codes)
            self.assertNotIn("STAGE_LEDGER_MISSING", codes)
            self.assertEqual(rec["stage_ledger"], "S4")

    def test_mismatch_flags(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _mk(root, {"stage": "S2"}, stage_txt=4)
            codes, _ = _codes(root)
            self.assertIn("STAGE_LEDGER_CONFLICT", codes)

    def test_half_stage_is_not_a_conflict(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _mk(root, {"stage": "S3.5"}, stage_txt=3)
            codes, rec = _codes(root)
            self.assertNotIn("STAGE_LEDGER_CONFLICT", codes)   # 手写模板写不出半步 ≠ 台账过期
            self.assertTrue(any("半步" in a for a in rec["actions"]), rec["actions"])

    def test_outfit_without_stage_flags(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _mk(root, {"stage": "S4",
                       "outfits": {"水手服": {"glb": "作品-角色/绑定成品/x.glb"}}}, stage_txt=4)
            codes, rec = _codes(root)
            self.assertIn("STAGE_LEDGER_MISSING", codes)
            self.assertIsNone(rec["outfit_stages"]["水手服"])


if __name__ == "__main__":
    import os
    os.chdir(Path(__file__).resolve().parent.parents[1])   # 与 selftest 同 cwd（主仓根），见 docs/220
    unittest.main(verbosity=2)
