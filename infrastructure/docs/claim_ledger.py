#!/usr/bin/env python3
"""claim_ledger.py — 结论台账：让"反转"自动传播，而不是事后才发现。

问题不是"我会判断错"，是**错了以后没人下游知道**：一条读数被撤回，靠它推出来的三条结论
还挂在文档里，等下一次再量才发现互相矛盾。这个工具的职责是把结论做成有向图，
撤回一个节点，所有依赖它的节点自动变 STALE 并报错。

每条结论（claims.jsonl 一行）必须带：
  quantity   被量的量（同一 quantity 出现在多条时，比对 caliber）
  caliber    **口径 id**：怎么量的（哪套定义/哪个 bbox/中心带还是全幅）
  value/unit 读数
  asset      在哪个件上量的
  command    **可复跑命令**（不许写"见上文"）
  evidence   证据文件（原始产物：图/JSON/OBJ/Blend，或判定类结论的代码/测试）；
             叙述文档（.md）不算证据——它只是结论的转述，check 会报 EVIDENCE_DOC 提醒
  evidence_note（可选）证据按 docs/219 出库且无归档副本时，在台账内自陈「已出库 + 复核方式」；
             有它则缺失证据降为 EVIDENCE_RETIRED 警告，不再拦提交（不许静默豁免）
  depends_on 依赖的结论 id —— 递推链
  status     ACTIVE | STALE | WITHDRAWN
  superseded_by + note（撤回时必填）

check 会报的错：
  DUP_ID, MISSING_EVIDENCE, NO_REPLAY, DRIFT（同量不同口径并存）, STALE（依赖已撤/已废）,
  EXTREMUM_NO_SPREAD（极值类结论没给空间分布证据）, BAD_SUPERSEDE

用法（在工具仓根）：
  python3 infrastructure/docs/claim_ledger.py check --file ../docs/claims/claims.jsonl --md ../docs/claims/CLAIMS.md
  python3 infrastructure/docs/claim_ledger.py show  --file ... [--id C-...]
  python3 infrastructure/docs/claim_ledger.py --selftest
退出码：0 干净，1 有错（便于挂 pre-commit / CI）。
"""
import argparse
import json
import os
import sys

# 直跑时把工具仓根放回 sys.path：`rigcheck_util` 等根级公共层仍在根目录。
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

STATUSES = ("ACTIVE", "STALE", "WITHDRAWN")
TYPES = ("value", "extremum", "ratio", "verdict")


