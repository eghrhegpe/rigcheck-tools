"""test_ledger_metrics.py — 台账显示口径的回归网（2026-12-01，纯 stdlib，不开 Blender）。

盯的是「台账那个数到底是什么」这一族，不是形变本身：

1. **峰值口径**：探针的 `worst` 按 `(gt_edge, max_mm)` 排序截断（probe_deform.py:355），
   所以 `worst[0].max_mm` 是「撕边最多姿态的峰值」，不是全量峰值。8 件实测 7 件低报
   （芳乃 64.87 显示 vs 139.31 真值），`worst_bone` 归因也跟着偏。固化必须走 `peak_*`。
2. **新鲜度基准**：`backup_manifest.sha256` 由 doctor 全树重算，只能证明「距上次重算以来
   没变」——真重导过只要跑一次 doctor 就被洗成 `copy_only`。基准必须是 asset.json 里随读数
   一起冻结的 `files.*_sha`，且事后补写的（`sha_src=stamped`）要如实降级标注。
3. **超线姿态数**：probe 的字段名叫 `failed_poses`，语义是「gt_edge>0 的姿态数」（不是跑失败），
   status_scan 另带自说明键 `over_line_poses` 给界面用。
4. **锐评台账面**：`api_view` 是 `/api/critique` 与页面筛选的唯一数据源（坏 JSON 降级不崩），
   `--set-status` 是挂起项唯一的结清通道，护栏与 `add_finding` 同严。

跑法：`python _rigcheck\\test_ledger_metrics.py -v`
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from tools.asset import manifest          # noqa: E402
from infrastructure.registry import status_scan       # noqa: E402
from infrastructure.reports import critique_log  # noqa: E402
import rigcheck_util     # noqa: E402

PY = sys.executable


def sha_of(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def fresh_probe_round():
    """同轮探针的最小骨架：worst[0] 按超线边最多（gt_edge 大、mm 小），峰值在另一条。"""
    rows = [
        {"bone": "DEF-spine", "axis": "Y", "deg": 45.0, "gt_edge": 900, "max_mm": 64.87},
        {"bone": "DEF-upper_arm.L", "axis": "X", "deg": -45.0, "gt_edge": 594, "max_mm": 139.31},
        {"bone": "DEF-thigh.R", "axis": "Z", "deg": 45.0, "gt_edge": 12, "max_mm": 30.0},
    ]
    worst = sorted(rows, key=lambda r: (r["gt_edge"], r["max_mm"]), reverse=True)[:15]
    return {"armature": "T_Rig", "gate_mm": 9.01, "height_m": 1.001, "poses_run": len(rows),
            "failed_poses": sum(1 for r in rows if r["gt_edge"] > 0),
            "poses_blocked": 0, "blocked_bones": [], "named_poses": [],
            "generated": "2026-11-29T19:34:18+08:00",
            "worst": worst, "all_poses": rows, "bone_axis": [], "roll_flags": []}


class PeakSelection(unittest.TestCase):
    def test_peak_is_max_mm_not_max_edges(self):
        pk = manifest.peak_of(fresh_probe_round()["all_poses"])
        self.assertEqual(pk["max_mm"], 139.31)          # 全量峰值
        self.assertEqual(pk["bone"], "DEF-upper_arm.L")
        # 反例锚点：按超线边排序的首条只有 64.87mm——旧口径正是把这条当「形变最坏」
        w0 = fresh_probe_round()["worst"][0]
        self.assertEqual(w0["max_mm"], 64.87)

    def test_empty_and_missing_max_mm(self):
        self.assertIsNone(manifest.peak_of([]))
        self.assertIsNone(manifest.peak_of(None))
        self.assertIsNone(manifest.peak_of([{"bone": "x", "gt_edge": 5}]))
        self.assertEqual(manifest.peak_of([{"max_mm": 1}, {"max_mm": 9.5}])["max_mm"], 9.5)

    def test_worst_fingerprint_is_the_round_identity(self):
        fp = manifest.worst_fingerprint
        a = [{"bone": "b1", "max_mm": 1.0, "gt_edge": 2}, {"bone": "b2", "max_mm": 3.0, "gt_edge": 4}]
        self.assertEqual(fp(a), [("b1", 1.0, 2), ("b2", 3.0, 4)])
        self.assertNotEqual(fp(a), fp([{"bone": "b1", "max_mm": 1.1, "gt_edge": 2}]))


class FreezeSha(unittest.TestCase):
    def test_files_sha_matches_hashlib_and_omits_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "a.glb"
            p.write_bytes(b"glb-bytes")
            out = manifest.files_sha(glb=str(p))
            self.assertEqual(out["glb_sha"], sha_of(p))
            self.assertEqual(out["sha_src"], "freeze")           # deliver 路径 = 随读数冻结
            self.assertNotIn("blend_sha", out)                    # 缺件不写空键
            self.assertEqual(manifest.files_sha(), {})

    def test_stamp_sha_is_surgical(self):
        """--stamp-sha 只许往 files 段加指纹：其余键（checks/known_limits/status）逐字保留。"""
        with tempfile.TemporaryDirectory() as tmp:
            glb = Path(tmp) / "x.glb"
            glb.write_bytes(b"deliverable")
            aj = Path(tmp) / "asset.json"
            doc = {"asset": "x", "status": "PASS_WITH_LIMITS",
                   "files": {"blend": None, "glb": str(glb).replace(os.sep, "/"), "glb_mb": 0.0},
                   "known_limits": ["腋下撕"], "checks": {"deform_probe": {"over_total": 7}}}
            aj.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            r = subprocess.run([PY, str(HERE / "tools/asset/manifest.py"), "--asset", "x",
                                "--stamp-sha", "--out", str(aj)],
                               capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            after = json.loads(aj.read_text(encoding="utf-8"))
            self.assertEqual(after["status"], "PASS_WITH_LIMITS")
            self.assertEqual(after["known_limits"], ["腋下撕"])
            self.assertEqual(after["checks"], {"deform_probe": {"over_total": 7}})
            self.assertEqual(after["files"]["glb_sha"], sha_of(glb))
            self.assertEqual(after["files"]["sha_src"], "stamped")   # 事后补写 ≠ 冻结时写的
            self.assertTrue(after["files"]["sha_stamped"])


class RefMetadataSurgical(unittest.TestCase):
    """`--ref-view`/`--ref-art` 是「只登记 refs」入口，必须外科式写。

    2026-12-01 实测：单跑 `--ref-view` 会继续走整份 doc 组装，`bind: ok→-`、
    `files.blend/glb` 指针变 null、`geometry/rig/checks` 整段消失。这里把
    「非 refs 段逐字保留」和「混用重建参数/裸重建必须拒绝」钉成回归网。
    """

    def _doc(self):
        return {
            "asset": "t",
            "status": "PASS_WITH_LIMITS",
            "generated": "2026-12-01T00:00:00+08:00",
            "files": {"blend": "t/x.blend", "glb": "t/x.glb",
                      "glb_sha": "0" * 64, "sha_src": "freeze"},
            "bind": "ok",
            "geometry": {"triangles": 35000},
            "rig": {"joints": 60},
            "checks": {"glb_gate": {"verdict": "PASS"},
                       "deform_probe": {"over_total": 7}},
            "known_limits": ["腋下撕"],
            "refs": {"character_art": "旧立绘.png",
                     "outfits": {"常服": {"views": {"front": "f.png"}}}},
        }

    def _run(self, aj, *args):
        return subprocess.run([PY, str(HERE / "tools/asset/manifest.py"), "--asset", "t", *args,
                               "--out", str(aj)],
                              capture_output=True, text=True, encoding="utf-8")

    def _non_refs(self, d):
        return {k: v for k, v in d.items() if k != "refs"}

    def test_ref_view_only_changes_refs(self):
        with tempfile.TemporaryDirectory() as tmp:
            aj = Path(tmp) / "asset.json"
            base = self._doc()
            aj.write_bytes(json.dumps(base, ensure_ascii=False, indent=2)
                           .replace("\n", "\r\n").encode("utf-8"))   # 存量 Windows 件
            r = self._run(aj, "--ref-view", "居家服.tpose=和服/参考图/views/tpose.png",
                          "--ref-view", "居家服.sheet=和服/参考图/views/sheet.png")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            blob = aj.read_bytes()
            self.assertIn(b"\r\n", blob)                        # 行尾未被洗成 LF
            after = json.loads(blob.decode("utf-8"))
            self.assertEqual(self._non_refs(after), self._non_refs(base))
            self.assertEqual(after["refs"]["character_art"], "旧立绘.png")
            self.assertEqual(after["refs"]["outfits"]["常服"]["views"]["front"], "f.png")
            self.assertEqual(after["refs"]["outfits"]["居家服"]["views"]["tpose"],
                             "和服/参考图/views/tpose.png")
            self.assertEqual(after["refs"]["outfits"]["居家服"]["views"]["sheet"],
                             "和服/参考图/views/sheet.png")
            self.assertEqual(after["bind"], "ok")
            self.assertEqual(after["files"]["blend"], "t/x.blend")

    def test_ref_art_only_changes_character_art(self):
        with tempfile.TemporaryDirectory() as tmp:
            aj = Path(tmp) / "asset.json"
            base = self._doc()
            aj.write_text(json.dumps(base, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            r = self._run(aj, "--ref-art", "和服/参考图/新立绘.png")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            after = json.loads(aj.read_text(encoding="utf-8"))
            self.assertEqual(self._non_refs(after), self._non_refs(base))
            self.assertEqual(after["refs"]["character_art"], "和服/参考图/新立绘.png")
            self.assertEqual(after["refs"]["outfits"], base["refs"]["outfits"])

    def test_ref_flags_reject_rebuild_args_and_keep_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            aj = Path(tmp) / "asset.json"
            aj.write_text(json.dumps(self._doc(), ensure_ascii=False, indent=2) + "\n",
                          encoding="utf-8")
            before = aj.read_bytes()
            r = self._run(aj, "--ref-view", "常服.back=b.png", "--glb", "x.glb")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("不能和重建参数同用", r.stdout + r.stderr)
            self.assertEqual(aj.read_bytes(), before)          # 拒绝前不许动盘上文件

    def test_bare_rebuild_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            aj = Path(tmp) / "asset.json"
            aj.write_text(json.dumps(self._doc(), ensure_ascii=False, indent=2) + "\n",
                          encoding="utf-8")
            before = aj.read_bytes()
            r = self._run(aj)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("拒绝重建", r.stdout + r.stderr)
            self.assertEqual(aj.read_bytes(), before)

    def test_ref_view_requires_existing_asset(self):
        with tempfile.TemporaryDirectory() as tmp:
            aj = Path(tmp) / "asset.json"
            r = self._run(aj, "--ref-view", "常服.back=b.png")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("需要已有 asset.json", r.stdout + r.stderr)
            self.assertFalse(aj.exists())


class OverlayOutfitRef(unittest.TestCase):
    """多服饰 overlay：--outfit 取 refs.outfits.<服装>.character_art，不碰顶层主服装槽。"""

    def test_outfit_ref_resolution(self):
        import run
        with tempfile.TemporaryDirectory() as tmp:
            ad = Path(tmp) / "资产"
            (ad / "校服").mkdir(parents=True)
            (ad / "居家服").mkdir()
            (ad / "校服" / "art.png").write_bytes(b"x")
            (ad / "居家服" / "art.png").write_bytes(b"x")
            refs = {"character_art": "校服/art.png",
                    "outfits": {"居家服": {"character_art": "居家服/art.png"}}}
            self.assertEqual(Path(run._overlay_ref(ad, refs, "", "居家服")).resolve(),
                             (ad / "居家服" / "art.png").resolve())
            self.assertEqual(Path(run._overlay_ref(ad, refs)).resolve(),
                             (ad / "校服" / "art.png").resolve())
            self.assertEqual(run._overlay_ref(ad, refs, "", "不存在"), "")
            # 显式 --ref 永远优先
            self.assertEqual(Path(run._overlay_ref(ad, refs, "居家服/art.png", "不存在")).resolve(),
                             (Path(run.ROOT) / "居家服/art.png").resolve())


class MultiOutfitDelivery(unittest.TestCase):
    """多服饰交付 schema（docs/715 §四①）：顶层 files 是主服装兼容指针，
    `files.outfits.<服装>` 存旁套交付 + 读数；版本链按 (服装, stem) 判定。"""

    def _touch(self, root, rel, data=b"x"):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return p

    def _run_manifest(self, aj, *args):
        return subprocess.run([PY, str(HERE / "tools/asset/manifest.py"), "--asset", "角色", *args,
                               "--out", str(aj)],
                              capture_output=True, text=True, encoding="utf-8")

    def _base_doc(self):
        return {
            "asset": "角色",
            "kind": "character",
            "status": "PASS_WITH_LIMITS",
            "generated": "2026-12-01T00:00:00+08:00",
            "files": {
                "blend": "角色/绑定成品/私服_v1.blend",
                "glb": "角色/绑定成品/私服_v1.glb",
                "blend_sha": "a" * 64, "glb_sha": "b" * 64, "sha_src": "freeze",
                "gen_outfit": "私服", "gen_version": "v1",
                "outfits": {
                    "校服": {
                        "blend": "角色/校服/绑定成品/校服_v0.blend",
                        "glb": "角色/校服/绑定成品/校服_v0.glb",
                        "bind": "ok", "status": "PASS_WITH_LIMITS",
                        "checks": {"deform_probe": {"over_total": 5}},
                        "known_limits": ["旧校服限制"],
                        "geometry": {"triangles": 123},
                        "rig": {"joints": 60},
                        "gen_outfit": "校服", "gen_version": "v0",
                    },
                },
            },
            "bind": "ok",
            "known_limits": ["主服限制"],
            "checks": {"deform_probe": {"over_total": 7}},
            "geometry": {"triangles": 35000},
            "rig": {"joints": 60},
        }

    def test_outfit_delivery_does_not_touch_primary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            aj = root / "asset.json"
            base = self._base_doc()
            aj.write_text(json.dumps(base, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            blend = self._touch(root, "角色/校服/绑定成品/校服_v1.blend")
            glb = self._touch(root, "角色/校服/绑定成品/校服_v1.glb")
            r = self._run_manifest(aj, "--outfit", "校服",
                                   "--blend", str(blend).replace("\\", "/"),
                                   "--glb", str(glb).replace("\\", "/"),
                                   "--bind", "ok", "--note", "新校服限制")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            after = json.loads(aj.read_text(encoding="utf-8"))
            # 顶层主服装指针/读数/限制一字不动
            for k in ("blend", "glb", "blend_sha", "glb_sha", "gen_outfit", "gen_version"):
                self.assertEqual(after["files"][k], base["files"][k], k)
            self.assertEqual(after["checks"], base["checks"])
            self.assertEqual(after["known_limits"], base["known_limits"])
            self.assertEqual(after["bind"], base["bind"])
            # primary_outfit 从既有 gen_outfit 推断；旁套块写完整字段
            self.assertEqual(after["files"]["primary_outfit"], "私服")
            blk = after["files"]["outfits"]["校服"]
            self.assertEqual(blk["glb"], str(glb).replace("\\", "/"))
            self.assertEqual(blk["known_limits"], ["新校服限制"])
            # 只补文件不重跑读数：旧 checks/geometry/rig 必须存活，块状态不被 PASS 洗掉
            self.assertEqual(blk["checks"], {"deform_probe": {"over_total": 5}})
            self.assertEqual(blk["geometry"], {"triangles": 123})
            self.assertEqual(blk["rig"], {"joints": 60})
            self.assertEqual(blk["status"], "PASS_WITH_LIMITS")
            self.assertEqual(after["status"], "PASS_WITH_LIMITS")   # 全资产取最坏

            # 再跑一次不带 --note：旁套 known_limits 仍不能被洗掉
            r2 = self._run_manifest(aj, "--outfit", "校服",
                                    "--blend", str(blend).replace("\\", "/"),
                                    "--glb", str(glb).replace("\\", "/"),
                                    "--bind", "ok")
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
            after2 = json.loads(aj.read_text(encoding="utf-8"))
            self.assertEqual(after2["files"]["outfits"]["校服"]["known_limits"], ["新校服限制"])

    def test_primary_outfit_metadata_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            aj = Path(tmp) / "asset.json"
            base = self._base_doc()
            aj.write_text(json.dumps(base, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            r = self._run_manifest(aj, "--primary-outfit", "私服")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            after = json.loads(aj.read_text(encoding="utf-8"))
            self.assertEqual(after["files"]["primary_outfit"], "私服")
            # 除新增的 primary_outfit 外，files 与其它段逐字保留
            self.assertEqual({k: v for k, v in after["files"].items() if k != "primary_outfit"},
                             {k: v for k, v in base["files"].items() if k != "primary_outfit"})
            self.assertEqual({k: v for k, v in after.items() if k != "files"},
                             {k: v for k, v in base.items() if k != "files"})

    def test_stamp_sha_outfit_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            aj = root / "asset.json"
            base = self._base_doc()
            aj.write_text(json.dumps(base, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            b = self._touch(root, "角色/校服/绑定成品/校服_v0.blend", b"blend")
            g = self._touch(root, "角色/校服/绑定成品/校服_v0.glb", b"glb")
            base["files"]["outfits"]["校服"]["blend"] = str(b).replace("\\", "/")
            base["files"]["outfits"]["校服"]["glb"] = str(g).replace("\\", "/")
            aj.write_text(json.dumps(base, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            r = self._run_manifest(aj, "--stamp-sha", "--outfit", "校服")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            after = json.loads(aj.read_text(encoding="utf-8"))
            blk = after["files"]["outfits"]["校服"]
            self.assertEqual(blk["glb_sha"], sha_of(g))
            self.assertEqual(blk["blend_sha"], sha_of(b))
            self.assertEqual(blk["sha_src"], "stamped")
            self.assertEqual(after["files"]["glb"], base["files"]["glb"])   # 顶层不动
            self.assertEqual(after["checks"], base["checks"])

    def test_scan_exposes_outfit_files_and_version_chain(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = root / "角色"
            for rel in ("绑定成品/私服_v1.blend", "绑定成品/私服_v1.glb",
                        "校服/绑定成品/校服_v1.blend", "校服/绑定成品/校服_v1.glb"):
                self._touch(a, rel)
            doc = {
                "asset": "角色", "status": "PASS_WITH_LIMITS",
                "generated": "2026-12-01T00:00:00+08:00",
                "files": {
                    "blend": "角色/绑定成品/私服_v1.blend",
                    "glb": "角色/绑定成品/私服_v1.glb",
                    "primary_outfit": "私服",
                    "outfits": {"校服": {
                        "blend": "角色/校服/绑定成品/校服_v1.blend",
                        "glb": "角色/校服/绑定成品/校服_v1.glb",
                        "status": "PASS", "known_limits": []}},
                },
                "known_limits": ["主服限制"],
                "refs": {"outfits": {"私服": {}, "校服": {}}},
            }
            (a / "asset.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            rec = status_scan.scan_asset(root, a)
            self.assertTrue(rec["files"]["glb"]["exists"])
            self.assertTrue(rec["outfit_files"]["校服"]["glb"]["exists"])
            self.assertEqual(rec["outfit_limits_n"], {"校服": 0})
            by = {(v.get("outfit"), v["name"]): v for v in rec["versions"]}
            self.assertTrue(by[("私服", "私服_v1")]["referenced"])
            self.assertTrue(by[("校服", "校服_v1")]["referenced"])
            dims = {o["name"]: o for o in rec["outfits"]}
            self.assertTrue(dims["私服"]["delivered"])
            self.assertTrue(dims["校服"]["delivered"])

    def test_overlay_prefers_primary_outfit_ref(self):
        import run
        with tempfile.TemporaryDirectory() as tmp:
            ad = Path(tmp) / "角色"
            for rel in ("校服/art.png", "私服/art.png"):
                self._touch(ad, rel)
            refs = {"character_art": "校服/art.png",
                    "outfits": {"私服": {"character_art": "私服/art.png"}}}
            self.assertEqual(Path(run._overlay_ref(ad, refs, "", primary_outfit="私服")).resolve(),
                             (ad / "私服" / "art.png").resolve())
            self.assertEqual(Path(run._overlay_ref(ad, refs, "", primary_outfit="校服")).resolve(),
                             (ad / "校服" / "art.png").resolve())
            self.assertEqual(Path(run._overlay_ref(ad, refs)).resolve(),
                             (ad / "校服" / "art.png").resolve())


class VariantReadoutNaming(unittest.TestCase):
    """多服饰同名生成件：跨源读数文件名必须可区分，否则后扫的覆盖先扫的（docs/714）。"""

    def test_duplicate_stems_and_namespacing(self):
        rec = {"model_dirs": [
            {"dir": "角色/生成源（tripo3d-p2）", "objs": ["智能网格/v1/x.obj"]},
            {"dir": "角色/居家服/生成源（tripo3d-p2）", "objs": ["智能网格/v1/x.obj"]},
            {"dir": "角色/居家服/生成源（tripo3d-p2）", "objs": ["智能网格/v1/y.obj"]},
        ]}
        self.assertEqual(rigcheck_util.duplicate_variant_stems(rec), {"x"})
        self.assertEqual(rigcheck_util.variant_readout_stem(
            "角色/居家服/生成源（tripo3d-p2）", "智能网格/v1/x.obj", True),
            "角色__居家服__生成源（tripo3d-p2）__x")
        self.assertEqual(rigcheck_util.variant_readout_stem(
            "角色/居家服/生成源（tripo3d-p2）", "智能网格/v1/y.obj", False), "y")

    def test_same_source_subdir_duplicates_are_distinct(self):
        """docs/715 B4：同一生成源里 v1/x.obj、v2/x.obj 同名，仅源前缀不够，必须带子目录。"""
        rec = {"model_dirs": [
            {"dir": "角色/生成源（tripo3d-p2）", "objs": ["v1/x.obj", "v2/x.obj"]},
        ]}
        dups, inner = rigcheck_util.duplicate_variant_scope(rec)
        self.assertEqual(dups, {"x"})
        self.assertEqual(inner, {"角色/生成源（tripo3d-p2）": {"x"}})
        a = rigcheck_util.variant_readout_stem(
            "角色/生成源（tripo3d-p2）", "v1/x.obj", True, True)
        b = rigcheck_util.variant_readout_stem(
            "角色/生成源（tripo3d-p2）", "v2/x.obj", True, True)
        self.assertEqual(a, "角色__生成源（tripo3d-p2）__v1__x")
        self.assertEqual(b, "角色__生成源（tripo3d-p2）__v2__x")
        self.assertNotEqual(a, b)

    def test_scan_writes_both_sources_and_both_diffs(self):
        """真跑 scan_asset：两套源各 a/b 两版 → 4 份 parts + 2 份 Δ，互不覆盖。"""
        obj = "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dirs = ("角色/生成源（tripo3d-p2）", "角色/居家服/生成源（tripo3d-p2）")
            for d in dirs:
                for v, n in (("v1", "a"), ("v2", "b")):
                    p = root / d / v
                    p.mkdir(parents=True)
                    (p / f"{n}.obj").write_text(obj, encoding="utf-8")
            rec = {"dir": "角色", "files": {}, "model_dirs": [
                {"dir": d, "objs": ["v1/a.obj", "v2/b.obj"], "glbs": []} for d in dirs]}
            from variant import variant_scan
            r = variant_scan.scan_asset(root, rec, force=True, no_diff=False)
            self.assertEqual((r["parts"], r["diffs"]), (4, 2))
            pdir = root / "_rigcheck" / "reports" / "part" / "角色"
            names = sorted(p.name for p in pdir.iterdir())
            parts = [n for n in names if n.endswith("_parts.json")]
            diffs = [n for n in names if n.startswith("_diff_")]
            self.assertEqual(len(parts), 4)          # 两套源各两版都落盘
            self.assertEqual(len(diffs), 2)          # 同名 a/b 的 Δ 不再互相覆盖
            self.assertTrue(any("居家服" in n for n in diffs))
            self.assertTrue(any("居家服" in n for n in parts))
            self.assertFalse(any(n in ("a_parts.json", "b_parts.json") for n in names))   # 重名件不许裸名落盘

    def test_scan_writes_same_source_subdir_versions_without_overwrite(self):
        """docs/715 B4：同一生成源 v1/x.obj 与 v2/x.obj 真跑 scan_asset，两份读数都要留。"""
        obj = "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            md = "角色/生成源（tripo3d-p2）"
            for v in ("v1", "v2"):
                p = root / md / v
                p.mkdir(parents=True)
                (p / "x.obj").write_text(obj, encoding="utf-8")
            rec = {"dir": "角色", "files": {}, "model_dirs": [
                {"dir": md, "objs": ["v1/x.obj", "v2/x.obj"], "glbs": []}]}
            from variant import variant_scan
            r = variant_scan.scan_asset(root, rec, force=True, no_diff=False)
            self.assertEqual((r["parts"], r["diffs"]), (2, 1))
            pdir = root / "_rigcheck" / "reports" / "part" / "角色"
            parts = sorted(p.name for p in pdir.glob("*_parts.json"))
            self.assertEqual(len(parts), 2)
            self.assertTrue(all("v1__x" in n or "v2__x" in n for n in parts), parts)


class ArtPrecedence(unittest.TestCase):
    """多服饰：顶层 refs.character_art 是主服装指针；outfits 只登记旁套时不许反客为主（docs/715）。"""

    def test_top_level_beats_second_outfit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = root / "角色"
            for rel in ("校服/参考图/原始立绘/main.png", "居家服/参考图/原始立绘/home.png"):
                p = a / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b"x")
            aj = {"refs": {"character_art": "校服/参考图/原始立绘/main.png",
                           "outfits": {"居家服": {"character_art": "居家服/参考图/原始立绘/home.png"}}}}
            (a / "asset.json").write_text(json.dumps(aj, ensure_ascii=False), encoding="utf-8")
            rec = status_scan.scan_asset(root, a)
            s0 = next(r for r in rec["renders"] if r.get("role") == "design_basis")
            self.assertTrue(s0["path"].endswith("校服/参考图/原始立绘/main.png"), s0)
            from tools.viewer import viewer_serve
            old = viewer_serve.ROOT
            try:
                viewer_serve.ROOT = str(root)
                url, reg = viewer_serve._art_for("角色", aj)
            finally:
                viewer_serve.ROOT = old
            self.assertTrue(reg)
            from urllib.parse import unquote
            self.assertTrue(unquote(url).endswith("校服/参考图/原始立绘/main.png"), url)


class RefImgOutfitCrosstalk(unittest.TestCase):
    """主服装在顶层、旁套在 outfits 时，主服装的图不许以 outfit=None 漏进旁套 tab（docs/716）。"""

    def _fixture(self, root):
        a = root / "角色"
        files = ("校服/参考图/原始立绘/main.png",
                 "校服/参考图/views/朝武芳乃_立绘姿势_正面.png",
                 "私服/参考图/原始立绘/private.png",
                 "私服/参考图/views/front.png",
                 "和服/参考图/views/back.png")     # 未登记服装：也得有归属，不许漏
        for rel in files:
            p = a / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"x")
        aj = {"refs": {"character_art": "校服/参考图/原始立绘/main.png",
                       "outfits": {"私服": {
                           "character_art": "私服/参考图/原始立绘/private.png",
                           "views": {"front": "私服/参考图/views/front.png"}}}}}
        (a / "asset.json").write_text(json.dumps(aj, ensure_ascii=False), encoding="utf-8")
        return a, aj

    def test_main_outfit_is_implicit_tab_and_guesses_are_attributed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a, aj = self._fixture(root)
            from tools.viewer import viewer_serve
            old = viewer_serve.ROOT
            try:
                viewer_serve.ROOT = str(root)
                g = viewer_serve._refimgs("角色")
            finally:
                viewer_serve.ROOT = old
            self.assertEqual(set(g["auth"]), {"校服", "私服"})
            self.assertEqual(g["primary"], "校服")
            # 校服目录里的推测图归属校服；未登记的「和服」目录也必须归属，不能是 None
            for role, items in g["guess"].items():
                for it in items:
                    self.assertTrue(it.get("outfit"), f"{role} 推测图无服装归属: {it}")
            by_rel = {it["rel"]: it["outfit"] for role, items in g["guess"].items() for it in items}
            self.assertEqual(by_rel.get("角色/校服/参考图/views/朝武芳乃_立绘姿势_正面.png"), "校服")
            self.assertEqual(by_rel.get("角色/和服/参考图/views/back.png"), "和服")
            # status 的服装选择器同样要能选到主服装（否则 UI 没有入口切到校服）
            rec = status_scan.scan_asset(root, a)
            self.assertEqual([o["name"] for o in rec["outfits"]], ["校服", "私服"])

    def test_registered_main_outfit_still_first(self):
        """主服装后来也登记进 refs.outfits：页头顺序仍应主服装第一（docs/716）。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a, aj = self._fixture(root)
            aj["refs"]["outfits"]["校服"] = {
                "character_art": "校服/参考图/原始立绘/main.png",
                "views": {"front": "校服/参考图/views/朝武芳乃_立绘姿势_正面.png"}}
            (a / "asset.json").write_text(json.dumps(aj, ensure_ascii=False), encoding="utf-8")
            rec = status_scan.scan_asset(root, a)
            self.assertEqual([o["name"] for o in rec["outfits"]], ["校服", "私服"])
            from tools.viewer import viewer_serve
            old = viewer_serve.ROOT
            try:
                viewer_serve.ROOT = str(root)
                g = viewer_serve._refimgs("角色")
            finally:
                viewer_serve.ROOT = old
            self.assertEqual(list(g["auth"]), ["校服", "私服"])
            self.assertEqual(g["primary"], "校服")


