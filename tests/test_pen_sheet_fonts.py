"""字体缺失、显式字体无效和系统字体可用时的拼图入口回归。"""
import contextlib
import errno
import io
import json
import os
import runpy
import textwrap
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.viewer import make_pen_sheet as pen  # noqa: E402
from infrastructure.registry.blender_path import blender_argv  # noqa: E402
import proc_io  # noqa: E402


def _symlink_for_test(test, link, target, *, target_is_directory=False):
    try:
        link.symlink_to(target, target_is_directory=target_is_directory)
    except OSError as exc:
        # 文件系统不支持或执行账户无权限，属于环境能力；夹具路径/IO 损坏仍须报错。
        if exc.errno in {errno.EACCES, errno.EPERM, errno.ENOSYS, errno.ENOTSUP} or \
                getattr(exc, "winerror", None) == 1314:
            test.skipTest(f"环境无符号链接创建能力或权限：{exc}")
        raise


class PenSheetFonts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="取证 图 ")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        Image.new("RGB", (720, 120), "white").save(self.root / "pen_front.png")
        self.argv = ["tools/viewer/make_pen_sheet.py", str(self.root), "Head:45X", "37", "12.3", "8",
                     "VRM 弹簧物理（静止 30 帧 + 摆姿后 60 帧）"]

    def test_no_chinese_font_retains_numeric_evidence_in_ascii(self):
        true_type = ImageFont.truetype
        draw_text = ImageDraw.ImageDraw.text
        captured = []

        def no_cjk(file, *a, **kw):
            if isinstance(file, (str, os.PathLike)):
                raise OSError("test: no system fonts")
            return true_type(file, *a, **kw)

        def capture(draw, xy, text, *a, **kw):
            captured.append(text)
            return draw_text(draw, xy, text, *a, **kw)

        warnings = io.StringIO()
        with patch.object(ImageFont, "truetype", no_cjk), \
             patch.object(ImageDraw.ImageDraw, "text", capture), \
             patch.object(sys, "argv", [*self.argv[:2], "头部:45X", *self.argv[3:]]), \
             contextlib.redirect_stderr(warnings):
            pen.main()
        with Image.open(self.root / "pen_sheet.png") as out:
            self.assertEqual(out.size, (720, 240))
            out.verify()
        text = "\n".join(captured)
        self.assertTrue(text.isascii(), text)
        for token in ("45", "37", "12.3", "8 mm", "30", "60"):
            self.assertIn(token, text)
        self.assertIn("SHEET_FONT_FALLBACK", warnings.getvalue())

    def test_no_markers_caption_does_not_claim_a_ruler(self):
        for zh in (False, True):
            with self.subTest(zh=zh):
                _, lines = pen._captions("Head:0X", "2", "90.0", "1000", pen._RIGID_MODE,
                                         zh=zh, marker_count=0)
                self.assertIn("90.0", lines[0])
                self.assertIn("1000", lines[1])
                self.assertNotIn("depth ruler" if not zh else "黄尺=", lines[1])
                self.assertIn("No markers" if not zh else "无达标标记", lines[1])

    def test_bad_override_does_not_hide_next_system_candidate(self):
        # Simulate Pillow finding Microsoft YaHei via the system's font directory.
        readable = ImageFont.load_default()
        calls = []

        def fake_font(file, size):
            calls.append(Path(file).name)
            if Path(file).name == "msyh.ttc":
                return readable
            raise OSError("test: not installed")

        warnings = io.StringIO()
        with patch.object(ImageFont, "truetype", side_effect=fake_font), \
             patch.dict(os.environ, {"RIGCHECK_CJK_FONT": str(self.root / "broken.ttc")}), \
             contextlib.redirect_stderr(warnings):
            _, _, zh = pen._caption_fonts()
        self.assertTrue(zh)
        self.assertEqual(calls[0], "broken.ttc")
        self.assertEqual(calls[-2:], ["msyh.ttc", "msyh.ttc"])
        self.assertIn("RIGCHECK_CJK_FONT", warnings.getvalue())

    def test_complete_mode_rejects_missing_marker_or_view(self):
        stderr = io.StringIO()
        with patch.object(sys, "argv", [*self.argv, "--require-complete"]), \
             contextlib.redirect_stderr(stderr):
            self.assertEqual(pen.main(), 2)
        self.assertFalse((self.root / "pen_sheet.png").exists())
        self.assertIn("pen_marks_front.png", stderr.getvalue())
        self.assertIn("pen_back.png", stderr.getvalue())

    def test_strict_flag_works_without_caption_mode(self):
        got = proc_io.run_capture(proc_io.py_argv(pen.__file__, *self.argv[1:-1], "--require-complete"), timeout=15)
        self.assertEqual(got.returncode, 2)
        self.assertIn("pen_marks_front.png", got.stderr)
        self.assertFalse((self.root / "pen_sheet.png").exists())

    def test_legacy_console_encoding_does_not_lose_unicode_output_path(self):
        got = proc_io.run_capture(proc_io.py_argv(pen.__file__, *self.argv[1:]),
                                  env=dict(os.environ, PYTHONIOENCODING="cp1252"), timeout=15)
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertIn(f"SHEET {self.root / 'pen_sheet.png'}", got.stdout)
        self.assertTrue((self.root / "pen_sheet.png").is_file())

    def test_complete_mode_accepts_transparent_markers(self):
        for view in ("front", "side", "back"):
            Image.new("RGB", (720, 120), "white").save(self.root / f"pen_{view}.png")
            Image.new("RGBA", (720, 120)).save(self.root / f"pen_marks_{view}.png")
        with patch.object(sys, "argv", [*self.argv, "--require-complete"]):
            self.assertIn(pen.main(), (None, 0))
        with Image.open(self.root / "pen_sheet.png") as out:
            self.assertEqual(out.size, (2160, 240))
            out.verify()

    def test_complete_mode_rejects_cross_view_size_mismatch(self):
        for v, size in (("front", (720, 120)), ("side", (720, 120)), ("back", (721, 121))):
            Image.new("RGB", size, "white").save(self.root / f"pen_{v}.png")
            Image.new("RGBA", size).save(self.root / f"pen_marks_{v}.png")
        stderr = io.StringIO()
        with patch.object(sys, "argv", [*self.argv, "--require-complete"]), \
             contextlib.redirect_stderr(stderr):
            self.assertEqual(pen.main(), 2)
        self.assertIn("pen_back.png", stderr.getvalue())
        self.assertFalse((self.root / "pen_sheet.png").exists())

    def test_cancelled_render_does_not_reuse_previous_image(self):
        root = Path(__file__).resolve().parents[1]
        fake_bpy = Mock()
        fake_bpy.ops.render.render.return_value = {"CANCELLED"}
        with patch.dict(sys.modules, {"bpy": fake_bpy, "mathutils": Mock(), "hair.hair_cross": Mock()}), \
             patch.object(sys, "path", sys.path[:]):
            ns = runpy.run_path(str(root / "hair" / "hair_pen_shot.py"))
        prior = self.root / "pen_front.png"
        before = prior.read_bytes()
        with self.assertRaisesRegex(RuntimeError, "pen_front.png not generated"):
            ns["_render_png"](Mock(), str(prior))
        self.assertEqual(prior.read_bytes(), before)

    def test_bad_explicit_python_fails_without_using_another(self):
        with patch.dict(os.environ, {"RIGCHECK_PY": "missing-rigcheck-python"}), \
             patch("shutil.which", return_value=None) as which:
            with self.assertRaisesRegex(RuntimeError, "missing-rigcheck-python: not found"):
                proc_io.python_for_module("PIL.Image")
        which.assert_called_once_with("missing-rigcheck-python")

    def _load_delivery(self):
        root = Path(__file__).resolve().parents[1]
        with patch.dict(sys.modules, {"bpy": Mock(), "mathutils": Mock(), "hair.hair_cross": Mock()}), \
             patch.object(sys, "path", sys.path[:]):
            return runpy.run_path(str(root / "hair" / "hair_pen_shot.py"))

    def test_repeat_delivery_does_not_publish_a_failed_run(self):
        ns = self._load_delivery()
        out = self.root / "same-output"
        names = tuple(f"pen_{layer}{view}.png" for view in ("front", "side", "back")
                      for layer in ("", "marks_")) + ("pen_sheet.png",)

        def generate(stage, color, fail=False):
            for name in names[:3] if fail else names:
                Image.new("RGB", (16, 16), color).save(Path(stage) / name)
            return 2 if fail else 0

        def inspect():
            return proc_io.read_json(out / "pen_delivery.json")

        def assert_ready(color):
            from paths_hash import sha256_file
            stamp = inspect()
            self.assertEqual(stamp["status"], "READY")
            self.assertEqual(set(stamp["files"]), set(names))
            for name, item in stamp["files"].items():
                canonical = out / item["path"]
                self.assertEqual(item["sha256"], sha256_file(canonical))
                self.assertEqual(canonical.read_bytes(), (out / name).read_bytes())
                with Image.open(canonical) as im:
                    self.assertEqual(im.getpixel((0, 0)), color)
            return stamp["run_id"]

        run = ns.get("_deliver", lambda *_: self.fail("same-directory delivery not isolated"))
        meta = {"source": "asset.blend", "pose": "Head:0X"}
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(run(out, meta, lambda stage: generate(stage, "red")), 0)
            a = assert_ready((255, 0, 0))
            self.assertEqual(run(out, meta, lambda stage: generate(stage, "blue", True)), 2)
            failure = inspect()
            self.assertEqual(failure["status"], "FAILED")
            self.assertEqual(failure["last_ready"], a)
            self.assertEqual(len(list((out / failure["run_dir"]).glob("*.png"))), 3)
            self.assertNotIn("files", failure)
            with Image.open(out / "pen_sheet.png") as previous:
                self.assertEqual(previous.getpixel((0, 0)), (255, 0, 0))
            # 中断旧命名的刷新：有一张已替换，也不允许 B2 被认成成功。
            replace = os.replace
            checked = []

            def fail_mid_publish(src, dest):
                if Path(dest) == out / "pen_marks_front.png":
                    checked.append(inspect()["status"])
                    raise PermissionError("test: replace blocked")
                return replace(src, dest)

            with patch.object(os, "replace", fail_mid_publish):
                self.assertEqual(run(out, meta, lambda stage: generate(stage, "blue")), 2)
            self.assertEqual(checked, ["RUNNING"])
            broken_publish = inspect()
            self.assertEqual(broken_publish["status"], "FAILED")
            self.assertEqual(broken_publish["phase"], "publish")
            self.assertEqual(broken_publish["last_ready"], a)
            for name in names:
                with Image.open(out / ".pen-runs" / a / name) as previous:
                    self.assertEqual(previous.getpixel((0, 0)), (255, 0, 0))
            self.assertEqual(run(out, meta, lambda stage: generate(stage, "green")), 0)
            c = assert_ready((0, 128, 0))
            self.assertNotEqual(a, c)

    def test_symlink_skip_only_for_environment_capability_errors(self):
        for code in (errno.EPERM, errno.ENOTSUP):
            with self.subTest(code=code), self.assertRaisesRegex(unittest.SkipTest, "环境无符号链接"):
                _symlink_for_test(self, Mock(symlink_to=Mock(side_effect=OSError(code, "fixture"))),
                                  self.root)
        for code in (errno.ENOENT, errno.EEXIST, errno.EIO):
            with self.subTest(code=code):
                with self.assertRaises(OSError) as caught:
                    _symlink_for_test(self, Mock(symlink_to=Mock(side_effect=OSError(code, "fixture"))),
                                      self.root)
                self.assertEqual(caught.exception.errno, code)

    def test_producer_and_reader_agree_on_canonical_batch_directory(self):
        out = self.root / "output"
        out.mkdir()
        elsewhere = self.root / "redirected"
        elsewhere.mkdir()
        _symlink_for_test(self, out / ".pen-runs", elsewhere, target_is_directory=True)
        run = self._load_delivery()["_deliver"]
        produce = Mock()
        with self.assertRaisesRegex(ValueError, "noncanonical .pen-runs"):
            run(out, {"source": "fixture.blend"}, produce)
        produce.assert_not_called()
        self.assertEqual(list(elsewhere.iterdir()), [])
        self.assertFalse((out / "pen_delivery.json").exists())

    def test_second_process_cannot_clear_active_delivery(self):
        out = self.root / "locked"
        stamp = out / "pen_delivery.json"
        source = Path(__file__).resolve().parents[1] / "hair" / "hair_pen_shot.py"
        code = textwrap.dedent("""
            import runpy, sys
            from unittest.mock import Mock
            sys.modules.update({"bpy": Mock(), "mathutils": Mock(), "hair.hair_cross": Mock()})
            ns = runpy.run_path(sys.argv[1])
            try:
                ns["_deliver"](sys.argv[2], {"source": "B"}, lambda *_: sys.exit("unexpected render"))
            except TimeoutError:
                sys.exit(19)
            """)
        with proc_io.file_lock(stamp, timeout=0):
            proc_io.write_json(stamp, {"run_id": "A", "status": "RUNNING"})
            other = proc_io.run_capture(proc_io.py_argv("-c", code, source, out), timeout=15)
            self.assertEqual(other.returncode, 19, other.stdout + other.stderr)
            self.assertEqual(proc_io.read_json(stamp), {"run_id": "A", "status": "RUNNING"})
            self.assertFalse((out / ".pen-runs").exists())

