"""baseline_store 单测：稳定哈希、env_hash、record/get、compare_entry。"""
import tempfile
from pathlib import Path
import paths

import numpy as np

from infrastructure.reports import baseline_store as B
from view import view_selfcheck as V
from tools.viewer import edge_diff as E
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


def _require_fixture():
    """these two tests need real masks under reports/fixtures（280MB，料不进库）。

    只查目录存在不够：CI 上 manifest/sidecar 入了库、PNG mask 未入（大件料），
    目录在但图缺 → record_views 回 missing 而不是跳过。必须查真实 mask 文件。
    """
    fx = paths.fixture_root("pose_std_left1024")
    masks = V.resolve_views(fx)[0] if fx.exists() else {}
    need = ("front", "back", "right")
    if not all(k in masks and Path(masks[k]).is_file() for k in need):
        missing = [k for k in need if k not in masks or not Path(masks[k]).is_file()]
        print(f"跳过（不算通过）：{fx} 缺 mask {missing}（大件料不进库）")
        raise __import__("unittest").SkipTest("缺 fixtures/shots/pose_std_left1024 的 PNG mask")


def test_stable_hash_ignores_float_jitter():
    a = B.stable_hash({"x": 1.00001, "y": [2.00002]})
    b = B.stable_hash({"x": 1.00000, "y": [2.00000]})
    assert a == b


def test_env_from_sidecar():
    side = {"pose_hash": "abc", "engine": "EEVEE", "resolution": [1024, 1024],
            "seed": 0, "blender_version": "5.2.5-alpha"}
    assert B.env_from_sidecar(side) == B.env_hash("EEVEE", 1024, 1024, 0, "abc", "5.2")
    assert B.major_blender("5.2.5-alpha") == "5.2"


def test_env_from_sidecar_no_armature():
    """无骨架件：pose_state=no_armature 用固定占位；缺 state 的仍必须拒绝（不猜）。"""
    side = {"pose_hash": None, "pose_state": "no_armature", "engine": "EEVEE",
            "resolution": [1024, 1024], "seed": 0, "blender_version": "5.2.5"}
    assert B.env_from_sidecar(side) == B.env_hash("EEVEE", 1024, 1024, 0, "no_armature", "5.2")
    bad = dict(side, pose_state=None)
    try:
        B.env_from_sidecar(bad)
    except SystemExit as e:
        assert "缺 pose_hash" in str(e.code)
    else:
        raise AssertionError("缺 pose_state 时不应推导 env")


def test_env_hash_deterministic():
    assert B.env_hash("EEVEE", 1024, 1024, 1, "abc") == B.env_hash("EEVEE", 1024, 1024, 1, "abc")
    assert B.env_hash("EEVEE", 2048, 1024, 1, "abc") != B.env_hash("EEVEE", 1024, 1024, 1, "abc")


def test_record_and_get():
    _require_fixture()
    shots = paths.fixture_root("pose_std_left1024")
    with tempfile.TemporaryDirectory() as td:
        store = Path(td) / "baseline_edges.json"
        res = B.record_views(store, "pose_std_base", shots, "envX", "poseY",
                             "user", ["front", "back", "right"], floor=2, note="initial")
        assert res == {"front": "ok", "back": "ok", "right": "ok"}, res
        doc = B.load_store(store)
        ent = B.get_entry(doc, "pose_std_base", "front", "envX")
        assert ent and ent["approved_by"] == "user" and ent["height"] == 1024
        assert ent["approval_note"] == "initial"
        masks, _, _ = V.resolve_views(shots)
        m = B.compare_entry(ent, V.load_mask(masks["front"]))

        def _arr(v):
            return np.array([np.nan if x is None else float(x) for x in v])
        assert m["max_edge_dev_px"] == 0 and m["verdict"] == "PASS"


def test_duplicate_requires_force():
    _require_fixture()
    shots = paths.fixture_root("pose_std_left1024")
    with tempfile.TemporaryDirectory() as td:
        store = Path(td) / "b.json"
        B.record_views(store, "a", shots, "e", "p", "u", ["front"], note="initial")
        r2 = B.record_views(store, "a", shots, "e", "p", "u2", ["front"], note="same")
        assert r2 == {"front": "exists"}
        r3 = B.record_views(store, "a", shots, "e", "p2", "u3", ["front"], force=True, note="re-approve")
        assert r3 == {"front": "ok"}
        assert B.get_entry(B.load_store(store), "a", "front", "e")["pose_hash"] == "p2"


def test_view_signature_requires_match():
    """方向签名是 env_hash 的加法：旧 entry 无签名兼容，新 entry 有签名必须匹配。"""
    _require_fixture()
    shots = paths.fixture_root("pose_std_left1024")
    side = {"pose_hash": "abc", "engine": "EEVEE", "resolution": [1024, 1024],
            "seed": 0, "blender_version": "5.2.5", "front_dir": [0, -1, 0],
            "cams": {"front": [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]}}
    sig = B.view_signature_from_sidecar(side)
    assert sig and len(sig) == 16
    # spec 的具名 cams 与 legacy 的 16-float 必须归一化成同一个签名
    spec_side = {**side, "cams": {"front": {
        "ortho_scale": 1.0, "loc": [0, 0, 0],
        "matrix": side["cams"]["front"]}}}
    assert B.view_signature_from_sidecar(spec_side) == sig
    with tempfile.TemporaryDirectory() as td:
        store = Path(td) / "b.json"
        B.record_views(store, "a", shots, "e", "p", "u", ["front"], note="sig",
                       view_signature=sig)
        doc = B.load_store(store)
        assert B.get_entry(doc, "a", "front", "e", sig)
        assert B.get_entry(doc, "a", "front", "e", "wrong") is None
        # 旧 entry 无签名：仍可读
        B.record_views(store, "old", shots, "e", "p", "u", ["front"], note="legacy")
        assert B.get_entry(B.load_store(store), "old", "front", "e", sig)


if __name__ == "__main__":
    import sys
    # record_views / compare_entry 要吃 fixtures/shots 里的真 mask（280MB，料不进库）。
    # 没有这批件的机器（CI 只 clone 三仓）上必红，红的是「这机器没有」，不是判据坏了：
    # 走仓里的 fail-closed 口径「跳过（不算通过）」——testrun 会记 ENV，不会混进 PASS。
    _fx = paths.fixture_root("pose_std_left1024")
    if not _fx.exists():
        print(f"跳过（不算通过）：缺 {_fx}（大件料不进库）")
        raise SystemExit(0)
    test_stable_hash_ignores_float_jitter()
    test_env_from_sidecar()
    test_env_hash_deterministic()
    test_record_and_get()
    test_duplicate_requires_force()
    test_view_signature_requires_match()
    print("test_baseline_store 6/6 ok")
    raise SystemExit(emit_rc(0))
