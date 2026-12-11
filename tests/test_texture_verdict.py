# -*- coding: utf-8 -*-
"""test_texture_verdict.py — 贴图观感三态写回（R41-F3 / docs/1007）

表文件名 2026-12-06 起为 S5贴图观感.json；旧名 S3.5检查.json 读侧兼容，见 ⑥ 之后的新用例。

**它钉什么**：
  ① fv_* 三态按钮的写回语义：complete→status pass、suspect/uncertain→status partial，
     但 verdict 保留三态原值（不能把「有嫌疑」与「不确定」压成同一个 partial 后无法区分）；
  ② 写回只改目标项：同表其它项、top-level note / authoritative_source 一字不动；
  ③ 只收 fv_* id（旧版 fourview 汇总项必须拆五项）；非法 state / 服装不符 / 无表都明确拒绝；
  ④ 原子写 + verdict_log 留痕（谁、何时、什么状态）。

跑法：`python _rigcheck\\test_texture_verdict.py`（或 `run.py selftest --only texture_verdict`）
"""
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
import viewer_serve as vs  # noqa: E402
ensure_utf8_stdio()

_ORIG_ASSET_FILE = vs._asset_file
FAILS = []
CHECKS = 0   # 计数在 check/check_true 里累加：别让 PASS 行的手写数字变成又一句假话


def check(name, got, want):
    global CHECKS
    CHECKS += 1
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


def check_true(name, cond, detail=""):
    global CHECKS
    CHECKS += 1
    if not cond:
        FAILS.append(f"{name}: 条件不成立 {detail}")


def _table():
    return {
        "schema": "s35-bridge-check/v1",
        "asset": "作品-角色",
        "outfit": "私服",
        "updated": "2026-12-01",
        "note": "人工确认表",
        "authoritative_source": "私服/x.glb",
        "checks": [
            {"id": "uv_saved", "label": "UV 已生成", "status": "pass", "detail": "vt=100"},
            {"id": "fv_seam_slip", "label": "接缝错位", "status": "missing", "detail": "未做"},
            {"id": "fv_color_shift", "label": "颜色跑位", "status": "missing", "detail": "未做"},
            {"id": "fourview", "label": "旧汇总项", "status": "missing", "detail": "旧版"},
        ],
    }


def _setup(td, table=None):
    ad = Path(td) / "作品-角色"
    ad.mkdir()
    fp = ad / "S5贴图观感.json"
    fp.write_text(json.dumps(table or _table(), ensure_ascii=False, indent=2), encoding="utf-8")
    return ad, fp


with tempfile.TemporaryDirectory() as td:
    ad, fp = _setup(td)

    def fake_status(adir):
        return {"dir": "作品-角色"} if adir == "作品-角色" else None

    def fake_asset_file(adir, rel):
        p = Path(td) / adir / rel
        return str(p) if p.is_file() else None

    vs._status_asset = fake_status
    vs._asset_file = fake_asset_file

    # ── ① suspect：status=partial，verdict 三态原值 + note + 留痕 ──
    out, code = vs._s35_apply_verdict("作品-角色", "私服", "fv_seam_slip", "suspect", "领口 3mm 错位")
    check("suspect rc", code, 200)
    check("suspect status", out.get("status"), "partial")
    check("suspect verdict", out.get("verdict"), "suspect")
    doc = json.loads(fp.read_text(encoding="utf-8"))
    row = next(c for c in doc["checks"] if c["id"] == "fv_seam_slip")
    check("落盘 status", row.get("status"), "partial")
    check("落盘 verdict", row.get("verdict"), "suspect")
    check("落盘 label", row.get("verdict_label"), "有嫌疑")
    check("落盘 note", row.get("verdict_note"), "领口 3mm 错位")
    check("其它项不动", next(c for c in doc["checks"] if c["id"] == "uv_saved").get("status"), "pass")
    check("top note 不动", doc.get("note"), "人工确认表")
    check("top source 不动", doc.get("authoritative_source"), "私服/x.glb")
    check("verdict_log 留痕", (doc.get("verdict_log") or [{}])[-1].get("state"), "suspect")

    # ── ② complete：同项改判后旧说明清掉，status 回 pass ──
    out, code = vs._s35_apply_verdict("作品-角色", "私服", "fv_seam_slip", "complete", "")
    check("complete rc", code, 200)
    doc = json.loads(fp.read_text(encoding="utf-8"))
    row = next(c for c in doc["checks"] if c["id"] == "fv_seam_slip")
    check("complete status", row.get("status"), "pass")
    check("complete 清旧 note", "verdict_note" not in row, True)

    # ── ③ uncertain 也是 partial，但 verdict 可区分 ──
    out, code = vs._s35_apply_verdict("作品-角色", "私服", "fv_color_shift", "uncertain", "")
    check("uncertain rc", code, 200)
    doc = json.loads(fp.read_text(encoding="utf-8"))
    row = next(c for c in doc["checks"] if c["id"] == "fv_color_shift")
    check("uncertain status", row.get("status"), "partial")
    check("uncertain verdict", row.get("verdict"), "uncertain")

    # ── ④ 护栏：非 fv_* / 非法 state / 服装不符 / 无表 ──
    out, code = vs._s35_apply_verdict("作品-角色", "私服", "fourview", "complete", "")
    check("旧 fourview 拒绝 rc", code, 400)
    out, code = vs._s35_apply_verdict("作品-角色", "私服", "fv_seam_slip", "maybe", "")
    check("非法 state rc", code, 400)
    out, code = vs._s35_apply_verdict("作品-角色", "校服", "fv_seam_slip", "complete", "")
    check("服装不符 rc", code, 409)
    out, code = vs._s35_apply_verdict("不存在", "", "fv_seam_slip", "complete", "")
    check("无资产 rc", code, 404)

