"""critique_path_fix 的判据测试。

只验三件事：
1. 只改路径、不改证据含义（结构不变量）。
2. 歧义一律拒绝，不猜。
3. `landed` 的 token 级替换必须可逆（换回旧 token 能逐字还原原文）。
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from infrastructure.reports import critique_path_fix as F  # noqa: E402


def _mk(root: Path, files: list[str]) -> Path:
    for rel in files:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("// stub\n", encoding="utf-8")
    return root


def _ledger(findings: list[dict], rounds: int = 1) -> dict:
    return {"rounds": [{"id": "R%d" % i, "findings": findings if i == 0 else []}
                       for i in range(rounds)]}


def test_family_unique():
    tmp_path = Path(tempfile.mkdtemp(prefix="cpf_"))
    _mk(tmp_path, ["_rigcheck/topo/union_find.py"])
    ch, un = F.propose(tmp_path, _ledger([{"id": "R1-F1",
                                          "evidence": ["_rigcheck/union_find.py:12-34"]}]))
    assert [c["to"] for c in ch] == ["_rigcheck/topo/union_find.py:12-34"]
    assert ch[0]["rule"] == "family" and not un


def test_family_ambiguous_refused():
    tmp_path = Path(tempfile.mkdtemp(prefix="cpf_"))
    _mk(tmp_path, ["_rigcheck/a/dup.py", "_rigcheck/b/dup.py"])
    ch, un = F.propose(tmp_path, _ledger([{"id": "R1-F1", "evidence": ["_rigcheck/dup.py"]}]))
    assert ch == [] and len(un) == 1 and un[0]["why"].startswith("歧义")


def test_archive_gen_dir():
    tmp_path = Path(tempfile.mkdtemp(prefix="cpf_"))
    _mk(tmp_path, ["docs/_archive/gen-2/105-x_2026-11-28.md"])
    ch, _ = F.propose(tmp_path, _ledger([{"id": "R1-F1",
                                          "evidence": ["docs/105-x_2026-11-28.md"]}]))
    assert ch[0]["to"] == "docs/_archive/gen-2/105-x_2026-11-28.md"
    assert ch[0]["rule"] == "archive"


def test_existing_path_untouched():
    tmp_path = Path(tempfile.mkdtemp(prefix="cpf_"))
    _mk(tmp_path, ["docs/127-keep.md"])
    ch, un = F.propose(tmp_path, _ledger([{"id": "R1-F1", "evidence": ["docs/127-keep.md"]}]))
    assert ch == [] and un == []


def test_landed_untouched_by_default():
    tmp_path = Path(tempfile.mkdtemp(prefix="cpf_"))
    _mk(tmp_path, ["_rigcheck/tests/t.py"])
    led = _ledger([{"id": "R1-F1", "evidence": [], "landed": "回归 _rigcheck/t.py"}])
    ch, _ = F.propose(tmp_path, led)
    assert ch == []
    lch, _ = F.propose_landed(tmp_path, led)
    assert [c["to"] for c in lch] == ["_rigcheck/tests/t.py"]


def test_landed_replace_is_reversible():
    tmp_path = Path(tempfile.mkdtemp(prefix="cpf_"))
    _mk(tmp_path, ["_rigcheck/tests/t.py"])
    led = _ledger([{"id": "R1-F1", "evidence": [], "landed": "改了 a.py 三点；回归 _rigcheck/t.py 两项"}])
    lch, _ = F.propose_landed(tmp_path, led)
    after = F.apply_landed(led, lch)
    assert after["rounds"][0]["findings"][0]["landed"] == "改了 a.py 三点；回归 _rigcheck/tests/t.py 两项"
    assert F.audit_landed(led, after, lch) == []


def test_audit_landed_catches_prose_change():
    tmp_path = Path(tempfile.mkdtemp(prefix="cpf_"))
    _mk(tmp_path, ["_rigcheck/tests/t.py"])
    led = _ledger([{"id": "R1-F1", "evidence": [], "landed": "回归 _rigcheck/t.py"}])
    lch, _ = F.propose_landed(tmp_path, led)
    after = F.apply_landed(led, lch)
    after["rounds"][0]["findings"][0]["landed"] += "（顺手加了句话）"
    bad = F.audit_landed(led, after, lch)
    assert len(bad) == 1 and "不可逆" in bad[0]


def test_audit_shape_rejects_non_evidence_change():
    tmp_path = Path(tempfile.mkdtemp(prefix="cpf_"))
    led = _ledger([{"id": "R1-F1", "evidence": ["docs/a.md"], "verdict": "CONFIRMED"}])
    after = json.loads(json.dumps(led))
    after["rounds"][0]["findings"][0]["verdict"] = "REJECTED"
    assert any("verdict" in b for b in F.audit_shape(led, after))
    after2 = json.loads(json.dumps(led))
    after2["rounds"][0]["findings"].append({"id": "R1-F2"})
    assert any("findings 数变了" in b for b in F.audit_shape(led, after2))


def test_apply_then_propose_is_idempotent():
    tmp_path = Path(tempfile.mkdtemp(prefix="cpf_"))
    _mk(tmp_path, ["_rigcheck/topo/union_find.py", "docs/_archive/gen-1/9-y.md"])
    led = _ledger([{"id": "R1-F1", "evidence": ["_rigcheck/union_find.py", "docs/9-y.md"]}])
    ch, _ = F.propose(tmp_path, led)
    after = F.apply_changes(led, ch)
    assert F.audit_shape(led, after) == []
    assert F.propose(tmp_path, after) == ([], [])


def test_cross_repo_untouched():
    tmp_path = Path(tempfile.mkdtemp(prefix="cpf_"))
    ch, un = F.propose(tmp_path, _ledger([{"id": "R1-F1",
                                          "evidence": ["../rigcheck-dist/x/蕾娜.glb"]}]))
    assert ch == [] and un[0]["why"].startswith("不属两类")


def test_sunk_core_preferred():
    tmp_path = Path(tempfile.mkdtemp(prefix="cpf_"))
    _mk(tmp_path, ["_rigcheck/core/uv_peek.py", "_rigcheck/tools/uv/uv_peek.py"])
    ch, un = F.propose(tmp_path, _ledger([{"id": "R1-F1",
                                          "evidence": ["_rigcheck/uv/uv_peek.py:12"]}]))
    assert [c["to"] for c in ch] == ["_rigcheck/core/uv_peek.py:12"]
    assert ch[0]["rule"] == "sunk" and not un


def test_sunk_unique_tools_dir():
    tmp_path = Path(tempfile.mkdtemp(prefix="cpf_"))
    _mk(tmp_path, ["_rigcheck/tools/uv/uv_hot_check.py"])
    ch, un = F.propose(tmp_path, _ledger([{"id": "R1-F1",
                                          "evidence": ["_rigcheck/uv/uv_hot_check.py:85"]}]))
    assert [c["to"] for c in ch] == ["_rigcheck/tools/uv/uv_hot_check.py:85"]
    assert ch[0]["rule"] == "sunk" and not un


def test_sunk_ambiguous_refused():
    tmp_path = Path(tempfile.mkdtemp(prefix="cpf_"))
    _mk(tmp_path, ["_rigcheck/tools/a/x.py", "_rigcheck/tools/b/x.py"])
    ch, un = F.propose(tmp_path, _ledger([{"id": "R1-F1",
                                          "evidence": ["_rigcheck/uv/x.py"]}]))
    assert ch == [] and len(un) == 1 and un[0]["why"].startswith("歧义")
