# -*- coding: utf-8 -*-
"""test_g1gate_freeze.py — S3 白模判定随读数固化（R41-F2）

**它钉什么**：
  ① `tools/asset/manifest.py --g1gate` 单传 = 外科式写 `checks.g1gate`：files 指针、bind、
     known_limits、stage 一字不动（不许走整份重建把指针洗成 null）；
  ② g1gate 报告的必需字段护栏：缺 verdict/rc/g1gate_rev 等 → rc≠0 且 asset.json 不变；
  ③ `--outfit` 子块：单传写进 `files.outfits.<服装>.checks.g1gate`，顶层 checks 不混写；
  ④ `status_scan` 对已到 S4+ 却无 `checks.g1gate` 的资产报 `G1GATE_NOT_FROZEN`（黄）；
  ⑤ 版本一致不报漂移、版本不符报 `RULE_REV_OLD`（与 glb_gate 同款）。

背景（R41 锐评）：g1gate 的 verdict 此前只进 stdout/--json，manifest 与 status_scan
零消费——S4 开绑入口没有机器证据「S3 已过」，全靠人记得先跑。

跑法：`python _rigcheck\\test_g1gate_freeze.py`（或 `run.py selftest --only g1gate_freeze`）
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
PY = sys.executable
sys.path.insert(0, str(HERE))
from rigcheck_util import ensure_utf8_stdio, rule_rev  # noqa: E402
from infrastructure.registry.status_scan import scan_asset  # noqa: E402
ensure_utf8_stdio()

FAILS = []


def check(name, got, want):
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


def check_true(name, cond, detail=""):
    if not cond:
        FAILS.append(f"{name}: 条件不成立 {detail}")


def _s3(sha="e" * 16):
    return {
        "file": "白模/x.obj", "src_sha": sha, "g1gate_rev": rule_rev("g1gate"),
        "ext": ".obj", "readouts": {"verts": 100, "faces": 50},
        "verdict": "PASS_WITH_LIMITS", "rc": 0,
        "checks": [
            {"code": "WELD_OK", "level": "PASS", "detail": "焊后 1 块", "action": ""},
            {"code": "UV_ABSENT", "level": "PASS_WITH_LIMITS", "detail": "零 vt", "action": "G2 网页 UV 网页展 UV"},
        ],
    }


def _asset(stage="S4", outfit=False):
    doc = {
        "asset": "作品-角色", "kind": "character", "generated": "2026-12-04T00:00:00",
        "files": {"glb": "keep/me.glb", "blend": "keep/me.blend", "stage": stage},
        "bind": "ok", "known_limits": [{"note": "旧限制"}],
        "checks": {"glb_gate": {"verdict": "PASS", "findings": []}},
    }
    if outfit:
        doc["files"]["outfits"] = {"校服": {"glb": "o/c.glb", "stage": "S5"}}
    return doc


def run_manifest(ad: Path, *extra):
    aj = ad / "asset.json"
    cmd = [PY, str(HERE / "tools/asset/manifest.py"), "--asset", "作品-角色", "--out", str(aj)] + list(extra)
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return p, aj


# ── ① 单传 --g1gate：外科式，指针/限制/阶段不动 ──
with tempfile.TemporaryDirectory() as td:
    ad = Path(td) / "作品-角色"
    ad.mkdir()
    before = _asset()
    aj = ad / "asset.json"
    aj.write_text(json.dumps(before, ensure_ascii=False, indent=2), encoding="utf-8")
    s3p = ad / "s3.json"
    s3p.write_text(json.dumps(_s3(), ensure_ascii=False), encoding="utf-8")
    p, aj = run_manifest(ad, "--g1gate", str(s3p))
    check("单传rc", p.returncode, 0)
    doc = json.loads(aj.read_text(encoding="utf-8"))
    check("files原样", doc["files"], before["files"])
    check("bind原样", doc["bind"], "ok")
    check("known_limits原样", doc["known_limits"], before["known_limits"])
    blk = (doc.get("checks") or {}).get("g1gate") or {}
    check("verdict", blk.get("verdict"), "PASS_WITH_LIMITS")
    check("tool_rev", blk.get("tool_rev"), rule_rev("g1gate"))
    check("src_sha256", blk.get("src_sha256"), "e" * 16)
    check("非PASS行只留1条", len(blk.get("checks") or []), 1)
    check("glb_gate不被洗", (doc["checks"].get("glb_gate") or {}).get("verdict"), "PASS")

# ── ② 必需字段护栏：缺 verdict → 拒绝且 asset.json 不变 ──
with tempfile.TemporaryDirectory() as td:
    ad = Path(td) / "作品-角色"
    ad.mkdir()
    aj = ad / "asset.json"
    aj.write_text(json.dumps(_asset(), ensure_ascii=False, indent=2), encoding="utf-8")
    raw = aj.read_text(encoding="utf-8")
    bad = _s3()
    del bad["verdict"]
    s3p = ad / "bad.json"
    s3p.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    p, aj = run_manifest(ad, "--g1gate", str(s3p))
    check_true("缺verdict拒绝", p.returncode != 0)
    check("缺字段不改盘", aj.read_text(encoding="utf-8"), raw)

# ── ③ --outfit 子块：顶层 checks 不混写 ──
with tempfile.TemporaryDirectory() as td:
    ad = Path(td) / "作品-角色"
    ad.mkdir()
    aj = ad / "asset.json"
    aj.write_text(json.dumps(_asset(outfit=True), ensure_ascii=False, indent=2), encoding="utf-8")
    s3p = ad / "s3.json"
    s3p.write_text(json.dumps(_s3(), ensure_ascii=False), encoding="utf-8")
    p, aj = run_manifest(ad, "--g1gate", str(s3p), "--outfit", "校服")
    check("outfit单传rc", p.returncode, 0)
    doc = json.loads(aj.read_text(encoding="utf-8"))
    _ob = (doc["files"].get("outfits") or {}).get("校服") or {}
    check("outfit子块写入",
          ((_ob.get("checks") or {}).get("g1gate") or {}).get("verdict"),
          "PASS_WITH_LIMITS")
    check_true("顶层不混写", "g1gate" not in (doc.get("checks") or {}))


# ── ④/⑤ status_scan：缺失黄旗、版本一致不报、版本不符报旧 ──
def flags_for(doc):
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        ad = root / "假资产"
        ad.mkdir()
        (ad / "asset.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        rec = scan_asset(root, ad)
        return [f["code"] for f in rec.get("flags") or []]


check_true("S4缺g1gate⇒G1GATE_NOT_FROZEN", "G1GATE_NOT_FROZEN" in flags_for(_asset()))
check_true("S3缺g1gate不报（未到S4）",
           "G1GATE_NOT_FROZEN" not in flags_for(_asset(stage="S3")))
_ok = _asset()
_ok["checks"]["g1gate"] = {"verdict": "PASS", "findings": [], "tool_rev": rule_rev("g1gate")}
check_true("版本一致不报RULE_REV_OLD", "RULE_REV_OLD" not in flags_for(_ok))
_old = _asset()
_old["checks"]["g1gate"] = {"verdict": "PASS", "findings": [], "tool_rev": "1999-01-01"}
check_true("版本不符⇒RULE_REV_OLD", "RULE_REV_OLD" in flags_for(_old))

if FAILS:
    print("FAIL")
    for f in FAILS:
        print("  -", f)
    sys.exit(1)
print("PASS（18 项：外科式单传 + 必需字段护栏 + outfit 子块 + status 缺失/版本三态）")