class PenDeliveryReadback(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="验收 batch ")
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name)
        self.run_id = "run-abc123xy"
        self.rel = f".pen-runs/{self.run_id}"
        stage = self.out / self.rel
        stage.mkdir(parents=True)
        self.sheet = stage / "pen_sheet.png"
        self.doc = dict(schema_version=1, status="READY", run_id=self.run_id, run_dir=self.rel, files={})
        for view in ("front", "side", "back"):
            self.save_file(f"pen_{view}.png", "RGB", (16, 16))
            self.save_file(f"pen_marks_{view}.png", "RGBA", (16, 16))
        self.save_file(self.sheet.name, "RGB", (48, 136))
        self.receipt = self.out / "pen_delivery.json"
        proc_io.write_json(self.receipt, self.doc)
        # 旧兼容图可以存在、缺失或损坏，但从不是验收输入。
        (self.out / self.sheet.name).write_bytes(b"legacy")

    def save_file(self, name, mode, size):
        from paths_hash import sha256_file
        where = self.out / self.rel / name
        Image.new(mode, size).save(where)
        self.doc["files"][name] = dict(path=f"{self.rel}/{name}", sha256=sha256_file(where))

    def check_cli(self, *args):
        return proc_io.run_capture(proc_io.py_argv(pen.__file__, "--verify-delivery", self.out, *args),
                                   timeout=15)

    def test_cli_accepts_only_requested_complete_canonical_batch(self):
        before = self.receipt.read_bytes()
        result = self.check_cli(self.run_id)
        self.assertEqual(result.returncode, 0, result.stderr)
        doc = json.loads(result.stdout)
        self.assertEqual(doc["run_id"], self.run_id)
        self.assertEqual(len(doc["files"]), 7)
        self.assertEqual(self.receipt.read_bytes(), before)
        for args in ((), ("run-old123xy",)):
            bad = self.check_cli(*args)
            self.assertEqual(bad.returncode, 2)
            self.assertEqual(bad.stdout, "")

    def test_tamper_or_missing_is_not_replaced_by_compat_copy(self):
        expected = self.doc["files"][self.sheet.name]["sha256"]
        legacy = self.out / self.sheet.name
        legacy.write_bytes(self.sheet.read_bytes())
        Image.new("RGB", (48, 136), "red").save(self.sheet)
        with self.assertRaisesRegex(ValueError, "pen_sheet.png.*SHA"):
            pen.verify_delivery(self.out, self.run_id)
        self.assertEqual(self.doc["files"][self.sheet.name]["sha256"], expected)
        self.sheet.unlink()
        with self.assertRaisesRegex(ValueError, "pen_sheet.png.*missing"):
            pen.verify_delivery(self.out, self.run_id)

    def test_malformed_receipts_are_rejected(self):
        import copy
        cases = [
            (lambda d: d.update(schema_version=True), "schema"),
            (lambda d: d.update(status="FAILED"), "READY"),
            (lambda d: d.update(run_dir="../elsewhere"), "run_dir"),
            (lambda d: d["files"].pop("pen_back.png"), "files"),
            (lambda d: d["files"][self.sheet.name].update(path="C:\\elsewhere.png"), "path"),
            (lambda d: d["files"][self.sheet.name].update(path=f"{self.rel}/../pen_sheet.png"), "path"),
        ]
        for edit, reason in cases:
            with self.subTest(reason=reason):
                bad = copy.deepcopy(self.doc)
                edit(bad)
                proc_io.write_json(self.receipt, bad)
                with self.assertRaisesRegex(ValueError, reason):
                    pen.verify_delivery(self.out, self.run_id)

    def test_symlink_and_duplicate_fields_cannot_disguise_batch_file(self):
        raw = self.receipt.read_text(encoding="utf-8")
        self.receipt.write_text('{"schema_version":1,' + raw.lstrip()[1:], encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "duplicate"):
            pen.verify_delivery(self.out, self.run_id)
        self.receipt.write_text(raw, encoding="utf-8")
        outside = self.out / "elsewhere.png"
        self.sheet.replace(outside)
        _symlink_for_test(self, self.sheet, outside)
        with self.assertRaisesRegex(ValueError, "pen_sheet.png.*canonical"):
            pen.verify_delivery(self.out, self.run_id)

    def test_even_matching_sha_cannot_validate_bad_image_layer(self):
        self.save_file("pen_marks_front.png", "RGB", (16, 16))
        proc_io.write_json(self.receipt, self.doc)
        with self.assertRaisesRegex(ValueError, "pen_marks_front.png.*alpha"):
            pen.verify_delivery(self.out, self.run_id)
        self.save_file("pen_marks_front.png", "RGBA", (16, 16))
        self.save_file(self.sheet.name, "RGB", (48, 135))
        proc_io.write_json(self.receipt, self.doc)
        with self.assertRaisesRegex(ValueError, "pen_sheet.png.*size"):
            pen.verify_delivery(self.out, self.run_id)


