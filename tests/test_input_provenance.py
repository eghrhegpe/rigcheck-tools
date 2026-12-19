# -*- coding: utf-8 -*-
"""input_provenance 的判据测试：假绿必须由「输入变了」变成 UNJUDGED。

造的每个场景都对应一次真实事故：
  · 共享 index 里躺着别人的旧暂存 → 按 index 读到的与 HEAD 不同；
  · 工作区被改过又没提交 → 本机绿、干净检出红；
  · HEAD 前进了但没重跑 → 结论不可比。
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from infrastructure.registry import input_provenance as P  # noqa: E402


def _repo() -> Path:
    d = Path(tempfile.mkdtemp(prefix="prov_"))
    subprocess.run(["git", "init", "-q", str(d)], check=True)
    subprocess.run(["git", "-C", str(d), "config", "user.email", "a@b.c"], check=True)
    subprocess.run(["git", "-C", str(d), "config", "user.name", "t"], check=True)
    (d / "data.json").write_text('{"n": 1}\n', encoding="utf-8")
    subprocess.run(["git", "-C", str(d), "add", "data.json"], check=True)
    subprocess.run(["git", "-C", str(d), "commit", "-qm", "c1"], check=True)
    return d


def test_stamp_then_verify_ok():
    d = _repo()
    prov = P.stamp(d, ["data.json"])
    assert prov["head"] and prov["mode"] == "worktree"
    rc, msgs = P.verify(d, prov)
    assert rc == P.OK and not msgs


def test_worktree_edit_is_mismatch():
    d = _repo()
    prov = P.stamp(d, ["data.json"])
    (d / "data.json").write_text('{"n": 2}\n', encoding="utf-8")
    rc, msgs = P.verify(d, prov)
    assert rc == P.MISMATCH and any("内容变了" in m for m in msgs)


def test_head_moved_is_unjudged():
    d = _repo()
    prov = P.stamp(d, ["data.json"])
    subprocess.run(["git", "-C", str(d), "commit", "-qm", "empty", "--allow-empty"], check=True)
    rc, msgs = P.verify(d, prov)
    assert rc == P.UNJUDGED and any("HEAD 已变" in m for m in msgs)


def test_index_mode_reads_staged_snapshot():
    """共享 index 事故的复刻：工作区脏，但按 index 读到的仍是暂存版本。"""
    d = _repo()
    prov_index = P.stamp(d, ["data.json"], mode="index")
    prov_wt = P.stamp(d, ["data.json"])     # 先打工作区指纹，再改盘
    (d / "data.json").write_text('{"n": 3}\n', encoding="utf-8")
    rc, _ = P.verify(d, prov_index)
    assert rc == P.OK                       # index 没动，按 index 读就是同一份字节
    rc2, msgs2 = P.verify(d, prov_wt)
    assert rc2 == P.MISMATCH                # 同一份文件，工作区模式立刻红


def test_index_diverged_from_head_warns():
    d = _repo()
    (d / "data.json").write_text('{"n": 4}\n', encoding="utf-8")
    subprocess.run(["git", "-C", str(d), "add", "data.json"], check=True)
    prov = P.stamp(d, ["data.json"], mode="index")
    rc, msgs = P.verify(d, prov)
    assert rc == P.OK and any("index" in m and "HEAD" in m for m in msgs)


def test_three_readings_differ_reported():
    d = _repo()
    (d / "data.json").write_text('{"n": 5}\n', encoding="utf-8")
    subprocess.run(["git", "-C", str(d), "add", "data.json"], check=True)
    (d / "data.json").write_text('{"n": 6}\n', encoding="utf-8")
    st = P.state(d, "data.json")
    assert len({st["worktree"], st["index"], st["committed"]}) == 3
    assert st["diverged"]


def test_missing_input_is_unjudged():
    d = _repo()
    prov = P.stamp(d, ["nope.json"])
    assert prov["inputs"][0]["sha256"] is None and prov["inputs"][0]["note"]
    rc, msgs = P.verify(d, prov)
    assert rc == P.UNJUDGED and any("不可读" in m for m in msgs)


def test_prov_state_reuses_provenance_six_states():
    """六态口径不另立一份：分类必须与 provenance.probe 同源。"""
    d = _repo()
    assert P.state(d, "data.json")["prov_state"] == "commit-backed"
    (d / "data.json").write_text('{"n": 7}\n', encoding="utf-8")
    assert P.state(d, "data.json")["prov_state"] == "worktree-differs"
    (d / "new.json").write_text("{}\n", encoding="utf-8")
    assert P.state(d, "new.json")["prov_state"] == "untracked"


def test_unknown_mode_refused():
    d = _repo()
    try:
        P.stamp(d, ["data.json"], mode="guess")
    except ValueError:
        return
    raise AssertionError("未知读模式必须抛错，不许默认成工作区")


def test_cli_stamp_and_verify_roundtrip():
    d = _repo()
    out = subprocess.run([sys.executable, "-B", str(HERE.parent / "infrastructure" / "registry" / "input_provenance.py"),
                          "stamp", str(d), "data.json"], capture_output=True, text=True)
    assert out.returncode == 0
    prov = json.loads(out.stdout)
    pf = d / "prov.json"
    pf.write_text(out.stdout, encoding="utf-8")
    ok = subprocess.run([sys.executable, "-B", str(HERE.parent / "infrastructure" / "registry" / "input_provenance.py"),
                         "verify", str(d), str(pf)], capture_output=True, text=True)
    assert ok.returncode == 0 and "VERIFIED" in ok.stdout
    (d / "data.json").write_text('{"n": 9}\n', encoding="utf-8")
    bad = subprocess.run([sys.executable, "-B", str(HERE.parent / "infrastructure" / "registry" / "input_provenance.py"),
                          "verify", str(d), str(pf)], capture_output=True, text=True)
    assert bad.returncode == 1 and "MISMATCH" in bad.stdout