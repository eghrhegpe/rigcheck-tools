# -*- coding: utf-8 -*-
"""dep_contract 闸的验收矩阵（2026-12-14，对应用户给的十行表）。

每个用例在临时树里摆一份读数，跑真 CLI（`main`），只看 rc 与判词。
"""
import io
import json
import sys
import tempfile
import contextlib
from pathlib import Path

R = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(R))
sys.path.insert(0, str(R / "skirt"))

from tools.gate import dep_contract as C  # noqa: E402
from diagnostics.probes import dep_meta as D  # noqa: E402

ROWS = [{"f": 1, "depth": 0.0, "n": 0}, {"f": 2, "depth": 4.473, "n": 12}]
SHA = "b" * 64


def _good(d):
    D.write_dep(ROWS, Path(d) / "dep_a.json", rest_sha=SHA, edge_set_sha=SHA, unit="mm",
                stat={"frames": 2, "nonzero_frames": 1, "depth_max": 4.473, "threshold_mm": 1.0},
                sample={"frames": [1, 2], "stride": 1, "space": "object_local"})


def _run(d, wl=None):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = C.main(["--check", "--root", str(d),
                     "--whitelist", str(wl or Path(d) / "none.json")])
    return rc, buf.getvalue()


def test_full_pair_passes():
    with tempfile.TemporaryDirectory() as d:
        _good(d)
        rc, out = _run(d)
        assert rc == 0 and "1 通过" in out, out


def test_missing_meta_fails():
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "dep_a.json").write_bytes(D.dumps_rows(ROWS))
        rc, out = _run(d)
        assert rc == 1 and "缺旁挂 meta" in out, out


def test_legacy_whitelist_passes_and_is_labelled():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "dep_old.json"
        p.write_bytes(D.dumps_rows(ROWS))
        wl = Path(d) / "wl.json"
        wl.write_text(json.dumps({"legacy": [{"path": "dep_old.json", "sha256": D.sha256_file(p)}]}),
                      encoding="utf-8")
        rc, out = _run(d, wl)
        assert rc == 0 and "LEGACY" in out, out


def test_legacy_changed_fails():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "dep_old.json"
        p.write_bytes(D.dumps_rows(ROWS))
        wl = Path(d) / "wl.json"
        wl.write_text(json.dumps({"legacy": [{"path": "dep_old.json", "sha256": D.sha256_file(p)}]}),
                      encoding="utf-8")
        p.write_bytes(D.dumps_rows(ROWS[:1]))
        rc, out = _run(d, wl)
        assert rc == 1 and "已变" in out, out


def test_tampered_main_fails():
    with tempfile.TemporaryDirectory() as d:
        _good(d)
        (Path(d) / "dep_a.json").write_bytes(D.dumps_rows(ROWS[:1]))
        rc, out = _run(d)
        assert rc == 1 and "脱钩" in out, out


def test_orphan_meta_fails():
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "dep_only.meta.json").write_text("{}", encoding="utf-8")
        rc, out = _run(d)
        assert rc == 1 and "孤立" in out, out


def test_unknown_version_fails():
    with tempfile.TemporaryDirectory() as d:
        _good(d)
        mp = Path(d) / "dep_a.meta.json"
        meta = json.loads(mp.read_text(encoding="utf-8"))
        meta["schema_version"] = "v3"
        mp.write_text(json.dumps(meta), encoding="utf-8")
        rc, out = _run(d)
        assert rc == 1 and "schema_version" in out, out


def test_whitelist_file_itself_is_not_scanned():
    """白名单文件名不能落进 dep_*.json 的通配（否则它自己就要一份 meta）。"""
    names = [p.name for p in C.find_readouts(R)]
    assert not any("legacy" in n for n in names), names


def test_git_tree_enumeration_matches_rglob():
    """git 树用 ls-files 枚举（48s→0.4s）：新增/未跟踪的件都要看得见，被删的不算。"""
    import subprocess
    with tempfile.TemporaryDirectory() as d:
        g = lambda *a: subprocess.run(["git", "-C", d, *a], capture_output=True, text=True)
        g("init", "-q", ".")
        _good(d)
        g("add", "-A")
        assert [p.name for p in C.find_readouts(Path(d))] == ["dep_a.json"], C.find_readouts(Path(d))
        (Path(d) / "dep_b.json").write_text("[]", encoding="utf-8")     # 未跟踪的新件也要判
        assert sorted(p.name for p in C.find_readouts(Path(d))) == ["dep_a.json", "dep_b.json"]
        (Path(d) / "dep_a.json").unlink()                                # index 里还在、盘上没了 → 不判
        assert [p.name for p in C.find_readouts(Path(d))] == ["dep_b.json"]


if __name__ == "__main__":
    fns = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    bad = 0
    for n, f in fns:
        try:
            f()
        except Exception as e:  # noqa: BLE001
            bad += 1
            print("FAIL %s: %s" % (n, e))
    print("DEP_CONTRACT %d/%d" % (len(fns) - bad, len(fns)))
    sys.exit(1 if bad else 0)