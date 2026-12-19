"""tools/viewer/make_pen_sheet.py — 把 hair_pen_shot.py 的三张渲染拼成带 caption 的取证表。

由可以导入 Pillow 的解释器运行。可通过 RIGCHECK_CJK_FONT 指定中文字体；
没有中文字体时改用英文标注，尺寸、读数和输出文件名不变。
"""
# path bootstrap: repo root + script dir (moved into tools/viewer)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import argparse
import json
import os
from pathlib import Path
import re
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFont
from paths_hash import sha256_file
from proc_io import atomic_write_bytes, ensure_utf8_stdio, read_json
from tools.viewer.sheet import CJK_FONT_CANDIDATES


_RIGID_MODE = "刚性摆姿（无弹簧）"
_VIEWS = ("front", "side", "back")
_SHEET_FILE = "pen_sheet.png"
_CAPTION_HEIGHT = 120
_CJK_BOLD = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"


def _caption_fonts():
    """原 Linux 字体优先保留；Pillow 负责在系统字体目录查找文件名。"""
    override = os.environ.get("RIGCHECK_CJK_FONT")
    candidates = [_CJK_BOLD, *CJK_FONT_CANDIDATES, "NotoSansCJK-Bold.ttc",
                  "NotoSansCJK-Regular.ttc", "msyh.ttc", "PingFang.ttc"]
    for path in dict.fromkeys(([override] if override else []) + candidates):
        try:
            return ImageFont.truetype(path, 26), ImageFont.truetype(path, 19), True
        except OSError as exc:
            if path == override:
                print(f"SHEET_FONT_WARN RIGCHECK_CJK_FONT={path!r}: {exc}", file=sys.stderr)
    print("SHEET_FONT_FALLBACK Chinese font unavailable; captions are in English. "
          "Set RIGCHECK_CJK_FONT to a CJK font file.", file=sys.stderr)
    fallback = ImageFont.load_default()
    return fallback, fallback, False


def _ascii_mode(mode):
    if mode == _RIGID_MODE:
        return "Rigid pose, no spring simulation"
    spring = re.fullmatch(r"VRM 弹簧物理（静止 (\d+) 帧 \+ 摆姿后 (\d+) 帧）", mode)
    if spring:
        return f"VRM springs ({spring[1]} settle + {spring[2]} post-pose frames)"
    return mode.encode("ascii", "backslashreplace").decode("ascii")


def _captions(pose, count, deepest, minimum, mode, zh, marker_count=None):
    if not zh:
        pose = pose.encode("ascii", "backslashreplace").decode("ascii")
        axes = {"front": "A: +X view", "side": "B: side view", "back": "C: -X view"}
        legend = (f"No markers at >= {minimum} mm. Gray: hair. Blue: torso."
                  if marker_count == 0 else
                  f"Red: penetration >= {minimum} mm (X-ray). Yellow: depth ruler. Gray: hair. Blue: torso.")
        lines = (
            f"{pose}: {count} penetrating vertices, deepest {deepest} mm",
            legend,
            f"Mode: {_ascii_mode(mode)}. Spring metrics: spring_node/penetrate.mjs.",
        )
        return axes, lines
    axes = {"front": "视 A · +X 侧", "side": "视 B · 侧面", "back": "视 C · −X 侧"}
    angle = pose.replace("Head:", "").replace("X", "°")
    legend = (f"无达标标记（≥{minimum}mm）；灰=发件，蓝=上衣+手袖"
              if marker_count == 0 else
              f"红球=穿透点（越大越深，仅标 ≥{minimum}mm）；黄尺=最深点 {deepest}mm；"
              "灰=发件，蓝=上衣+手袖；红点走 X 光叠加（否则被壳挡住）")
    lines = (
        f"低头 {angle} · 发丝扎进躯干：{count} 个顶点，最深 {deepest} mm",
        legend,
        f"口径：{mode}。弹簧数另见 spring_node/penetrate.mjs / ADR 二十.177",
    )
    return axes, lines


