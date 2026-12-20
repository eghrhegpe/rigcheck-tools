# -*- coding: utf-8 -*-
"""独立纯 Python 脚本入口卫生：import 无副作用（不解析 argv/不读文件），CLI 走 main + 守卫。"""
from __future__ import annotations

import ast
import contextlib
import importlib
import io
import json
import struct
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import registry  # noqa: E402

SCRIPTS = [
    "heat_figs", "vrm_patch", "face_crop", "island_plot", "atlas_summary",
    "make_pen_sheet", "xatlas_quad", "atlas_class", "p1_report", "arm_lab",
    "probe_glb", "plot_sweep", "graft_summary", "obj_scan", "fix_obj_yup",
]


def _has_main_guard(tree):
    for st in tree.body:
        if isinstance(st, ast.If) and isinstance(st.test, ast.Compare):
            left = st.test.left
            if isinstance(left, ast.Name) and left.id == "__name__" and any(
                    isinstance(c, ast.Constant) and c.value == "__main__" for c in st.test.comparators):
                return True
    return False


def test_entrypoint_shape_and_import_safe():
    for name in SCRIPTS:
        path = registry.script_file(HERE, name + ".py")
        src = path.read_text(encoding="utf-8")
        tree = ast.parse(src)
        assert _has_main_guard(tree), name
        assert any(isinstance(st, ast.FunctionDef) and st.name == "main" for st in tree.body), name
        modname = path.relative_to(HERE).with_suffix("").as_posix().replace("/", ".")
        mod = importlib.import_module(modname)
        assert callable(getattr(mod, "main", None)), name
        # 顶层不能有裸 argv 解析/文件读写调用
        bad = []
        for st in tree.body:
            if isinstance(st, (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.ClassDef)):
                continue
            if isinstance(st, ast.Expr) and isinstance(st.value, ast.Constant):
                continue
            if isinstance(st, ast.If) and _has_main_guard(ast.Module(body=[st], type_ignores=[])):
                continue
            if isinstance(st, ast.Expr) and isinstance(st.value, ast.Call):
                fn = st.value.func
                if isinstance(fn, ast.Attribute) and fn.attr == "insert":
                    continue          # sys.path 样板
                if isinstance(fn, ast.Attribute) and fn.attr == "use" and getattr(fn.value, "id", "") == "matplotlib":
                    continue          # matplotlib Agg 后端必须在 pyplot import 前设
                if isinstance(fn, ast.Name) and fn.id == "_u8":
                    continue          # graft_summary 仅剩 UTF-8 兜底
                bad.append((name, st.lineno, getattr(fn, "id", "")))
        assert not bad, bad


def test_fix_obj_yup_transform_and_cli():
    src = ("v 1.0 2.0 3.0\n"
           "vn 0.0 1.0 0.0\n"
           "vt 0.5 0.5\n"
           "f 1/1/1 2/2/1\n")
    with tempfile.TemporaryDirectory() as td:
        a = Path(td) / "in.obj"
        b = Path(td) / "out.obj"
        a.write_text(src, encoding="utf-8")
        from tools.rig import fix_obj_yup as fy
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            fy.main([str(a), str(b)])
        out = b.read_text(encoding="utf-8")
        assert "v 1.000000 -3.000000 2.000000\n" in out, out
        assert "vn 0.000000 -0.000000 1.000000\n" in out, out
        assert "vt 0.5 0.5\n" in out and "f 1/1/1 2/2/1\n" in out


def _tiny_glb(js, binc=None):
    payload = json.dumps(js).encode("utf-8")
    payload += b" " * ((4 - len(payload) % 4) % 4)
    if binc is None:
        return struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(payload)) + \
            struct.pack("<II", len(payload), 0x4E4F534A) + payload
    binc += b"\0" * ((4 - len(binc) % 4) % 4)
    total = 12 + 8 + len(payload) + 8 + len(binc)
    return struct.pack("<III", 0x46546C67, 2, total) + \
        struct.pack("<II", len(payload), 0x4E4F534A) + payload + \
        struct.pack("<II", len(binc), 0x004E4942) + binc


def test_probe_glb_reads_container_and_main():
    js = {"asset": {"version": "2.0"}, "skins": [], "animations": []}
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "a.glb"
        p.write_bytes(_tiny_glb(js))
        from diagnostics.probes import probe_glb as pg
        g = pg.load_glb_json(str(p))
        assert g["asset"]["version"] == "2.0"
        old = sys.argv
        sys.argv = ["diagnostics/probes/probe_glb.py", "--", str(p)]
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                pg.main()
        finally:
            sys.argv = old
        assert "skin joints: 0" in buf.getvalue(), buf.getvalue()


def test_probe_glb_animated_sampler():
    js = {"asset": {"version": "2.0"}, "skins": [{"joints": [0]}], "nodes": [{"name": "Bone"}],
          "animations": [{"name": "Test", "channels": [{"sampler": 0, "target": {"node": 0, "path": "rotation"}}],
                          "samplers": [{"input": 0, "output": 1}]}],
          "accessors": [{"bufferView": 0, "componentType": 5126, "count": 2, "type": "SCALAR"},
                        {"bufferView": 1, "componentType": 5126, "count": 2, "type": "VEC4"}],
          "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": 8},
                          {"buffer": 0, "byteOffset": 8, "byteLength": 32}],
          "buffers": [{"byteLength": 40}]}
    binc = struct.pack("<10f", 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.5, 0.8660254)
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "anim.glb"
        p.write_bytes(_tiny_glb(js, binc))
        from diagnostics.probes import probe_glb as pg
        old = sys.argv
        sys.argv = ["diagnostics/probes/probe_glb.py", "--", str(p)]
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                pg.main()
        finally:
            sys.argv = old
        out = buf.getvalue()
        assert "animations: 1" in out and "out=2 vals" in out and "non-identity=1" in out, out


def test_archive_work_keeps_state_json():
    import importlib.util
    spec = importlib.util.spec_from_file_location("archive_work_under_test", HERE / "scripts" / "archive_work.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        f = root / ".work" / "job" / "mask.json"
        f.parent.mkdir(parents=True)
        f.write_text("{}", encoding="utf-8")
        old_root, old_dest = mod.ROOT, mod.DEST
        mod.ROOT, mod.DEST = str(root), str(root / "_archive")
        old_argv = sys.argv
        sys.argv = ["archive_work.py"]
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                mod.main()
        finally:
            mod.ROOT, mod.DEST = old_root, old_dest
            sys.argv = old_argv
        out = buf.getvalue()
        assert "P4_state_json" in out, out


CASES = [("入口守卫+import 无副作用", test_entrypoint_shape_and_import_safe),
         ("fix_obj_yup 坐标映射与 CLI", test_fix_obj_yup_transform_and_cli),
         ("probe_glb 容器解析与 main", test_probe_glb_reads_container_and_main),
         ("probe_glb 动画采样读取", test_probe_glb_animated_sampler),
         ("archive_work 状态 JSON 保护", test_archive_work_keeps_state_json)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try:
            fn()
            print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e))
            bad += 1
    print("pure script entrypoints %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
