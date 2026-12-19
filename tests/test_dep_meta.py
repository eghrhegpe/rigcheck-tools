# -*- coding: utf-8 -*-
"""副挂 meta 协议（dep_meta）的回归测试 —— 2026-12-14。

只测协议本身，不碰 Blender：`dep_meta` 的写入/校验是纯 stdlib，
指纹计算那一层需要 bpy，用一个假对象验「取不到就报错、不编默认值」。
"""
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from diagnostics.probes import dep_meta as D  # noqa: E402

ROWS = [{"f": 1, "depth": 0.0, "n": 0}, {"f": 2, "depth": 4.473, "n": 12}]
SHA = "a" * 64


def _stat(rows=ROWS):
    return {"frames": len(rows), "nonzero_frames": sum(1 for r in rows if r["n"] > 0),
            "depth_max": max(r["depth"] for r in rows), "threshold_mm": 1.0}


def _sample(rows=ROWS):
    return {"frames": [rows[0]["f"], rows[-1]["f"]], "stride": 1, "space": "object_local"}


def _write(tmp, rows=ROWS, **kw):
    p = Path(tmp) / "dep_t.json"
    a = dict(rest_sha=SHA, edge_set_sha=SHA, unit="mm", stat=_stat(rows), sample=_sample(rows))
    a.update(kw)
    D.write_dep(rows, p, **a)
    return p


def test_main_stays_list_and_meta_matches():
    with tempfile.TemporaryDirectory() as td:
        p = _write(td)
        data = p.read_bytes()
        rows = json.loads(data)
        assert isinstance(rows, list), "主文件必须是纯数组，否则四个读者全断"
        assert rows[0]["f"] == 1 and "depth" in rows[0]
        meta = json.loads(D.meta_path_for(p).read_text(encoding="utf-8"))
        assert meta["schema_version"] == "v2"
        assert meta["data_sha256"] == hashlib.sha256(data).hexdigest()
        assert D.inspect_pair(p)["status"] == D.PASS


def test_legacy_reader_path_untouched():
    """四个读取方的写法：json.load → 逐行取 depth/n。加了 meta 之后必须照旧能跑。"""
    with tempfile.TemporaryDirectory() as td:
        p = _write(td)
        rows = json.loads(p.read_text(encoding="utf-8"))
        mx = max(r["depth"] for r in rows)
        n = sum(r["n"] for r in rows)
        assert (mx, n) == (4.473, 12)


def test_tampered_main_invalidates_meta():
    with tempfile.TemporaryDirectory() as td:
        p = _write(td)
        p.write_text(json.dumps([{"f": 1, "depth": 9.9, "n": 3}], indent=1), encoding="utf-8")
        r = D.inspect_pair(p)
        assert r["status"] == D.FAIL and "脱钩" in " ".join(r["reasons"]), r


def test_interrupted_write_leaves_no_valid_pair():
    """主文件换了、meta 没来得及换（或反之）—— 只能判红，不许读成有效。"""
    with tempfile.TemporaryDirectory() as td:
        p = _write(td)
        # 情形一：新主文件 + 旧 meta
        p.write_text(D.dumps_rows(ROWS + [{"f": 3, "depth": 1.0, "n": 1}]).decode(), encoding="utf-8")
        assert D.inspect_pair(p)["status"] == D.FAIL
        # 情形二：只有 meta（主文件还没落盘）
        p.unlink()
        assert D.inspect_pair(p)["status"] == D.FAIL


def test_legacy_whitelist_is_exact():
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "dep_old.json"
        p.write_bytes(D.dumps_rows(ROWS))
        sha = D.sha256_file(p)
        assert D.inspect_pair(p, {"dep_old.json": sha})["status"] == D.LEGACY
        # 内容一变就不再命中白名单
        p.write_bytes(D.dumps_rows(ROWS[:1]))
        r = D.inspect_pair(p, {"dep_old.json": sha})
        assert r["status"] == D.FAIL and "已变" in " ".join(r["reasons"]), r
        # 不在白名单、也没有 meta
        p2 = Path(td) / "dep_new.json"
        p2.write_bytes(D.dumps_rows(ROWS))
        assert D.inspect_pair(p2, {})["status"] == D.FAIL


def test_negative_cases():
    cases = [
        ("未知版本", {"schema_version": "v9"}, "schema_version"),
        ("坏指纹", {"data_sha256": "zz"}, "data_sha256"),
        ("rest 坏", {"rest_sha": "x"}, "rest_sha"),
        ("edge 坏", {"edge_set_sha": "x"}, "edge_set_sha"),
        ("单位", {"unit": "px"}, "unit"),
        ("stat 缺键", {"stat": {"frames": 2}}, "stat"),
        ("stat 越界", {"stat": {"frames": 2, "nonzero_frames": 5, "depth_max": 1.0, "threshold_mm": 1.0}}, "nonzero_frames"),
        ("stat 类型", {"stat": {"frames": "2", "nonzero_frames": 0, "depth_max": 1.0, "threshold_mm": 1.0}}, "整数"),
        ("sample 缺键", {"sample": {"frames": [1, 2]}}, "sample"),
        ("sample 逆序", {"sample": {"frames": [5, 1], "stride": 1, "space": "x"}}, "起点"),
        ("sample stride", {"sample": {"frames": [1, 5], "stride": 0, "space": "x"}}, "stride"),
    ]
    for name, patch, want in cases:
        with tempfile.TemporaryDirectory() as td:
            p = _write(td)
            mp = D.meta_path_for(p)
            meta = json.loads(mp.read_text(encoding="utf-8"))
            meta.update(patch)
            mp.write_text(json.dumps(meta), encoding="utf-8")
            r = D.inspect_pair(p)
            assert r["status"] == D.FAIL, (name, r)
            assert want in " ".join(r["reasons"]), (name, r["reasons"])
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / "dep_x.meta.json").write_text("{}", encoding="utf-8")
        r = D.inspect_pair(Path(td) / "dep_x.json")
        assert r["status"] == D.FAIL and "孤立" in " ".join(r["reasons"]), r


def test_no_default_fingerprints():
    """取不到几何就报错，不许写一份「看起来完整」的 meta。"""
    for objs, arm in (([], object()), ([object()], None)):
        try:
            D.rest_and_edge_hashes(objs, arm)
        except ValueError:
            continue
        raise AssertionError("空输入必须抛 ValueError，不许用默认值兜")


def test_writers_call_dep_meta():
    """生产者必须真的接上：两个 writer 都要写主文件 + meta，不许只留旧的裸 dump。"""
    root = Path(__file__).resolve().parents[1]
    for name in ("skirt_depth_frames.py", "skirt_pose_frames.py"):
        src = (root / "skirt" / name).read_text(encoding="utf-8")
        assert "write_dep(" in src, "%s 没接 dep_meta" % name
        assert "rest_and_edge_hashes(" in src, "%s 没算指纹" % name
        assert "json.dump(rows" not in src, "%s 还留着裸 dump（会写出无 meta 的读数）" % name

if __name__ == "__main__":
    fns = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    bad = 0
    for n, f in fns:
        try:
            f()
        except Exception as e:  # noqa: BLE001
            bad += 1
            print("FAIL %s: %s" % (n, e))
    print("DEP_META %d/%d" % (len(fns) - bad, len(fns)))
    sys.exit(1 if bad else 0)