def load(path):
    rows = []
    for i, line in enumerate(open(path, encoding="utf-8"), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            r = json.loads(line)
        except Exception as e:
            raise SystemExit("claims.jsonl 第 %d 行不是 JSON：%s" % (i, e))
        r["_line"] = i
        rows.append(r)
    return rows


def exists(p):
    return bool(p) and (os.path.isabs(p) and os.path.exists(p) or os.path.exists(p))


def check(rows):
    errs, warns = [], []
    by_id = {}
    for r in rows:
        cid = r.get("id")
        if not cid:
            errs.append(("NO_ID", "第 %d 行缺 id" % r["_line"]))
            continue
        if cid in by_id:
            errs.append(("DUP_ID", "%s 重复（第 %d / %d 行）" % (cid, by_id[cid]["_line"], r["_line"])))
        by_id[cid] = r
        st = r.get("status")
        if st not in STATUSES:
            errs.append(("BAD_STATUS", "%s status=%r 不在 %s" % (cid, st, STATUSES)))
        if st == "ACTIVE":
            ev = r.get("evidence") or []
            if not ev:
                errs.append(("MISSING_EVIDENCE", "%s 没有 evidence" % cid))
            ev_note = (r.get("evidence_note") or "").strip()
            for p in ev:
                if str(p).lower().endswith((".md", ".markdown")):
                    warns.append(("EVIDENCE_DOC", "%s 证据是叙述文档而非原始产物：%s" % (cid, p)))
                if not exists(p):
                    if ev_note:
                        warns.append(("EVIDENCE_RETIRED", "%s 证据已出库：%s（%s）" % (cid, p, ev_note)))
                    else:
                        errs.append(("MISSING_EVIDENCE", "%s 证据不在盘：%s" % (cid, p)))
            if not (r.get("command") or "").strip():
                errs.append(("NO_REPLAY", "%s 没有可复跑 command" % cid))
            if r.get("type") == "extremum" and not (r.get("spatial") or "").strip():
                errs.append(("EXTREMUM_NO_SPREAD",
                             "%s 是极值结论但没写 spatial（这个极值长在哪儿）" % cid))

    # 撤回校验放在第二遍：superseded_by 可能指向文件里靠后的 id（前向引用合法）
    for r in rows:
        if r.get("status") != "WITHDRAWN":
            continue
        cid = r.get("id")
        sb = r.get("superseded_by")
        if not sb:
            errs.append(("BAD_SUPERSEDE", "%s 已撤回但没填 superseded_by" % cid))
        elif sb not in by_id:
            errs.append(("BAD_SUPERSEDE", "%s superseded_by=%r 不存在" % (cid, sb)))
        elif by_id[sb].get("status") != "ACTIVE":
            errs.append(("BAD_SUPERSEDE", "%s 被 %s 取代，但 %s 不是 ACTIVE" % (cid, sb, sb)))
        if not (r.get("note") or "").strip():
            warns.append(("NO_REASON", "%s 撤回但没写 note（为什么撤）" % cid))
    # 依赖递推：非 ACTIVE 的依赖会把下游顶成 STALE
    changed = True
    while changed:
        changed = False
        for r in rows:
            if r.get("status") != "ACTIVE":
                continue
            bad = [d for d in (r.get("depends_on") or []) if d in by_id and by_id[d].get("status") != "ACTIVE"]
            miss = [d for d in (r.get("depends_on") or []) if d not in by_id]
            if miss:
                errs.append(("MISSING_DEP", "%s 依赖不存在的 %s" % (r["id"], miss)))
            if bad:
                r["status"] = "STALE"
                r["_stale_from"] = bad
                errs.append(("STALE", "%s 标 STALE：依赖 %s 已非 ACTIVE" % (r["id"], bad)))
                changed = True
    # 口径漂移：同一个量，两套不同口径同时 ACTIVE
    groups = {}
    for r in rows:
        if r.get("status") == "ACTIVE" and r.get("quantity"):
            groups.setdefault(r["quantity"], []).append(r)
    for q, rs in groups.items():
        cal = {r.get("caliber") for r in rs}
        if len(cal) > 1:
            errs.append(("DRIFT", "「%s」同时有 %d 套口径 %s（%s）" % (
                q, len(cal), sorted(cal), [r["id"] for r in rs])))
    return errs, warns


def to_md(rows, errs):
    by_id = {r.get("id"): r for r in rows}
    out = ["# 结论台账（自动生成，勿手改；改 claims.jsonl）", ""]
    n = {s: sum(1 for r in rows if r.get("status") == s) for s in STATUSES}
    out.append("合计 %d 条：ACTIVE %d / STALE %d / WITHDRAWN %d；check 报错 %d。" % (
        len(rows), n["ACTIVE"], n["STALE"], n["WITHDRAWN"], len(errs)))
    out.append("")
    for st in ("WITHDRAWN", "STALE", "ACTIVE"):
        rs = [r for r in rows if r.get("status") == st]
        if not rs:
            continue
        out.append("## %s" % st)
        out.append("")
        for r in rs:
            line = "- **%s** %s" % (r.get("id"), r.get("statement", ""))
            if r.get("value") not in (None, ""):
                line += " → `%s %s`" % (r.get("value"), r.get("unit", ""))
            out.append(line)
            meta = []
            if r.get("caliber"):
                meta.append("口径 `%s`" % r["caliber"])
            if r.get("asset"):
                meta.append("件 `%s`" % r["asset"])
            if r.get("depends_on"):
                meta.append("依赖 " + ",".join(r["depends_on"]))
            if r.get("_stale_from"):
                meta.append("**因 %s 失效**" % ",".join(r["_stale_from"]))
            if r.get("superseded_by"):
                meta.append("被 %s 取代" % r["superseded_by"])
            if meta:
                out.append("  - " + "；".join(meta))
            if r.get("note"):
                out.append("  - 注：%s" % r["note"])
            if r.get("evidence_note"):
                out.append("  - 证据注：%s" % r["evidence_note"])
            if r.get("command"):
                out.append("  - 复跑：`%s`" % r["command"])
            if r.get("spatial"):
                out.append("  - 空间分布：%s" % r["spatial"])
            if r.get("falsifier"):
                out.append("  - 反证条件：%s" % r["falsifier"])
        out.append("")
    if errs:
        out.append("## check 报错")
        out.append("")
        for code, msg in errs:
            out.append("- `%s` %s" % (code, msg))
        out.append("")
    return "\n".join(out) + "\n"


def selftest():
    import tempfile
    d = tempfile.mkdtemp()
    ev = os.path.join(d, "e.png")
    with open(ev, "wb") as _wf_out:
        _wf_out.write(b"\x89PNG\r\n\x1a\n")
    base = {"unit": "mm", "command": "python3 x.py", "evidence": [ev], "date": "2026-12-10"}
    def w(rows):
        p = os.path.join(d, "c.jsonl")
        with open(p, "w", encoding="utf-8") as _wf_out:
            _wf_out.write("\n".join(json.dumps(r, ensure_ascii=False) for r in rows))
        return p
    # 1) 干净链：A ← B ← C
    rows = [dict(base, id="C1", statement="底座", quantity="h", value="1", caliber="cal1", status="ACTIVE"),
            dict(base, id="C2", statement="推一层", quantity="h2", value="2", caliber="cal2", status="ACTIVE", depends_on=["C1"]),
            dict(base, id="C3", statement="推两层", quantity="h3", value="3", caliber="cal3", status="ACTIVE", depends_on=["C2"])]
    e, ww = check(load(w(rows)))
    assert not e, e
    print("  chain clean: PASS")
    # 2) 撤回 C1 → C2/C3 必须自动 STALE
    rows2 = [dict(r) for r in rows]
    rows2[0].update({"status": "WITHDRAWN", "superseded_by": "C2", "note": "量错了"})
    rows2[1]["statement"] = "推一层"
    loaded = load(w(rows2))
    e, ww = check(loaded)
    codes = [c for c, _ in e]
    assert "STALE" in codes, e
    stale = [r for r in loaded if r.get("status") == "STALE"]
    assert {r["id"] for r in stale} == {"C2", "C3"}, stale
    print("  withdraw propagates: PASS (%s)" % codes)
    # 3) 口径漂移：同一 quantity 两套 caliber
    rows3 = [dict(base, id="D1", statement="a", quantity="p95", value="1.2", caliber="abs", status="ACTIVE"),
             dict(base, id="D2", statement="b", quantity="p95", value="3.1", caliber="rel", status="ACTIVE")]
    e, _ = check(load(w(rows3)))
    assert any(c == "DRIFT" for c, _ in e), e
    print("  caliber drift: PASS")
    # 4) 极值没给空间分布
    rows4 = [dict(base, id="E1", statement="最低点", quantity="z", value="976.8", caliber="bbox", type="extremum", status="ACTIVE")]
    e, _ = check(load(w(rows4)))
    assert any(c == "EXTREMUM_NO_SPREAD" for c, _ in e), e
    print("  extremum without spread: PASS")
    # 5) 证据丢失 / 无复跑
    rows5 = [dict(base, id="F1", statement="x", quantity="q", value="1", caliber="c", status="ACTIVE",
                  evidence=[os.path.join(d, "nope.png")], command="")]
    e, _ = check(load(w(rows5)))
    codes = {c for c, _ in e}
    assert {"MISSING_EVIDENCE", "NO_REPLAY"} <= codes, e
    print("  missing evidence / no replay: PASS")
    # 6) 证据已按 docs/219 出库且台账内自陈 → 降为警告，不拦
    rows6 = [dict(base, id="G1", statement="x", quantity="q2", value="1", caliber="c",
                  status="ACTIVE", evidence=[os.path.join(d, "gone.png")],
                  evidence_note="已按 docs/219 出库；按 command 可复跑")]
    e, ww = check(load(w(rows6)))
    assert not e, e
    assert any(c == "EVIDENCE_RETIRED" for c, _ in ww), ww
    print("  retired evidence with self-note: PASS")
    # 7) 叙述文档（.md）当证据 → 只提醒不拦
    docp = os.path.join(d, "note.md")
    with open(docp, "w", encoding="utf-8") as _wf_out:
        _wf_out.write("# note\n")
    rows7 = [dict(base, id="H1", statement="x", quantity="q3", value="1", caliber="c",
                  status="ACTIVE", evidence=[docp])]
    e, ww = check(load(w(rows7)))
    assert not e, e
    assert any(c == "EVIDENCE_DOC" for c, _ in ww), ww
    print("  markdown doc is not raw evidence: PASS")
    print("selftest PASS")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", nargs="?", choices=("check", "show"))
    ap.add_argument("--file", default=None)
    ap.add_argument("--md", default=None)
    ap.add_argument("--id", default=None)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        selftest()
        return 0
    if not a.file:
        ap.error("需要 --file")
    rows = load(a.file)
    errs, warns = check(rows)
    if a.cmd == "show":
        want = a.id
        for r in rows:
            if want and r.get("id") != want:
                continue
            print(json.dumps({k: v for k, v in r.items() if not k.startswith("_")}, ensure_ascii=False, indent=1))
        return 0
    n = {s: sum(1 for r in rows if r.get("status") == s) for s in STATUSES}
    print("CLAIM %d 条 | ACTIVE %d STALE %d WITHDRAWN %d | 错 %d 警 %d" % (
        len(rows), n["ACTIVE"], n["STALE"], n["WITHDRAWN"], len(errs), len(warns)))
    for code, msg in errs:
        print("  ✗ %-20s %s" % (code, msg))
    for code, msg in warns:
        print("  ! %-20s %s" % (code, msg))
    if a.md:
        with open(a.md, "w", encoding="utf-8") as _wf_out:
            _wf_out.write(to_md(rows, errs))
        print("CLAIM MD", a.md)
    return 1 if errs else 0


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio

    ensure_utf8_stdio()      # 直跑打印 ✓⚠→，不兜底会撞 cp936（docs/143 修复 #6）
    sys.exit(main())
