# -*- coding: utf-8 -*-
"""test_shell_slice.py — 钉住「按壳清单指纹切件」的三条底线。

1. 0.1mm 焊后按 3D 连通块分壳（两个分离四边形 = 两壳）；
2. 面数并列时 Sxx 序号不可靠，匹配必须走 (面数, 质心) 指纹；
3. 切出的组 OBJ 面数守恒，且 UV 索引不丢。
"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import shell_slice as s  # noqa: E402

OBJ = """\
mtllib x.mtl
v 0 0 0
v 1 0 0
v 1 1 0
v 0 1 0
v 2 0 0
v 3 0 0
v 3 1 0
v 2 1 0
vt 0 0
vt 1 0
vt 1 1
vt 0 1
usemtl m
f 1/1 2/2 3/3 4/4
f 5/1 6/2 7/3 8/4
"""

ROWS = [["编号", "组", "面数", "质心X", "质心Y", "质心Z"],
        ["S00", "A", 1, 50.0, 50.0, 0.0],
        ["S01", "B", 1, 250.0, 50.0, 0.0]]


def _write(tmp: Path):
    p = tmp / "two.obj"
    p.write_text(OBJ, encoding="utf-8")
    return p


def test_两个壳分开且指纹能区分并列面数():
    with tempfile.TemporaryDirectory() as d:
        p = _write(Path(d))
        obj = s.read_obj(str(p))
        shells, _, _ = s.shell_stats(obj["verts"], obj["faces"])
        assert sorted(x["faces"] for x in shells) == [1, 1]
        assert sorted(round(x["cx"] * 100, 1) for x in shells) == [50.0, 250.0]
        table, _, _, _ = s.match_shells(obj, ROWS)
        assert table["S00"]["cx"] * 100 == 50.0
        assert table["S01"]["cx"] * 100 == 250.0


def test_切片面守恒且uv保留():
    with tempfile.TemporaryDirectory() as d:
        p = _write(Path(d))
        sheet = Path(d) / "sheet.json"
        sheet.write_text(json.dumps({"sheets": [{"columns": ROWS[0], "data": ROWS[1:]}]}),
                         encoding="utf-8")
        out = Path(d) / "out"
        rc = s.main(["shell_slice.py", str(p), "--sheet", str(sheet),
                     "--groups", "A,B", "--outdir", str(out),
                     "--json", str(out / "manifest.json")])
        assert rc == 0
        man = json.loads((out / "manifest.json").read_text())
        assert man["p1"]["ok"] and man["p1"]["group_faces"] == 2
        a = s.read_obj(str(out / "A.obj"))
        assert len(a["faces"]) == 1 and a["vts"] and a["faces"][0][0].split("/")[1] == "1"


def main():
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn()
        print(f"ok  {fn.__name__}")
    print(f"\nshell_slice 判据 {len(fns)} 项全过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