@unittest.skipUnless(os.environ.get("RIGCHECK_PEN_E2E"), "opt-in: needs Blender Workbench")
class PenSheetBlender(unittest.TestCase):
    def test_full_chain_and_sheet_failure(self):
        root = Path(__file__).resolve().parents[1]
        blender = os.environ["RIGCHECK_PEN_E2E"]
        with tempfile.TemporaryDirectory(prefix="pen e2e ") as tmp:
            d = Path(tmp)
            script, blend, decoy = d / "fixture.py", d / "fixture.blend", d / "decoy.blend"
            script.write_text(textwrap.dedent("""
                import bpy, sys
                bpy.ops.wm.read_factory_settings(use_empty=True)
                bpy.ops.mesh.primitive_cube_add(size=.24, location=(0,0,.75))
                bpy.context.object.name="tripo_part_4"
                mesh=bpy.data.meshes.new("PenFixture")
                mesh.from_pydata([(.03,.02,.74), (.045,-.027,.77), (.155,.022,.82)], [], [(0,1,2)])
                hair=bpy.data.objects.new("tripo_part_0",mesh)
                bpy.context.collection.objects.link(hair)
                bpy.ops.object.armature_add()
                arm=bpy.context.object
                bpy.ops.object.mode_set(mode="EDIT")
                arm.data.edit_bones[0].name="Head"
                bpy.ops.object.mode_set(mode="OBJECT")
                if sys.argv[-2]=="decoy":
                    bpy.context.scene.render.resolution_percentage=50
                    bpy.context.scene.render.pixel_aspect_x=1.8
                    for name, xyz in (("ordinary_extra", (0,.48,.76)),
                                      ("mark_authored", (.48,0,.76)),
                                      ("Sphere", (-.48,0,.76))):
                        bpy.ops.mesh.primitive_cube_add(size=.18, location=xyz)
                        bpy.context.object.name=name
                        bpy.context.object.color=(0,1,0,1)
                bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])
                """), encoding="utf-8")
            for kind, fixture in (("clean", blend), ("decoy", decoy)):
                setup = proc_io.run_capture(blender_argv(blender, script, kind, fixture, factory_startup=True),
                                            timeout=45)
                self.assertEqual(setup.returncode, 0, setup.stderr)
            for name, fixture, exe, rc in (("pass", blend, sys.executable, 0),
                                            ("decoy", decoy, sys.executable, 0),
                                            ("fail", blend, str(d / "absent"), 2)):
                with self.subTest(name=name):
                    out = d / name
                    argv = blender_argv(blender, root / "hair" / "hair_pen_shot.py", fixture,
                                        "--pose", "Head:0X", "--out", out, factory_startup=True)
                    got = proc_io.run_capture(argv, env=dict(os.environ, RIGCHECK_PY=exe), timeout=90)
                    self.assertEqual(got.returncode, rc, got.stdout[-3000:] + got.stderr[-2000:])
                    self.assertIn("inside=2", got.stdout)
                    stamp = proc_io.read_json(out / "pen_delivery.json")
                    self.assertEqual(stamp["status"], "FAILED" if rc else "READY")
                    self.assertEqual(len(list((out / stamp["run_dir"]).glob("pen_*.png"))), 6 if rc else 7)
                    self.assertEqual(len(list(out.glob("pen_*.png"))), 0 if rc else 7)
                    if rc:
                        self.assertIn("PENSHOT_FAIL", got.stderr)
                        self.assertIn("SHEET_RC 2", got.stdout)
                    else:
                        self.assertIn("SHEET_RC 0", got.stdout)
                        validated = proc_io.run_capture(
                            proc_io.py_argv(pen.__file__, "--verify-delivery", out, stamp["run_id"]),
                            timeout=20)
                        self.assertEqual(validated.returncode, 0, validated.stderr)
                        self.assertEqual(json.loads(validated.stdout)["run_id"], stamp["run_id"])
                        with Image.open(out / "pen_sheet.png") as sheet:
                            self.assertEqual(sheet.size, (2160, 1020))
                            sheet.verify()

            raw = d / "preloaded"
            argv = blender_argv(blender, root / "hair" / "hair_pen_shot.py", "--pose", "Head:0X",
                                "--min-mm", "1000", "--out", raw, blend=blend, factory_startup=True)
            loaded = proc_io.run_capture(argv, env=dict(os.environ, RIGCHECK_PY=sys.executable), timeout=90)
            self.assertEqual(loaded.returncode, 0, loaded.stdout + loaded.stderr)
            self.assertIn("inside=2 标出(>=1000mm)=0", loaded.stdout)
            stamp = proc_io.read_json(raw / "pen_delivery.json")
            self.assertEqual(Path(stamp["source"]), blend)
            self.assertEqual(stamp["args"][0], "--pose")
            self.assertEqual(pen.verify_delivery(raw, stamp["run_id"])["status"], "READY")
            with Image.open(raw / "pen_marks_front.png") as markers:
                self.assertEqual(markers.getchannel("A").getextrema(), (0, 0))

            out = d / "pass"
            previous = proc_io.read_json(out / "pen_delivery.json")
            argv = blender_argv(blender, root / "hair" / "hair_pen_shot.py", blend, "--pose", "Head:0X",
                                "--out", out, factory_startup=True)
            got = proc_io.run_capture(argv, env=dict(os.environ, RIGCHECK_PY=str(d / "absent")), timeout=90)
            self.assertEqual(got.returncode, 2, got.stdout + got.stderr)
            self.assertNotIn("\nSHEET ", got.stdout)
            failed = proc_io.read_json(out / "pen_delivery.json")
            self.assertEqual(failed["status"], "FAILED")
            self.assertEqual(failed["last_ready"], previous["run_id"])
            self.assertNotEqual(failed["run_id"], previous["run_id"])
            self.assertEqual((out / "pen_sheet.png").read_bytes(),
                             (out / previous["files"]["pen_sheet.png"]["path"]).read_bytes())
            old = proc_io.run_capture(proc_io.py_argv(pen.__file__, "--verify-delivery", out,
                                                      previous["run_id"]), timeout=20)
            self.assertEqual(old.returncode, 2)
            self.assertIn("not READY", old.stderr)
            different = []
            for png in sorted((d / "pass").glob("pen_*.png")):
                with Image.open(png) as clean, Image.open(d / "decoy" / png.name) as contaminated:
                    if clean.size != contaminated.size or clean.tobytes() != contaminated.tobytes():
                        different.append(png.name)
            self.assertEqual(different, [], "unrelated meshes leaked into renders")


if __name__ == "__main__":
    unittest.main()