# ── ⑤ 无表：明确 404，不凭空创建 ──
with tempfile.TemporaryDirectory() as td:
    ad = Path(td) / "作品-角色"
    ad.mkdir()
    vs._status_asset = lambda adir: {"dir": "作品-角色"} if adir == "作品-角色" else None
    vs._asset_file = lambda adir, rel: None
    out, code = vs._s35_apply_verdict("作品-角色", "", "fv_seam_slip", "complete", "")
    check("无表 rc", code, 404)
    check_true("无表不落盘", not any(ad.iterdir()))

# ── ⑥ 跨根读取：资产搬进 rigcheck-assets/ 后仍能读到表（R41-F3 修复回归）──
# 旧实现只拼 ROOT/<资产>/，搬仓后桥卡全树「未登记」；这里用临时 ROOT 钉三根解析。
with tempfile.TemporaryDirectory() as td:
    ad = Path(td) / "rigcheck-assets" / "作品-角色"
    ad.mkdir(parents=True)
    (ad / "S5贴图观感.json").write_text(json.dumps(_table(), ensure_ascii=False), encoding="utf-8")
    _old_root = vs.ROOT
    vs.ROOT = Path(td)
    vs._status_asset = lambda adir: {"dir": "作品-角色"} if adir == "作品-角色" else None
    vs._asset_file = _ORIG_ASSET_FILE      # ⑤ 的 fake 只覆盖临时根，⑥ 要验三根解析
    try:
        out = vs._asset_aux_json("作品-角色", "S5贴图观感.json")
    finally:
        vs.ROOT = _old_root
    check("跨根读取 exists", out.get("exists"), True)
    check("跨根读取 checks", len(out.get("checks") or []), 4)
    check_true("跨根读取不含错误", "error" not in out, out.get("error"))

# ── ⑦ 旧名兼容：磁盘上只有 S3.5检查.json 时，按新名读要能回落 ──
with tempfile.TemporaryDirectory() as td:
    ad = Path(td) / "rigcheck-assets" / "作品-角色"
    ad.mkdir(parents=True)
    (ad / "S3.5检查.json").write_text(json.dumps(_table(), ensure_ascii=False), encoding="utf-8")
    _old_root = vs.ROOT
    vs.ROOT = Path(td)
    vs._status_asset = lambda adir: {"dir": "作品-角色"} if adir == "作品-角色" else None
    vs._asset_file = _ORIG_ASSET_FILE
    try:
        out = vs._asset_aux_json("作品-角色", "S5贴图观感.json")
    finally:
        vs.ROOT = _old_root
    check("旧名回落 exists", out.get("exists"), True)
    check("旧名回落 checks", len(out.get("checks") or []), 4)

if FAILS:
    print("FAIL")
    for f in FAILS:
        print("  -", f)
    sys.exit(1)
print(f"PASS（{CHECKS} 项：三态语义 + 只改目标项 + 四类护栏 + 无表不创建 + 跨根读取 + 旧名回落）")