def _unique_fields(pairs):
    doc = {}
    for key, value in pairs:
        if key in doc:
            raise ValueError(f"duplicate receipt field: {key}")
        doc[key] = value
    return doc


def _has_alpha(image):
    return "A" in image.getbands() or "transparency" in image.info


def verify_delivery(outdir, run_id):
    """验收当前 READY 的精确批次，只读 canonical 文件，不用根目录兼容图兜底。"""
    if not re.fullmatch(r"run-[A-Za-z0-9_-]{1,64}", run_id):
        raise ValueError("invalid expected run_id")
    out = Path(outdir).resolve(strict=True)
    receipt = out / "pen_delivery.json"
    if receipt.resolve(strict=True) != receipt or not receipt.is_file():
        raise ValueError("pen_delivery.json must be a direct file")
    doc = read_json(receipt, object_pairs_hook=_unique_fields)
    if not isinstance(doc, dict) or type(doc.get("schema_version")) is not int or doc["schema_version"] != 1:
        raise ValueError("unsupported delivery schema")
    if doc.get("status") != "READY":
        raise ValueError(f"delivery not READY: {doc.get('status')}")
    if doc.get("run_id") != run_id:
        raise ValueError(f"run_id mismatch: expected {run_id}, found {doc.get('run_id')}")
    rel = f".pen-runs/{run_id}"
    if doc.get("run_dir") != rel:
        raise ValueError(f"noncanonical run_dir, expected {rel}")
    names = tuple(f"pen_{layer}{v}.png" for v in _VIEWS for layer in ("", "marks_")) + (_SHEET_FILE,)
    files = doc.get("files")
    if not isinstance(files, dict) or set(files) != set(names):
        raise ValueError("files must contain exactly the seven delivery PNGs")
    size = None
    for name in names:
        record = files[name]
        canonical = f"{rel}/{name}"
        if not isinstance(record, dict) or record.get("path") != canonical:
            raise ValueError(f"{name}: noncanonical path, expected {canonical}")
        expected = record.get("sha256")
        if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise ValueError(f"{name}: invalid SHA-256")
        path = out / canonical
        if not path.is_file():
            raise ValueError(f"{name}: missing batch file")
        if path.resolve(strict=True) != path:
            raise ValueError(f"{name}: batch file path resolves outside the canonical path")
        if sha256_file(path) != expected:
            raise ValueError(f"{name}: SHA-256 mismatch")
        try:
            with Image.open(path, formats=("PNG",)) as image:
                image.load()
                if name.startswith("pen_marks_") and not _has_alpha(image):
                    raise ValueError(f"{name}: marker layer has no alpha/transparency")
                if size is None:
                    size = image.size
                target = (len(_VIEWS) * size[0], size[1] + _CAPTION_HEIGHT) if name == _SHEET_FILE else size
                if image.size != target:
                    raise ValueError(f"{name}: size {image.size}, expected {target}")
        except (OSError, Image.DecompressionBombError) as exc:
            raise ValueError(f"{name}: invalid PNG: {exc}") from exc
    # 发布者可能在解码期间启动下一轮，不能把上一轮回报为当前 READY。
    if read_json(receipt, object_pairs_hook=_unique_fields) != doc:
        raise ValueError("delivery receipt changed during verification")
    return dict(status="READY", run_id=run_id, files=files)


def _verify_main(argv):
    parser = argparse.ArgumentParser(prog="tools/viewer/make_pen_sheet.py --verify-delivery",
                                     description="Verify the current canonical batch without modifying it.")
    parser.add_argument("outdir")
    parser.add_argument("run_id", help="Expected ID from PENSHOT_READY, not a previous last_ready.")
    args = parser.parse_args(argv)
    try:
        result = verify_delivery(args.outdir, args.run_id)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"PENSHOT_FAIL {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


