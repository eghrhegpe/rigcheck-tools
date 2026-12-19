# AI生成
"""test_eyediag_render.py — 渲染可复现性（默认跳过，起两次 Blender 约 2 分钟）。

为什么这条排在最前：`可见变化`、覆盖量、diff 图全部由渲染像素做差得来。渲染只要
不稳定，后面所有 diff 数字都不是证据。这里钉两件事：

1. **同一输入两次渲染，像素必须逐点相同**（不是文件字节相同——Blender 的 PNG 编码
   会带非像素差异，比 sha256 会假红；实测同机两次 sha 不同而像素差 0）。
2. **读数里的数值必须逐位相同**（JSON 数值字段直接比字符串化，浮点漂移就是实现漂移）。

用法（默认 SKIP，不进日常 selftest 的 1s 预算）：
    EYEDIAG_BLEND=<blend> python _rigcheck/test_eyediag_render.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
ROOT = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import rigcheck_util  # noqa: E402
rigcheck_util.ensure_utf8_stdio()

from PIL import Image, ImageChops  # noqa: E402


def _run(blend: str, out_json: Path, out_png: Path) -> None:
    cmd = [sys.executable, str(HERE / "run.py"), "eyediag",
           "--blend", blend, "--out", str(out_json), "--sheet", str(out_png)]
    p = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=300)
    if p.returncode not in (0, 1):
        raise RuntimeError(f"跑失败 rc={p.returncode}\n{p.stdout[-600:]}\n{p.stderr[-600:]}")


def _png_diff(a: Path, b: Path) -> tuple[int, int]:
    ia, ib = Image.open(a).convert("RGB"), Image.open(b).convert("RGB")
    if ia.size != ib.size:
        return -1, -1
    d = ImageChops.difference(ia, ib).convert("L")
    vals = list(d.getdata())
    return sum(1 for v in vals if v), max(vals)


def _numeric_payload(payload: dict) -> str:
    """只留数值/结构字段：路径、文件名、时间这类天然不同的一律剔除。"""
    rows = []
    for r in payload.get("readings") or []:
        rows.append({k: r.get(k) for k in ("part", "bone", "faces", "verts",
                                           "gap_min", "gap_max", "gap_mean",
                                           "reliable_pct", "shift_mm",
                                           "bone_move_px", "bone_move_mm", "cover")})
    return json.dumps({"verdict": payload.get("verdict"), "readings": rows},
                      ensure_ascii=False, sort_keys=True)


def main() -> int:
    blend = os.environ.get("EYEDIAG_BLEND", "")
    if not blend:
        print("跳过（不算通过）：未给 EYEDIAG_BLEND（渲染复现性默认不跑）")
        return 0
    if not Path(blend).is_file():
        print(f"跳过（不算通过）：找不到 {blend}")
        return 0

    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        _run(blend, td / "a.json", td / "a.png")
        _run(blend, td / "b.json", td / "b.png")
        bad = []
        for name in ("base", "parts"):
            ch, mx = _png_diff(td / f"a.{name}.png", td / f"b.{name}.png")
            print(f"  {name}: 变化像素 {ch}，最大差 {mx}")
            if ch != 0:
                bad.append(f"{name} 渲染不稳：{ch} 像素不同（max {mx}）")
        a = json.loads((td / "a.json").read_text(encoding="utf-8"))
        b = json.loads((td / "b.json").read_text(encoding="utf-8"))
        if _numeric_payload(a) != _numeric_payload(b):
            bad.append("两次读数数值不一致（不是渲染问题，是实现里带了随机/顺序依赖）")
        if bad:
            print("× 渲染复现性不通过：")
            for x in bad:
                print("   -", x)
            return 1
    print("eyediag 渲染复现性 OK（两次渲染逐像素相同，读数逐位相同）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
