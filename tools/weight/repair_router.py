# -*- coding: utf-8 -*-
"""tools/weight/repair_router.py — 判据签名 → 下一步动作（只做决策，不执行）。

为什么有这一层：
    判据外置之后，闸门能说清"哪一格红"，但"红了之后改什么"还散在会话里：
    每次都要人重新想「拖是调权重还是加 spring」。上游 hello-3dneko 的
    `cloth_rig_agent_loop` 把这张表写死（5 条 route、4 轮、整族拉黑、lessons 回读），
    长程能力就来自这张表——不是模型。

本层三条纪律：
    1) 不猜：签名没登记 → 拒跑（no_route），不拿"最像的"顶替。
    2) 不重试死路：同一条 route 连续失败两次 → 该 family 整族拉黑，换下一条。
    3) 不假装修好：manual 族必须 needs_human，路由只交给人，不产出"已修复"。
    轮数上限（默认 4）到顶即拒交，与上游「失败资产绝不留作交付」一致。

用法：
    plan("skirt.drag", history=..., lessons=...)  → {status: route|refuse, route, round, banned}
    record(path, entry) / lessons(path)           → failure_lessons.jsonl 追加与回读
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (layered migration)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import append_jsonl, read_json, read_jsonl  # noqa: E402

import json
import os
from pathlib import Path

DIR = Path(os.environ.get("RIGCHECK_CRITERIA_DIR")
           or TOOL_REPO_ROOT / "criteria")
ROUTES = Path(os.environ.get("REPAIR_ROUTES") or DIR / "repair_routes.json")
_CACHE: dict = {}


def table(path=None) -> dict:
    # key 带 mtime+size（同 _TREES 那类坑）：只按路径记，改完路由表再读会拿回旧表。
    p = Path(path or ROUTES)
    try:
        _st = os.stat(p)
        key = (str(p), _st.st_mtime_ns, _st.st_size)
    except OSError:
        key = None
    if key is not None and key in _CACHE:
        return _CACHE[key]
    _v = read_json(p)
    if key is not None:
        _CACHE[key] = _v
    return _v


def route_ids(sig: str, path=None) -> list:
    return [r["id"] for r in table(path)["signatures"].get(sig, [])]


def family_of(route_id: str, path=None) -> str:
    for routes in table(path)["signatures"].values():
        for r in routes:
            if r["id"] == route_id:
                return r.get("family", "")
    raise KeyError("路由表里没有 route %r" % route_id)


def _all_routes(path=None):
    for sig, routes in table(path)["signatures"].items():
        for r in routes:
            yield sig, r


def banned_families(history) -> list:
    """同一条 route 连续失败两次 → 该 family 拉黑。按出现顺序返回。"""
    streak, banned = None, []
    for h in history or []:
        if h.get("result") != "fail":
            streak = None
            continue
        rid = h.get("route")
        if streak and streak[0] == rid:
            fam = family_of(rid)
            if fam not in banned:
                banned.append(fam)
            streak = None
        else:
            streak = (rid,)
    return banned


def _learned(sig: str, lessons_) -> list:
    """成功过的 route（任意资产）→ 优先试，保持书写顺序作为次序。"""
    won = {x.get("route") for x in (lessons_ or [])
           if x.get("signature") == sig and x.get("result") == "pass"}
    ids = route_ids(sig)
    return [i for i in ids if i in won] + [i for i in ids if i not in won]


def plan(sig: str, history=None, lessons=None, path=None) -> dict:
    routes = table(path)["signatures"].get(sig)
    if not routes:
        return {"status": "refuse", "reason": "no_route", "signature": sig,
                "route": None, "banned": []}
    hist = list(history or [])
    limit = int(table(path).get("max_rounds", 4))
    if len(hist) >= limit:
        return {"status": "refuse", "reason": "rounds_exhausted", "signature": sig,
                "route": None, "round": len(hist),
                "banned": banned_families(hist)}
    banned = banned_families(hist)
    order = _learned(sig, lessons)
    byid = {r["id"]: r for r in routes}
    for rid in order:
        r = byid[rid]
        if r.get("family") in banned:
            continue
        if r.get("needs_human"):
            return {"status": "route", "reason": "needs_human", "signature": sig,
                    "route": r, "round": len(hist), "banned": banned}
        return {"status": "route", "reason": None, "signature": sig,
                "route": r, "round": len(hist), "banned": banned}
    return {"status": "refuse", "reason": "family_banned", "signature": sig,
            "route": None, "round": len(hist), "banned": banned}


CARD_SIG = {"拖": "skirt.drag", "僵": "skirt.stiff", "撕": "skirt.tear", "穿": "skirt.poke"}


def from_verdict(ev: dict) -> list:
    """skirt_eval.judge() 的 cards → 需要动作的签名（只取 FAIL；WARN 只记账不修）。"""
    out = []
    for c in (ev or {}).get("cards") or []:
        if c.get("state") != "FAIL":
            continue
        sig = CARD_SIG.get(c.get("name"))
        if sig:
            out.append(sig)
    return out


def queue(ev: dict, history=None, lessons_=None, path=None) -> list:
    """一张判词 → 按卡片顺序排出的动作队列（每项是 plan() 的结果）。"""
    return [plan(sig, history=history, lessons=lessons_, path=path)
            for sig in from_verdict(ev)]


def record(path, entry: dict) -> None:
    append_jsonl(Path(path), entry)


def lessons(path) -> list:
    p = Path(path)
    if not p.is_file():
        return []
    return read_jsonl(p)


def main(argv=None) -> int:
    """CLI：只读决策，方便在会话里手动问「下一步试哪条」。"""
    import argparse
    ap = argparse.ArgumentParser(prog="tools/weight/repair_router.py", description="签名 → 下一步动作")
    ap.add_argument("signature", nargs="?")
    ap.add_argument("--history", default="", help="JSON 数组文件（可选）")
    ap.add_argument("--lessons", default="", help="failure_lessons.jsonl（可选）")
    ap.add_argument("--verdict", default="", help="skirt_eval 判词 JSON：一次排出整条队列（覆盖 signature）")
    a = ap.parse_args(argv)
    if a.verdict:
        ev = read_json(Path(a.verdict))
        les0 = lessons(a.lessons) if a.lessons else []
        print(json.dumps(queue(ev, lessons_=les0), ensure_ascii=False, indent=2))
        return 0
    hist = read_json(Path(a.history)) if a.history else []
    les = lessons(a.lessons) if a.lessons else []
    print(json.dumps(plan(a.signature, hist, les), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    raise SystemExit(main())
