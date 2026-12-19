# -*- coding: utf-8 -*-
"""test_tex_probe.py — 重导前的贴图门禁（桩 bpy，不真起 Blender）

`tex_probe.py` 判据就一句：packed 或 size>0 算「在」，否则 MISSING 并 rc=2。
它挡的是「从 .blend 重导出一个白模 GLB 写进交付账」——比缺 GLB 更坏（账上写着有图）。

实测对照（2026-12-06）：丛雨 packed 2048² → rc 0；芳乃引用外部 jpg、全仓不存在、0×0 → rc 2。
"""
from __future__ import annotations

import io
import sys
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
SCRIPT = HERE / "tex" / "tex_probe.py"


class FakeImg:
    def __init__(self, name, w, h, packed=False, fp=""):
        self.name = name
        self.size = (w, h)
        self.packed_file = object() if packed else None
        self.filepath = fp


def _run(images):
    class FakeData:
        pass

    data = FakeData()
    data.images = images
    fake_bpy = types.SimpleNamespace(data=data)
    buf = io.StringIO()
    # 只替换 sys.modules["bpy"] 一个键，结束后还原。
    # 不能用 mock.patch.dict(sys.modules, ...)：它在退出时把整个字典清回快照，
    # exec 期间导入的 numpy / rigcheck_util 会被从 sys.modules 抹掉，而 C 扩展
    # 已在进程里 —— 下一次再导入就是 `ImportError: cannot load module more than
    # once per process`（12-12 CI 实测：3.12 不报，3.13 runner 第 2 次必炸）。
    _had, _old = "bpy" in sys.modules, sys.modules.get("bpy")
    sys.modules["bpy"] = fake_bpy
    sys.argv = ["tex_probe.py"]
    try:
        with redirect_stdout(buf):
            try:
                code = compile(SCRIPT.read_text(encoding="utf-8"), str(SCRIPT), "exec")
                g = {"__name__": "__main__", "__file__": str(SCRIPT),
                     "__builtins__": __builtins__}
                exec(code, g)          # noqa: S102 —— 被测脚本就是本仓源码
                rc = 0
            except SystemExit as e:
                rc = e.code if isinstance(e.code, int) else 0
    finally:
        if _had:
            sys.modules["bpy"] = _old
        else:
            sys.modules.pop("bpy", None)
    return rc, buf.getvalue()


class TexProbe(unittest.TestCase):
    def test_all_packed_is_ok(self):
        rc, out = _run([FakeImg("a.jpg", 2048, 2048, packed=True)])
        self.assertEqual(rc, 0)
        self.assertIn("TEX_SUMMARY images=1 missing=0", out)

    def test_unpacked_missing_file_is_rc2(self):
        rc, out = _run([FakeImg("b.jpg", 0, 0, packed=False, fp="b.jpg")])
        self.assertEqual(rc, 2)
        self.assertIn("MISSING", out)
        self.assertIn("missing=1", out)

    def test_unpacked_but_loaded_is_ok(self):
        """有外部文件但能加载（size>0）也算在——不是非要 packed。"""
        rc, _ = _run([FakeImg("c.jpg", 2048, 2048, packed=False, fp="/x/c.jpg")])
        self.assertEqual(rc, 0)


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)
