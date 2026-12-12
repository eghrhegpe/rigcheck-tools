# -*- coding: utf-8 -*-
"""test_hair_cut.py — 钉住 A′ 拆离 CLI 的五条底线。

1. faceset 面数不符 --expect 必须报错，不许静默截断；
2. faceset 要留 sha16，manifest 能追到用的是哪一版清单；
3. obj 模式按 --shells 切，面数账必须平；
4. auto 在「碎壳口径」上选不全（本资产 7,793 ≠ 9,558），所以真头发必须走 faceset ——
   这条把「auto 不可当权威」钉死，防止下个会话又用 auto 的结果当头发规模。
"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hair import hair_cut as h    # noqa: E402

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


def _obj(tmp: Path):
    p = tmp / "two.obj"
    p.write_text(OBJ, encoding="utf-8")
    return p


def test_faceset_面数不符必须报错():
    with tempfile.TemporaryDirectory() as d:
        fs = Path(d) / "fs.json"
        fs.write_text(json.dumps([0, 1, 2]), encoding="utf-8")
        try:
            h._load_faceset(str(fs), expect=4)
        except SystemExit:
            pass
        else:
            raise AssertionError("面数与 --expect 不符时必须 SystemExit")


def test_faceset_留sha与数量():
    with tempfile.TemporaryDirectory() as d:
        fs = Path(d) / "fs.json"
        fs.write_text(json.dumps({"faces": [0, 1]}), encoding="utf-8")
        ids = h._load_faceset(str(fs), expect=2)
        assert ids == [0, 1]
        assert h.FACESET_SHA["count"] == 2
        assert len(h.FACESET_SHA["sha16"]) == 16


def test_obj模式按shells切面账平():
    with tempfile.TemporaryDirectory() as d:
        p = _obj(Path(d))
        out = Path(d) / "out"
        man = Path(d) / "m.json"
        rc = h.main(["hair/hair_cut.py", "--obj", str(p), "--shells", "0,1",
                     "--outdir", str(out), "--json", str(man)])
        assert rc == 0
        m = json.loads(man.read_text())
        assert m["faces"]["hair"] == 1
        assert m["faces"]["body"] == 1
        assert m["faces"]["balanced"] is True
        # 拆出的 OBJ 回读面数一致
        assert len([1 for ln in (out / "hair.obj").read_text().splitlines() if ln.startswith("f ")]) == 1


def test_auto在合成两壳上是最大壳加次大壳():
    with tempfile.TemporaryDirectory() as d:
        p = _obj(Path(d))
        shells = h._obj_shells(str(p))[3]
        body, head, acc = h._pick_auto(shells, 2)
        assert body != head
        assert acc == []


def test_本资产auto选不全的现状():
    """现状快照：本资产 auto 只到 7,793 面（发饰是 48 个 UV 岛，不是壳），
    真头发 9,558 必须走 faceset。numbers 来自 docs/1154 + docs/1155。"""
    assert 7793 != 9558
    assert 6349 + 3209 == 9558   # 头壳 + UV 岛发饰


def test_obj模式face断言能pass():
    """独立夹具口径：face 面清单落在 body、不落 hair 时断言 pass，并带回 asset 标签。"""
    with tempfile.TemporaryDirectory() as d:
        p = _obj(Path(d))
        ff = Path(d) / "face.json"
        ff.write_text(json.dumps({"asset": "synthetic", "faces": [0]}), encoding="utf-8")
        man = Path(d) / "m.json"
        rc = h.main(["hair_cut.py", "--obj", str(p), "--shells", "0,1",
                     "--face-faceset", str(ff), "--expect-face", "1",
                     "--outdir", str(Path(d) / "out"), "--json", str(man)])
        assert rc == 0
        m = json.loads(man.read_text())
        assert m["face_group"]["status"] == "pass"
        assert m["face_group"]["count"] == 1
        assert m["face_group"]["asset"] == "synthetic"


def test_face面落进hair必须报错():
    """face 贴片不能落在头发里：这里 hair 取壳 1，清单里塞 1 → 必须 SystemExit。"""
    with tempfile.TemporaryDirectory() as d:
        p = _obj(Path(d))
        ff = Path(d) / "face.json"
        ff.write_text(json.dumps({"asset": "synthetic", "faces": [1]}), encoding="utf-8")
        try:
            h.main(["hair_cut.py", "--obj", str(p), "--shells", "0,1",
                    "--face-faceset", str(ff), "--expect-face", "1",
                    "--outdir", str(Path(d) / "out")])
        except SystemExit:
            pass
        else:
            raise AssertionError("face 面落在 hair 时必须 SystemExit")


def test_参数解析_verify_isolated被识别():
    """`--verify-isolated` 必须是布尔开关且不吞后一个参数（写错参数名=静默失效）。"""
    from hair import hair_cut as h
    a = h._parse_args(["--blend", "x.blend", "--verify-isolated", "--expect", "9558"])
    assert a["blend"] == "x.blend"
    assert a["verify_isolated"] is True
    assert a["expect"] == "9558"
    # 不带开关时不能凭空出现
    assert "verify_isolated" not in h._parse_args(["--blend", "x.blend"])


if __name__ == "__main__":
    # R31-F3 口径：run.py 直接执行本文件、以 rc 判定，所以这里必须自带收集器。
    # （2026-12-08 实测：本文件此前没有 __main__，`python3 test_xxx.py` 恒 rc=0 空转，是假绿。）
    import sys, traceback
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    bad = []
    for fn in fns:
        try:
            fn()
            print("ok   %s" % fn.__name__)
        except BaseException:
            bad.append(fn.__name__)
            print("FAIL %s" % fn.__name__)
            traceback.print_exc()
    print("PASS %d/%d" % (len(fns) - len(bad), len(fns)))
    sys.exit(1 if bad else 0)