def main():
    if sys.argv[1:2] == ["--verify-delivery"]:
        return _verify_main(sys.argv[2:])
    parser = argparse.ArgumentParser(description=__doc__,
                                     epilog="Verify a published batch: --verify-delivery OUTDIR RUN_ID")
    for key in ("outdir", "pose", "n_inside", "dmax", "min_mm"):
        parser.add_argument(key)
    parser.add_argument("mode", nargs="?", default=_RIGID_MODE)
    parser.add_argument("--require-complete", action="store_true",
                        help="Require all three views and their overlays at a common size.")
    parser.add_argument("--marker-count", type=int, help="Number of penetration markers actually requested.")
    args = parser.parse_args()
    if args.marker_count is not None and args.marker_count < 0:
        parser.error("--marker-count must be nonnegative")
    outdir = args.outdir
    all_views = _VIEWS
    if args.require_complete:
        missing = [name for v in all_views for name in (f"pen_{v}.png", f"pen_marks_{v}.png")
                   if not os.path.isfile(os.path.join(outdir, name))]
        if missing:
            print("PENSHOT_FAIL missing render(s): " + ", ".join(missing), file=sys.stderr)
            return 2
    views = [v for v in all_views if os.path.isfile(os.path.join(outdir, f"pen_{v}.png"))]
    if not views:
        print("PENSHOT_FAIL no base views to compose", file=sys.stderr)
        return 2
    ims = []
    formats = ("PNG",) if args.require_complete else None
    for v in views:
        name = f"pen_{v}.png"
        with Image.open(os.path.join(outdir, name), formats=formats) as src:
            base = src.convert("RGB")
        if args.require_complete and ims and base.size != ims[0].size:
            print(f"PENSHOT_FAIL {name} size {base.size}; expected {ims[0].size}", file=sys.stderr)
            return 2
        mp = os.path.join(outdir, "pen_marks_%s.png" % v)
        if os.path.exists(mp):
            with Image.open(mp, formats=formats) as src:
                if args.require_complete and not _has_alpha(src):
                    print(f"PENSHOT_FAIL {os.path.basename(mp)}: no alpha/transparency", file=sys.stderr)
                    return 2
                mk = src.convert("RGBA")
            if mk.size != base.size:
                print(f"PENSHOT_FAIL {os.path.basename(mp)} size {mk.size}; "
                      f"expected {base.size}", file=sys.stderr)
                return 2
            # 标记层 85% 叠上去：既保留发丝明暗，又能看见壳内的红点
            mk.putalpha(mk.getchannel("A").point(lambda a: int(a * 0.85)))
            base = Image.alpha_composite(base.convert("RGBA"), mk).convert("RGB")
        ims.append(base)
    w, h = ims[0].size
    cap = _CAPTION_HEIGHT
    sheet = Image.new("RGB", (w * len(ims), h + cap), (250, 250, 252))
    for k, im in enumerate(ims):
        sheet.paste(im, (k * w, 0))
    d = ImageDraw.Draw(sheet)
    d.line([(0, h + 1), (sheet.width, h + 1)], fill=(200, 200, 205), width=2)
    f_big, f_small, zh = _caption_fonts()
    axes, (head, sub, sub2) = _captions(args.pose, args.n_inside, args.dmax, args.min_mm, args.mode, zh, args.marker_count)
    for k, v in enumerate(views):
        # 只按相机轴向标，不猜前后。
        d.text((k * w + 12, 8), axes[v], font=f_small, fill=(40, 40, 48))
    d.text((18, h + 14), head, font=f_big, fill=(28, 28, 32))
    d.text((18, h + 52), sub, font=f_small, fill=(70, 70, 78))
    d.text((18, h + 80), sub2, font=f_small, fill=(120, 120, 130))
    out = os.path.join(outdir, _SHEET_FILE)
    # 不让中断或写盘错误把旧交付件换成截断的 PNG。
    with tempfile.TemporaryDirectory(prefix=".pen-sheet-", dir=outdir) as staging:
        partial = os.path.join(staging, _SHEET_FILE)
        sheet.save(partial)
        atomic_write_bytes(out, Path(partial).read_bytes())
    print("SHEET", out)
    return 0


if __name__ == "__main__":
    ensure_utf8_stdio()
    sys.exit(main())