class BackfillOver(unittest.TestCase):
    def test_backfill_writes_peak_and_keeps_style(self):
        with tempfile.TemporaryDirectory() as tmp:
            pr = Path(tmp) / "probe.json"
            pr.write_text(json.dumps(fresh_probe_round(), ensure_ascii=False), encoding="utf-8")
            aj = Path(tmp) / "asset.json"
            dp = {"armature": "T_Rig", "gate_mm": 9.01, "height_m": 1.001, "poses_run": 3,
                  "failed_poses": 3, "worst": fresh_probe_round()["worst"][:5]}
            raw = json.dumps({"asset": "t", "checks": {"deform_probe": dp}},
                             ensure_ascii=False, indent=2)
            aj.write_bytes(raw.replace("\n", "\r\n").encode("utf-8"))     # CRLF 件（Windows 存量常态）
            r = subprocess.run([PY, str(HERE / "tools/asset/manifest.py"), "--asset", "t",
                                "--probe", str(pr), "--backfill-over", "--out", str(aj)],
                               capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            blob = aj.read_bytes()
            self.assertIn(b"\r\n", blob)               # 行尾没被改成 LF
            d = json.loads(blob.decode("utf-8"))["checks"]["deform_probe"]
            self.assertEqual(d["over_total"], 900 + 594 + 12)
            self.assertEqual(d["peak_mm"], 139.31)     # 峰值 = 全量最大，不是 worst[0]
            self.assertEqual(d["peak_bone"], "DEF-upper_arm.L")
            self.assertEqual(d["over_src_probe"], "probe.json")

    def test_backfill_rejects_other_round(self):
        """worst[:3] 指纹不符 = 不是同一轮探针 → 拒绝混写（181 定的规矩）。"""
        with tempfile.TemporaryDirectory() as tmp:
            pr = Path(tmp) / "probe.json"
            pr.write_text(json.dumps(fresh_probe_round(), ensure_ascii=False), encoding="utf-8")
            aj = Path(tmp) / "asset.json"
            dp = {"armature": "T_Rig", "gate_mm": 9.01, "height_m": 1.001, "poses_run": 3,
                  "worst": [{"bone": "DEF-other", "max_mm": 500.0, "gt_edge": 900}]}
            aj.write_text(json.dumps({"checks": {"deform_probe": dp}}, ensure_ascii=False), encoding="utf-8")
            r = subprocess.run([PY, str(HERE / "tools/asset/manifest.py"), "--asset", "t",
                                "--probe", str(pr), "--backfill-over", "--out", str(aj)],
                               capture_output=True, text=True, encoding="utf-8")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("worst[:3]", r.stdout + r.stderr)


class BackfillVerdict(unittest.TestCase):
    """新口径判词的外科补写（2026-12-06）：只加四格，不动 failed_poses 历史口径。"""

    def _run(self, mutate_rows=None):
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        probe = fresh_probe_round()
        for r in probe["all_poses"]:
            r.setdefault("p99_mm", 3.0)
            r.setdefault("max_mm", 10.0)
        if mutate_rows:
            mutate_rows(probe["all_poses"])
        pr = Path(tmp) / "probe.json"
        pr.write_text(json.dumps(probe, ensure_ascii=False), encoding="utf-8")
        aj = Path(tmp) / "asset.json"
        dp = {"armature": "T_Rig", "gate_mm": 9.01, "height_m": 1.001, "poses_run": 3,
              "failed_poses": 3, "worst": probe["worst"][:5]}
        aj.write_text(json.dumps({"asset": "t", "checks": {"deform_probe": dp}},
                                 ensure_ascii=False, indent=2), encoding="utf-8")
        r = subprocess.run([PY, str(HERE / "tools/asset/manifest.py"), "--asset", "t",
                            "--probe", str(pr), "--backfill-verdict", "--out", str(aj)],
                           capture_output=True, text=True, encoding="utf-8")
        return r, aj

    def test_writes_verdict_and_keeps_legacy_count(self):
        r, aj = self._run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        d = json.loads(aj.read_text(encoding="utf-8"))["checks"]["deform_probe"]
        self.assertEqual(d["failed_poses"], 3)              # 旧口径原样保留
        self.assertEqual(d["failed_poses_spike"], 3)        # max 30/64/139 全 > 2×9.01
        self.assertEqual(d["failed_poses_p99"], 0)
        self.assertEqual(d["verdict_failed_poses"], 3)
        self.assertIn("p99", d["verdict_caliber"])
        self.assertEqual(d["verdict_src_probe"], "probe.json")

    def test_p99_tail_counted_separately_from_spike(self):
        def bump(rows):
            rows[2]["p99_mm"] = 12.0          # 只有尾线过门，max 30 也过 2×门
        r, aj = self._run(bump)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        d = json.loads(aj.read_text(encoding="utf-8"))["checks"]["deform_probe"]
        self.assertEqual(d["failed_poses_p99"], 1)
        self.assertEqual(d["verdict_failed_poses"], 3)


def _mk_tree(tmp, *, frozen=None, manifest_hash=None, sha_src=None, touched_hours=6):
    """造一个最小资产树，返回 (root, asset_dir)；probe 读数按需要现编。"""
    root = Path(tmp)
    adir = root / "测试-角色"
    (adir / "绑定成品").mkdir(parents=True, exist_ok=True)
    glb = adir / "绑定成品" / "x.glb"
    glb.write_bytes(b"current-bytes")
    now = datetime.now(timezone.utc).astimezone()
    os.utime(glb, (now.timestamp(), now.timestamp()))
    files = {"blend": None, "glb": f"测试-角色/绑定成品/x.glb", "glb_mb": 0.0}
    if frozen:
        files["glb_sha"] = frozen
        files["sha_src"] = sha_src or "freeze"
    dp = {"armature": "T_Rig", "poses_run": 3, "failed_poses": 3,
          "over_total": 1506, "peak_mm": 139.31, "peak_bone": "DEF-upper_arm.L",
          "gate_mm": 9.01, "height_m": 1.001,
          "worst": [{"bone": "DEF-spine", "max_mm": 64.87, "gt_edge": 900}]}
    (adir / "asset.json").write_text(json.dumps({
        "asset": "test_x", "status": "PASS_WITH_LIMITS",
        "generated": (now - timedelta(hours=touched_hours)).isoformat(timespec="seconds"),
        "files": files, "checks": {"deform_probe": dp}, "geometry": {"triangles": 4000},
        "rig": {"joints": 60}, "known_limits": ["脊柱撕裂"],
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    man = root / "_rigcheck" / "reports" / "backup_manifest.sha256"
    man.parent.mkdir(parents=True, exist_ok=True)
    if manifest_hash:
        man.write_text(f"{manifest_hash}  测试-角色/绑定成品/x.glb\n", encoding="utf-8")
    else:
        man.write_text("", encoding="utf-8")
    return root, adir


class Staleness(unittest.TestCase):
    def setUp(self):
        status_scan._SHA_MANIFEST = None      # 进程内缓存：不清就会串上一个用例的清单

    def tearDown(self):
        status_scan._SHA_MANIFEST = None

    def test_freeze_sha_beats_doctor_refreshed_manifest(self):
        """核心回归：清单已随新内容重算（doctor 跑过）→ 旧判据给 copy_only 假清白，
        新判据比冻结指纹，仍报 content_changed。"""
        with tempfile.TemporaryDirectory() as tmp:
            live = sha_of(Path(tmp) / "x") if False else None
            root, adir = _mk_tree(tmp, frozen="0" * 64)
            live = sha_of(adir / "绑定成品" / "x.glb")
            rec = status_scan.scan_asset(root, adir, {str(adir / "绑定成品" / "x.glb"): live})
            self.assertEqual(rec["files"]["glb"]["stale"], "content_changed")
            self.assertEqual(rec["files"]["glb"]["stale_baseline"], "freeze")
            codes = [f["code"] for f in rec["flags"]]
            self.assertIn("STALE_FREEZE", codes)

    def test_matching_freeze_sha_is_clean(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, adir = _mk_tree(tmp)
            live = sha_of(adir / "绑定成品" / "x.glb")
            root2, adir2 = _mk_tree(tmp, frozen=live)      # 同一棵树，指纹=现内容
            rec = status_scan.scan_asset(root2, adir2, {str(adir2 / "绑定成品" / "x.glb"): live})
            self.assertEqual(rec["files"]["glb"]["stale"], "copy_only")
            self.assertNotIn("STALE_FREEZE", [f["code"] for f in rec["flags"]])
            self.assertNotIn("STAMPED_BASELINE", [f["code"] for f in rec["flags"]])

    def test_stamped_baseline_is_disclosed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, adir = _mk_tree(tmp)
            live = sha_of(adir / "绑定成品" / "x.glb")
            root2, adir2 = _mk_tree(tmp, frozen=live, sha_src="stamped")
            rec = status_scan.scan_asset(root2, adir2, {str(adir2 / "绑定成品" / "x.glb"): live})
            self.assertEqual(rec["files"]["glb"]["stale"], "copy_only")
            self.assertIn("STAMPED_BASELINE", [f["code"] for f in rec["flags"]])

    def test_no_freeze_sha_falls_back_and_warns(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, adir = _mk_tree(tmp)
            live = sha_of(adir / "绑定成品" / "x.glb")
            root2, adir2 = _mk_tree(tmp, manifest_hash=live)   # 无冻结指纹，只有会被重算的清单
            rec = status_scan.scan_asset(root2, adir2, {str(adir2 / "绑定成品" / "x.glb"): live})
            self.assertEqual(rec["files"]["glb"]["stale"], "copy_only")
            self.assertEqual(rec["files"]["glb"]["stale_baseline"], "manifest")
            self.assertIn("STALE_NO_FROZEN_SHA", [f["code"] for f in rec["flags"]])

    def test_nothing_touched_no_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, adir = _mk_tree(tmp, touched_hours=-1)   # mtime 早于冻结时间
            live = sha_of(adir / "绑定成品" / "x.glb")
            root2, adir2 = _mk_tree(tmp, frozen=live, touched_hours=-1)
            rec = status_scan.scan_asset(root2, adir2, {str(adir2 / "绑定成品" / "x.glb"): live})
            self.assertIsNone(rec["files"]["glb"]["stale"])
            self.assertNotIn("STALE_FREEZE", [f["code"] for f in rec["flags"]])


class LedgerRobustness(unittest.TestCase):
    """台账 JSON 坏一个字节，不该让整条 `run.py table` 连其余生成块一起停摆（2026-12-01 实测）。"""

    def _broken_root(self, tmp):
        root = Path(tmp)
        p = root / "_rigcheck" / "reports" / "critique" / "ledger.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text('{"schema": 1, "rounds": [', encoding="utf-8")     # 截断 = JSONDecodeError
        return root

    def test_load_strict_still_raises_for_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._broken_root(tmp)
            with self.assertRaises(SystemExit):
                critique_log.load(root)                                  # CLI 校验/写路径照旧终止

    def test_load_lenient_returns_error_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = critique_log.load(self._broken_root(tmp), strict=False)
            self.assertIn("_error", doc)
            self.assertEqual(doc["rounds"], [])

    def test_docgen_renderers_degrade_not_crash(self):
        from infrastructure.docs import docgen
        with tempfile.TemporaryDirectory() as tmp:
            root = self._broken_root(tmp)
            for fn in ("_render_critique_rounds", "_render_critique_open", "_render_critique_coverage"):
                out = getattr(docgen, fn)(root, {})                      # 旧版这里 SystemExit
                self.assertIn("锐评台账读不了", out)

    def test_check_reports_cause_not_staleness(self):
        from infrastructure.docs import docgen
        with tempfile.TemporaryDirectory() as tmp:
            root = self._broken_root(tmp)
            (root / "docs" / "critiques").mkdir(parents=True)
            (root / "docs" / "critiques" / "README.md").write_text(
                "<!-- auto:critique-rounds -->\n| 旧表 |\n|---|\n<!-- /auto -->\n", encoding="utf-8")
            probs, _ = docgen.check(root)                                # 旧版整条 check 崩
            self.assertTrue(any("锐评台账 JSON 坏了" in p for p in probs), probs)


class LedgerSummary(unittest.TestCase):
    def _rec(self, dp):
        with tempfile.TemporaryDirectory() as tmp:
            root, adir = _mk_tree(tmp)
            aj = adir / "asset.json"
            doc = json.loads(aj.read_text(encoding="utf-8"))
            doc["checks"]["deform_probe"] = dp
            aj.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
            return status_scan.scan_asset(root, adir, {})

    def test_peak_src_and_over_line_poses(self):
        rec = self._rec({"poses_run": 438, "failed_poses": 268, "over_total": 53281,
                         "peak_mm": 95.35, "peak_bone": "DEF-upper_arm.L",
                         "worst": [{"bone": "DEF-x", "max_mm": 85.98, "gt_edge": 100}]})
        ds = rec["deform_summary"]
        self.assertEqual(ds["peak_src"], "peak")
        self.assertEqual(ds["peak_mm"], 95.35)
        self.assertEqual(ds["worst_mm"], 85.98)          # 另一个数，界面分开显示
        self.assertEqual(ds["over_line_poses"], 268)     # 自说明键名（failed_poses 是坑名）
        self.assertEqual(ds["over"], 53281)
        self.assertNotIn("PEAK_NO_TOTAL", [f["code"] for f in rec["flags"]])

    def test_legacy_reading_degrades_explicitly(self):
        """存量件没补 peak_* / over_total：字段退回子集与 worst[0]，且各发一条黄旗点名补法。"""
        rec = self._rec({"poses_run": 438, "failed_poses": 268,
                         "worst": [{"bone": "DEF-x", "max_mm": 85.98, "gt_edge": 100}]})
        ds = rec["deform_summary"]
        self.assertEqual(ds["peak_src"], "worst0")
        self.assertIsNone(ds["over"])
        self.assertEqual(ds["over_worst5"], 100)
        self.assertEqual(ds["over_src"], "worst5")
        codes = [f["code"] for f in rec["flags"]]
        self.assertIn("PEAK_NO_TOTAL", codes)
        self.assertIn("OVER_NO_TOTAL", codes)


class CritiqueApiView(unittest.TestCase):
    """`/api/critique` 的聚合面（194 控制台锐评台账页的数据源）：只读、可筛、坏 JSON 不崩。"""

    def _root(self, rounds):
        root = Path(tempfile.mkdtemp())
        p = root / "_rigcheck" / "reports" / "critique" / "ledger.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"schema": 1, "rounds": rounds}, ensure_ascii=False), encoding="utf-8")
        self.addCleanup(shutil.rmtree, root, True)
        return root

    def test_view_shape_and_open_flag(self):
        root = self._root([{
            "id": "RT", "date": "2026-12-01", "scope": "s", "agents": "a",
            "declared_categories": ["工具"],
            "findings": [
                {"id": "RT-F1", "category": "工具", "tier": "待复核", "status": "采纳", "claim": "甲"},
                {"id": "RT-F2", "category": "文档", "tier": "已复核", "status": "挂起", "claim": "乙",
                 "plan": "下轮做"},
                {"id": "RT-F3", "category": "结构", "tier": "已复核", "status": "证伪", "claim": "丙",
                 "falsified_by": "读数", "evidence": ["docs/194-ledger_peak_freeze_sha_2026-12-01.md"]},
            ]}])
        v = critique_log.api_view(root)
        self.assertIsNone(v["error"])
        self.assertTrue(v["sha12"])
        self.assertEqual(v["stats"], {"rounds": 1, "findings": 3, "open": 2,
                                      "per_tier": {"已复核": 2, "待复核": 1, "线索": 0},
                                      "per_status": {"采纳": 1, "拒绝": 0, "证伪": 1, "挂起": 1}})
        by = {f["id"]: f for f in v["findings"]}
        self.assertTrue(by["RT-F1"]["open"] and by["RT-F2"]["open"])
        self.assertFalse(by["RT-F3"]["open"])          # 证伪是终态，不欠账
        self.assertEqual([c["category"] for c in v["coverage"]], critique_log.TAXONOMY)
        cov = {c["category"]: c for c in v["coverage"]}
        self.assertEqual((cov["工具"]["n"], cov["工具"]["open"]), (1, 1))
        self.assertEqual((cov["结构"]["n"], cov["结构"]["open"]), (1, 0))
        self.assertEqual(v["rounds"][0]["n_open"], 2)
        # 与界面筛选同判据：is_open 是「未结清」的唯一真源
        for f in v["findings"]:
            self.assertEqual(f["open"], critique_log.is_open(f))

    def test_view_survives_broken_ledger(self):
        """坏 JSON → error 字段 + 空表，不 SystemExit（页面要能明说而不是打崩请求）。"""
        root = self._root([])
        (root / "_rigcheck" / "reports" / "critique" / "ledger.json").write_text(
            '{"rounds": [', encoding="utf-8")
        v = critique_log.api_view(root)
        self.assertTrue(v["error"])
        self.assertEqual(v["findings"], [])
        self.assertEqual(v["coverage"], [])

    def test_view_missing_ledger_is_not_an_error_crash(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        # 账本按单源落在工具仓（docs/753）：假树要自带 `_rigcheck/reports` 才算独立仓根，
        # 否则 effective_tool_root 会回落到真工具仓、读到真账本。
        (root / "_rigcheck" / "reports").mkdir(parents=True)
        v = critique_log.api_view(root)
        self.assertFalse(v["exists"])
        self.assertEqual(v["stats"], {"rounds": 0, "findings": 0, "open": 0,
                                      "per_tier": {"已复核": 0, "待复核": 0, "线索": 0},
                                      "per_status": {"采纳": 0, "拒绝": 0, "证伪": 0, "挂起": 0}})

    def test_assets_explicit_beats_inferred_and_flags_source(self):
        """R23-F7：显式 --assets 优先；缺省才从证据路径反解，且读侧必须标源。"""
        root = self._root([{
            "id": "RT", "date": "2026-12-01", "scope": "s", "declared_categories": ["工具"],
            "findings": [
                {"id": "RT-F1", "category": "工具", "tier": "已复核", "status": "挂起",
                 "claim": "显式归属", "assets": ["显式资产"]},
                {"id": "RT-F2", "category": "工具", "tier": "已复核", "status": "挂起",
                 "claim": "推断归属", "evidence": ["推断资产/a.py"]},
                {"id": "RT-F3", "category": "工具", "tier": "已复核", "status": "挂起",
                 "claim": "无归属"},
            ]}])
        for d in ("显式资产", "推断资产"):
            (root / d).mkdir()
            (root / d / "asset.json").write_text("{}", encoding="utf-8")
        v = critique_log.api_view(root)
        by = {f["id"]: f for f in v["findings"]}
        self.assertEqual(by["RT-F1"]["assets"], ["显式资产"])
        self.assertEqual(by["RT-F1"]["assets_source"], "explicit")
        self.assertEqual(by["RT-F2"]["assets"], ["推断资产"])
        self.assertEqual(by["RT-F2"]["assets_source"], "inferred")
        self.assertEqual(by["RT-F3"]["assets"], [])
        self.assertEqual(v["with_explicit_assets"], 1)

    def test_rounds_sorted_by_date_not_id_string(self):
        """R23-F8：裸 R14（11-30）必须排在 R14-2026-12-01-…（12-01）之前。"""
        root = self._root([
            {"id": "R14-2026-12-01-viewer", "date": "2026-12-01", "scope": "s",
             "declared_categories": ["工具"], "findings": []},
            {"id": "R14", "date": "2026-11-30", "scope": "s",
             "declared_categories": ["工具"], "findings": []},
            {"id": "R2-2026-11-29-x", "date": "2026-11-29", "scope": "s",
             "declared_categories": ["工具"], "findings": []},
        ])
        v = critique_log.api_view(root)
        self.assertEqual([r["date"] for r in v["rounds"]],
                         ["2026-11-29", "2026-11-30", "2026-12-01"])
        self.assertEqual(v["rounds"][1]["id"], "R14")

    def test_round_id_collisions_exposed(self):
        root = self._root([
            {"id": "R14", "date": "2026-11-30", "scope": "s",
             "declared_categories": ["工具"], "findings": []},
            {"id": "R14-2026-12-01-viewer", "date": "2026-12-01", "scope": "s",
             "declared_categories": ["工具"], "findings": []},
            {"id": "R15-x", "date": "2026-12-01", "scope": "s",
             "declared_categories": ["工具"], "findings": []},
        ])
        v = critique_log.api_view(root)
        self.assertEqual(len(v["round_id_collisions"]), 1)
        g = v["round_id_collisions"][0]
        self.assertEqual(g["prefix"], "R14")
        self.assertEqual({x["id"] for x in g["ids"]}, {"R14", "R14-2026-12-01-viewer"})

    def test_check_warns_prefix_collision_and_bare_finding_ids(self):
        """前缀冲突只告警不判红（存量历史事实）；新轮次由 add_round 拦截。"""
        root = self._root([
            {"id": "R14", "date": "2026-11-30", "scope": "a", "declared_categories": ["工具"],
             "findings": [{"id": "R14-F1", "category": "工具", "tier": "待复核",
                           "status": "拒绝", "claim": "x"}]},
            {"id": "R14-2026-12-01-viewer", "date": "2026-12-01", "scope": "b",
             "declared_categories": ["工具"], "findings": []},
            {"id": "R16", "date": "2026-11-30", "scope": "c", "declared_categories": ["工具"],
             "findings": [{"id": "F1", "category": "工具", "tier": "待复核",
                           "status": "拒绝", "claim": "y"}]},
            {"id": "R17-x", "date": "2026-11-30", "scope": "d", "declared_categories": ["工具"],
             "findings": []},
        ])
        probs, infos = critique_log.check(root)
        self.assertEqual(probs, [])
        self.assertTrue(any("R14" in i and "命中 2 轮" in i for i in infos), infos)
        self.assertTrue(any("R16" in i and "未带 `R16-F<n>`" in i for i in infos), infos)


class CritiqueWriteGuards(unittest.TestCase):
    """写侧护栏：CLI 广告的 --assets 不能静默丢；新轮次不许再落同前缀裸 id（R23-F7/F8）。"""

    def _root(self, rounds):
        root = Path(tempfile.mkdtemp())
        p = root / "_rigcheck" / "reports" / "critique" / "ledger.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"schema": 2, "rounds": rounds}, ensure_ascii=False),
                     encoding="utf-8")
        self.addCleanup(shutil.rmtree, root, True)
        return root

    def test_add_finding_persists_explicit_assets(self):
        root = self._root([{"id": "R99-x", "date": "2026-12-02", "scope": "s",
                            "declared_categories": ["工具"], "findings": []}])
        (root / "docs").mkdir()
        (root / "docs" / "e.md").write_text("x", encoding="utf-8")
        critique_log.add_finding(root, round_id="R99-x", fid="R99-F1", category="工具",
                                 tier="已复核", claim="c", status="挂起",
                                 evidence="docs/e.md", assets="甲资产, 乙资产")
        f = critique_log.load(root)["rounds"][0]["findings"][0]
        self.assertEqual(f["assets"], ["甲资产", "乙资产"])

    def test_add_round_rejects_reused_prefix(self):
        root = self._root([{"id": "R9", "date": "2026-11-29", "scope": "s",
                            "declared_categories": ["工具"], "findings": []}])
        with self.assertRaises(SystemExit) as cm:
            critique_log.add_round(root, "R9-2026-12-02-new", "2026-12-02", "n",
                                   "", "工具")
        self.assertIn("R9", str(cm.exception))
        # 唯一前缀照常放行
        critique_log.add_round(root, "R99-2026-12-02-new", "2026-12-02", "n", "", "工具")
        self.assertEqual([r["id"] for r in critique_log.load(root)["rounds"]],
                         ["R9", "R99-2026-12-02-new"])


class CritiqueSetStatus(unittest.TestCase):
    """`--set-status` 是挂起项唯一的结清通道（194 §七），所以它的护栏必须和 `add_finding` 同严：
    坏处置在**写之前**挡掉，别让机检 `check` 事后才发现台账里躺着「采纳却没有 landed」。"""

    def _root(self, finding):
        root = Path(tempfile.mkdtemp())
        p = root / "_rigcheck" / "reports" / "critique" / "ledger.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"schema": 1, "rounds": [{
            "id": "RT", "date": "2026-12-01", "scope": "s", "agents": "a",
            "declared_categories": ["文档"], "findings": [finding]}]}, ensure_ascii=False),
            encoding="utf-8")
        self.addCleanup(shutil.rmtree, root, True)
        return root

    def _pending(self):
        return {"id": "RT-F1", "category": "文档", "tier": "已复核", "status": "挂起",
                "claim": "术语混用", "plan": "立术语表"}

    def _one(self, root, fid="RT-F1", **kw):
        with self.assertRaises(SystemExit) as cm:
            critique_log.set_status(root, fid, **kw)
        return str(cm.exception)

    def test_rejects_bad_dispositions_before_writing(self):
        cases = [
            (dict(status="通过"), "状态不在"),
            (dict(status="采纳"), "必须 --landed"),
            (dict(status="采纳", landed="明天再待落地"), "这不是已落地"),
            (dict(status="证伪"), "--falsified-by"),
            (dict(status="挂起", landed="docs/017-GLOSSARY.md"), "只能用于「采纳」"),
        ]
        for kw, frag in cases:
            root = self._root(self._pending())
            msg = self._one(root, **kw)
            self.assertIn(frag, msg, f"{kw} → {msg}")
            after = json.loads((root / "_rigcheck" / "reports" / "critique"
                                / "ledger.json").read_text(encoding="utf-8"))
            f = after["rounds"][0]["findings"][0]
            self.assertEqual((f["status"], f.get("plan")), ("挂起", "立术语表"),
                             f"被拒的 {kw} 不该已经把台账写坏")

    def test_rejects_clue_tier_and_unknown_id(self):
        clue = self._pending() | {"tier": "线索"}
        root = self._root(clue)
        self.assertIn("档位「线索」", self._one(root, status="采纳",
                                              landed="docs/017-GLOSSARY.md"))
        self.assertIn("找不到发现", self._one(self._root(self._pending()),
                                              fid="RT-F9", status="拒绝"))

    def test_accept_clears_plan_and_stamps_date(self):
        root = self._root(self._pending())
        critique_log.set_status(root, "RT-F1", "采纳", landed="docs/017-GLOSSARY.md §一")
        f = critique_log.api_view(root)["findings"][0]
        self.assertEqual(f["status"], "采纳")
        self.assertEqual(f["landed"], "docs/017-GLOSSARY.md §一")
        self.assertIsNone(f["plan"])                    # 视图补齐的空字段，落盘记录里已清掉
        rec = json.loads((root / "_rigcheck" / "reports" / "critique"
                          / "ledger.json").read_text(encoding="utf-8"))["rounds"][0]["findings"][0]
        self.assertNotIn("plan", rec)                   # 结清项不留旧 plan 混淆
        self.assertEqual(rec["status_at"], date.today().isoformat())
        self.assertEqual(critique_log.api_view(root)["stats"]["open"], 0)

    def test_note_lands_in_status_history(self):
        """控制台销账命令带 --note；CLI 必须收下并写进留痕（原先直接 unrecognized arguments）。"""
        root = self._root(self._pending())
        critique_log.set_status(root, "RT-F1", "拒绝", note="重复条目")
        rec = json.loads((root / "_rigcheck" / "reports" / "critique"
                          / "ledger.json").read_text(encoding="utf-8"))["rounds"][0]["findings"][0]
        self.assertEqual(rec["status"], "拒绝")
        self.assertEqual(rec["status_history"][-1].get("note"), "重复条目")

    def test_defer_keeps_item_open_with_new_plan(self):
        root = self._root(self._pending())
        critique_log.set_status(root, "RT-F1", "挂起", plan="只欠 502 那条漏网活指针")
        f = critique_log.api_view(root)["findings"][0]
        self.assertEqual(f["plan"], "只欠 502 那条漏网活指针")
        self.assertTrue(f["open"])                      # 挂起 = 仍欠账，台账数不会假降


# ══════════════════════════════════════════════════════════════════════
# schema 2 写路径（R23-F3/F4，docs/196）
# ══════════════════════════════════════════════════════════════════════
class CritiqueWritePaths(unittest.TestCase):
    """写路径测试——R23-F3 实测「`add_finding`/`add_round` 各 0 测试」，
    只有 `set_status` 有护栏测试。写路径是台账唯一会改数据的入口，
    零测试 = 改一条 typo 就可能写出坏状态而没人拦。"""

    def _root(self, rounds=None):
        root = Path(tempfile.mkdtemp())
        p = root / "_rigcheck" / "reports" / "critique" / "ledger.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        if rounds is None:
            rounds = [{
                "id": "RT", "date": "2026-12-01", "scope": "s", "agents": "a",
                "declared_categories": ["文档", "工具"], "findings": []}]
        p.write_text(json.dumps({"schema": 1, "rounds": rounds}, ensure_ascii=False),
                     encoding="utf-8")
        self.addCleanup(shutil.rmtree, root, True)
        return root

    def _read(self, root):
        return json.loads((root / "_rigcheck" / "reports" / "critique"
                           / "ledger.json").read_text(encoding="utf-8"))

    def _mk_doc(self, root, rel="docs/194-ledger_peak_freeze_sha_2026-12-01.md"):
        """在临时 root 里造一个真实存在的证据文件——写时校验查的是文件系统，
        没有这个文件的话「证据路径存在」这条判据在临时 root 上恒假。"""
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("# stub\n", encoding="utf-8")
        return rel

    # ── add_round ──────────────────────────────────────────────────
    def test_add_round_rejects_bad_input_before_writing(self):
        root = self._root()
        cases = [
            (dict(rnd_id="RT", scope="s", categories="文档"), "轮次 id 已存在"),
            (dict(rnd_id="RT2", scope="", categories="文档"), "--scope 必填"),
            (dict(rnd_id="RT2", scope="s", categories=""), "--categories 必填"),
            (dict(rnd_id="RT2", scope="s", categories="外域"), "分类不在分类表"),
        ]
        for kw, frag in cases:
            with self.assertRaises(SystemExit) as cm:
                critique_log.add_round(root, kw["rnd_id"], "2026-12-01",
                                       kw["scope"], "a", kw["categories"])
            self.assertIn(frag, str(cm.exception))
        self.assertEqual(len(self._read(root)["rounds"]), 1)   # 被拒的不该写进去

    def test_add_round_appends_and_normalizes(self):
        root = self._root()
        critique_log.add_round(root, "RT2", "2026-12-02", "第二轮", "a", "文档, 工具")
        r = self._read(root)["rounds"][1]
        self.assertEqual(r["id"], "RT2")
        self.assertEqual(r["declared_categories"], ["文档", "工具"])   # 去空白

    # ── add_finding ────────────────────────────────────────────────
    def test_add_finding_rejects_bad_input_before_writing(self):
        root = self._root()
        rel = self._mk_doc(root)
        cases = [
            (dict(round_id="NOPE", category="文档", tier="已复核", claim="c",
                  status="挂起"), "找不到轮次"),
            (dict(round_id="RT", category="外域", tier="已复核", claim="c",
                  status="挂起"), "分类不在分类表"),
            (dict(round_id="RT", category="绑定", tier="已复核", claim="c",
                  status="挂起"), "不在本轮声明的域"),
            (dict(round_id="RT", category="文档", tier="外档", claim="c",
                  status="挂起"), "档位不在"),
            (dict(round_id="RT", category="文档", tier="已复核", claim="",
                  status="挂起"), "--claim 必填"),
            (dict(round_id="RT", category="文档", tier="已复核", claim="c",
                  status="通过"), "状态不在"),
            (dict(round_id="RT", category="文档", tier="已复核", claim="c",
                  status="挂起"), "必须 --evidence"),          # 已复核必挂证据
            (dict(round_id="RT", category="文档", tier="已复核", claim="c",
                  status="挂起", evidence="_rigcheck/不存在.py"), "证据路径不存在"),
            (dict(round_id="RT", category="文档", tier="已复核", claim="c",
                  status="采纳", evidence=rel), "必须 --landed"),
            # landed 只能配「采纳」：非采纳状态却写 landed = 把计划伪装成已落地
            (dict(round_id="RT", category="文档", tier="已复核", claim="c",
                  status="挂起", evidence=rel, landed="docs/x.md"), "只能用于「采纳」"),
        ]
        for kw, frag in cases:
            with self.assertRaises(SystemExit) as cm:
                critique_log.add_finding(root, fid=None,
                                         plan=kw.pop("plan", None),
                                         falsified_by=None, **kw)
            self.assertIn(frag, str(cm.exception), f"{kw} → {cm.exception}")
        self.assertEqual(self._read(root)["rounds"][0]["findings"], [])

    def test_add_finding_accepts_and_auto_allocates_id(self):
        """R23-F4：编号原要手算（须与既有前缀同形），现在自动分配。"""
        root = self._root()
        critique_log.add_finding(root, round_id="RT", fid=None, category="文档",
                                 tier="待复核", claim="甲", status="挂起",
                                 plan="下轮做", evidence=None, landed=None,
                                 falsified_by=None)
        critique_log.add_finding(root, round_id="RT", fid=None, category="工具",
                                 tier="待复核", claim="乙", status="挂起",
                                 plan="下轮做", evidence=None, landed=None,
                                 falsified_by=None)
        fs = self._read(root)["rounds"][0]["findings"]
        self.assertEqual([f["id"] for f in fs], ["RT-F1", "RT-F2"])
        # 新增条目自带一条留痕（来源 cli = 一次真实写入）
        self.assertEqual(fs[0]["status_history"],
                         [{"status": "挂起", "at": date.today().isoformat(), "by": "cli"}])

    def test_add_finding_evidence_with_line_number_is_accepted(self):
        """证据可带 `:行号`（Windows 下 `:` 不是合法文件名字符，R16 实测 24 假红）——
        写时校验必须与 `check` 同一套剥法，否则「写时绿、检查时红」。"""
        root = self._root()
        rel = self._mk_doc(root)
        critique_log.add_finding(root, round_id="RT", fid="RT-F9", category="文档",
                                 tier="已复核", claim="甲", status="挂起",
                                 evidence=f"{rel}:12",
                                 landed=None, plan=None, falsified_by=None)
        self.assertEqual(self._read(root)["rounds"][0]["findings"][0]["evidence"],
                         [f"{rel}:12"])

    # ── edit_finding（R23-F3：改错只能手编 JSON —— 当前最大自相矛盾）──
    def test_edit_finding_updates_fields(self):
        root = self._root([{
            "id": "RT", "date": "2026-12-01", "scope": "s", "agents": "a",
            "declared_categories": ["文档"], "findings": [
                {"id": "RT-F1", "category": "文档", "tier": "待复核",
                 "status": "挂起", "claim": "旧结论"}]}])
        rel = self._mk_doc(root)
        critique_log.edit_finding(root, "RT-F1", claim="新结论", tier="已复核",
                                  evidence=rel)
        f = self._read(root)["rounds"][0]["findings"][0]
        self.assertEqual(f["claim"], "新结论")
        self.assertEqual(f["tier"], "已复核")
        self.assertEqual(f["evidence"], [rel])

    def test_edit_finding_rejects_bad_input_before_writing(self):
        root = self._root([{
            "id": "RT", "date": "2026-12-01", "scope": "s", "agents": "a",
            "declared_categories": ["文档"], "findings": [
                {"id": "RT-F1", "category": "文档", "tier": "待复核",
                 "status": "挂起", "claim": "旧结论"}]}])
        cases = [
            (dict(tier="外档"), "档位不在"),
            (dict(category="外域"), "分类不在分类表"),
            (dict(category="工具"), "不在本轮声明的域"),
            (dict(evidence="_rigcheck/不存在.py"), "证据路径不存在"),
        ]
        for kw, frag in cases:
            with self.assertRaises(SystemExit) as cm:
                critique_log.edit_finding(root, "RT-F1", **kw)
            self.assertIn(frag, str(cm.exception))
        with self.assertRaises(SystemExit) as cm:
            critique_log.edit_finding(root, "RT-F9", claim="x")
        self.assertIn("找不到发现", str(cm.exception))
        self.assertEqual(self._read(root)["rounds"][0]["findings"][0]["claim"], "旧结论")

    # ── 结清留痕（schema 2 的核心）──────────────────────────────────
    def test_status_change_appends_history_instead_of_overwriting(self):
        """追加式留痕：改一次状态，历史多一条；`status_at` 与末条同源。"""
        root = self._root([{
            "id": "RT", "date": "2026-12-01", "scope": "s", "agents": "a",
            "declared_categories": ["文档"], "findings": [
                {"id": "RT-F1", "category": "文档", "tier": "已复核",
                 "status": "挂起", "claim": "甲", "plan": "做掉"}]}])
        critique_log.set_status(root, "RT-F1", "拒绝")
        f = self._read(root)["rounds"][0]["findings"][0]
        self.assertEqual([e["status"] for e in f["status_history"]], ["拒绝"])
        self.assertEqual(f["status_history"][-1]["by"], "cli")
        self.assertEqual(f["status_at"], f["status_history"][-1]["at"])

    def test_check_flags_status_at_without_history(self):
        """留痕与当前状态对不上 → 机检必须红（否则「结清后忘了追加」会静默通过）。"""
        root = self._root([{
            "id": "RT", "date": "2026-12-01", "scope": "s", "agents": "a",
            "declared_categories": ["文档"], "findings": [
                {"id": "RT-F1", "category": "文档", "tier": "已复核",
                 "status": "挂起", "claim": "甲", "status_at": "2026-12-01"}]}])
        problems, _ = critique_log.check(root)
        self.assertTrue(any("status_history" in p for p in problems), problems)

    def test_check_flags_status_mismatch_with_history(self):
        root = self._root([{
            "id": "RT", "date": "2026-12-01", "scope": "s", "agents": "a",
            "declared_categories": ["文档"], "findings": [
                {"id": "RT-F1", "category": "文档", "tier": "已复核",
                 "status": "采纳", "claim": "甲", "landed": "docs/x.md",
                 "status_at": "2026-12-01",
                 "status_history": [{"status": "挂起", "at": "2026-12-01", "by": "migrate"}]}]}])
        problems, _ = critique_log.check(root)
        self.assertTrue(any("不在 status_history 里" in p for p in problems), problems)

    # ── 迁移幂等（schema 1 → 2）────────────────────────────────────
    def test_migrate_history_is_idempotent_and_keeps_original_text(self):
        """迁移只加派生字段，不碰原文；连跑两次结果 deep-equal。"""
        orig = [{
            "id": "RT", "date": "2026-12-01", "scope": "s", "agents": "a",
            "declared_categories": ["文档"], "findings": [
                {"id": "RT-F1", "category": "文档", "tier": "已复核", "status": "挂起",
                 "claim": "原文结论", "plan": "原计划",
                 "evidence": ["docs/194-ledger_peak_freeze_sha_2026-12-01.md"]}]}]
        root = self._root(orig)
        ch = critique_log.migrate_history(root)
        self.assertEqual(ch["findings"], 1)
        first = self._read(root)
        self.assertEqual(first["schema"], critique_log.SCHEMA)
        f = first["rounds"][0]["findings"][0]
        self.assertEqual(f["claim"], "原文结论")            # 原文未动
        self.assertEqual(f["plan"], "原计划")
        self.assertEqual(f["status_history"],
                         [{"status": "挂起", "at": "2026-12-01", "by": "migrate"}])
        # 幂等
        ch2 = critique_log.migrate_history(root)
        self.assertEqual(ch2["findings"], 0)
        self.assertEqual(self._read(root), first)

    def test_migrate_history_does_not_invent_timestamps(self):
        """迁移补的是**单元素**（当前状态 + by=migrate），不伪造「什么时候挂起的」历史。"""
        root = self._root([{
            "id": "RT", "date": "2026-12-01", "scope": "s", "agents": "a",
            "declared_categories": ["文档"], "findings": [
                {"id": "RT-F1", "category": "文档", "tier": "已复核",
                 "status": "挂起", "claim": "甲"}]}])
        critique_log.migrate_history(root)
        h = self._read(root)["rounds"][0]["findings"][0]["status_history"]
        self.assertEqual(len(h), 1)
        self.assertEqual(h[0]["by"], "migrate")

    # ── api_view 的 schema 2 派生字段 ──────────────────────────────
    def test_api_view_exposes_history_age_and_open_queue(self):
        root = self._root([{
            "id": "RT", "date": "2026-12-01", "scope": "s", "agents": "a",
            "declared_categories": ["文档"], "findings": [
                {"id": "RT-F1", "category": "文档", "tier": "已复核", "status": "挂起",
                 "claim": "甲", "plan": "做掉",
                 "status_history": [{"status": "挂起", "at": "2026-11-01", "by": "migrate"}]},
                {"id": "RT-F2", "category": "文档", "tier": "已复核", "status": "挂起",
                 "claim": "乙",
                 "status_history": [{"status": "挂起", "at": "2026-12-01", "by": "migrate"}]}]}])
        v = critique_log.api_view(root)
        by = {f["id"]: f for f in v["findings"]}
        self.assertTrue(by["RT-F1"]["has_history"])
        self.assertEqual(by["RT-F1"]["age_days"], (date.today() - date(2026, 11, 1)).days)
        self.assertEqual(by["RT-F2"]["age_days"], (date.today() - date(2026, 12, 1)).days,
                         "有留痕就按留痕算龄（写测试那天是 0 天，隔天不该变未知）")
        # 销账队列：挂得久的在前
        self.assertEqual([f["id"] for f in v["open_by_age"]], ["RT-F1", "RT-F2"])
        self.assertEqual(v["with_history"], 2)
        self.assertEqual(v["with_metrics"], 0)

    def test_api_view_detail_view(self):
        root = self._root([{
            "id": "RT", "date": "2026-12-01", "scope": "s", "agents": "a",
            "declared_categories": ["文档"], "findings": [
                {"id": "RT-F1", "category": "文档", "tier": "已复核", "status": "挂起",
                 "claim": "甲",
                 "status_history": [{"status": "挂起", "at": "2026-12-01", "by": "migrate"}]}]}])
        v = critique_log.api_view(root, view="detail", fid="RT-F1")
        self.assertEqual(v["detail"]["id"], "RT-F1")
        self.assertEqual(v["detail"]["status_history"][0]["by"], "migrate")
        v2 = critique_log.api_view(root, view="detail", fid="RT-F9")
        self.assertIn("找不到发现", v2["error"])


class GenSourcePointer(unittest.TestCase):
    """docs/714 §五：选版生成源指针登记后，status 验存在、manifest 重建不洗掉。"""

    def test_status_scan_verifies_gen_pointers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = root / "t"
            a.mkdir()
            (a / "x.blend").write_bytes(b"b")
            (a / "x.glb").write_bytes(b"g")
            (a / "src.fbx").write_bytes(b"Kaydara FBX Binary")
            aj = a / "asset.json"
            aj.write_text(json.dumps({"asset": "t", "files": {
                "blend": "t/x.blend", "glb": "t/x.glb",
                "gen_fbx": "t/src.fbx", "gen_obj": "t/派生.obj"}}), encoding="utf-8")
            rec = status_scan.scan_asset(root, a)
            self.assertTrue(rec["files"]["gen_fbx"]["exists"])
            self.assertFalse(rec["files"]["gen_obj"]["exists"])
            self.assertTrue(any(f["code"] == "GEN_SRC_MISSING" for f in rec["flags"]),
                            f"flags={rec['flags']}")

    def test_status_scan_no_gen_keys_is_silent_for_stock_assets(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = root / "t"
            a.mkdir()
            (a / "x.blend").write_bytes(b"b")
            (a / "x.glb").write_bytes(b"g")
            (a / "asset.json").write_text(json.dumps({"asset": "t", "files": {
                "blend": "t/x.blend", "glb": "t/x.glb"}}), encoding="utf-8")
            rec = status_scan.scan_asset(root, a)
            self.assertNotIn("gen_fbx", rec["files"])
            self.assertFalse(any(f["code"] == "GEN_SRC_MISSING" for f in rec["flags"]))

    def test_manifest_rebuild_without_gate_refuses(self):
        """整份重建缺 --gate 会让 geometry/rig 整段消失——代码注释记着这个坑，但一直没有守卫。
        12-06 起 `validate_ledger` 在写盘前拦下：rc=2、旧账一字不动。
        （原测试想验「重建保留 gen_*」，但它正是从这条丢块路径走的，等于在测废账能写出去。）
        """
        with tempfile.TemporaryDirectory() as tmp:
            aj = Path(tmp) / "asset.json"
            base = {"asset": "t",
                    "files": {"blend": "t/x.blend", "glb": "t/x.glb",
                              "gen_fbx": "t/生成源/v4/a.fbx", "gen_obj": "t/生成源/v4/a.obj",
                              "gen_outfit": "居家服", "gen_version": "v4"},
                    "bind": "ok", "geometry": {"triangles": 1}, "rig": {"joints": 1},
                    "checks": {}, "known_limits": []}
            aj.write_text(json.dumps(base), encoding="utf-8")
            b, g = Path(tmp) / "x.blend", Path(tmp) / "x.glb"
            b.write_bytes(b"b"); g.write_bytes(b"g")
            r = subprocess.run([PY, str(HERE / "tools/asset/manifest.py"), "--asset", "t",
                                "--blend", str(b), "--glb", str(g), "--out", str(aj)],
                               capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 2, "缺 --gate 的重建必须拒绝，不许写废账")
            self.assertIn("geometry", r.stdout + r.stderr)
            after = json.loads(aj.read_text(encoding="utf-8"))
            self.assertEqual(after, base, "拒绝时旧账一字不动")


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()          # GBK 控制台直跑：断言消息里的 ✓⚠→ 会抛 UnicodeEncodeError（docs/143 #6）
    unittest.main(verbosity=2)
