# -*- coding: utf-8 -*-
"""test_manifest_selfcheck.py — asset.json schema 1→2 迁移与 selfcheck 块（docs/1126 §九）

钉住四件事：
 ① 老件（schema 1）迁移后 = not_run + tag=migrated_not_run + migrated_from=1，且 validate_ledger 收下；
 ② 新件原生 not_run（tag=native_not_run）同样通过校验，两者可区分；
 ③ 形状错（未知 status / not_run 缺 tag）必须报错，不许静默；
 ④ chronic 连续 warn 计数按「prev 块」逐项递增，跨资产不串（prev 各自传入）。
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from tools.asset import manifest as M

FAIL, N = [], []


def ok(name, cond, extra=""):
    N.append(1)
    if not cond:
        FAIL.append(f"{name}{('：' + extra) if extra else ''}")


def base_doc(schema=1):
    return {"asset": "a", "kind": "character", "source": "x",
            "generated": "2026-12-07T00:00:00+08:00",
            "files": {"blend": None, "glb": None}, "bind": "no-weights",
            "known_limits": [], "geometry": {}, "rig": {}, "checks": {}, "refs": {},
            "status": "PASS", "schema": schema}


# ① 迁移：老件 → not_run（migrated）
d1 = base_doc(1)
M.migrate_doc(d1, "old.json")
ok("迁移后 schema=2", d1["schema"] == 2, str(d1["schema"]))
ok("迁移块 status=not_run", d1["selfcheck"]["status"] == "not_run", str(d1["selfcheck"]))
ok("迁移块 tag=migrated_not_run", d1["selfcheck"]["tag"] == "migrated_not_run")
ok("迁移块记 migrated_from=1", d1["selfcheck"]["migrated_from"] == 1)
errs, warns = M.validate_ledger(d1, "old.json")
sc_errs = [e for e in errs if "selfcheck" in e]
ok("迁移块过 validate_ledger", not sc_errs, str(sc_errs))

# 重新迁移不重复造块（幂等）
sc_before = dict(d1["selfcheck"])
M.migrate_doc(d1, "old.json")
ok("迁移幂等（块不变）", d1["selfcheck"] == sc_before)

# ② 原生 not_run 与迁移 not_run 可区分
d2 = base_doc(2)
d2["selfcheck"] = {"schema": 1, "status": "not_run", "tag": "native_not_run", "checks": []}
errs2, _ = M.validate_ledger(d2, "new.json")
ok("原生 not_run 过校验", not [e for e in errs2 if "selfcheck" in e], str(errs2))
ok("两个 tag 不同",
   d1["selfcheck"]["tag"] != d2["selfcheck"]["tag"])

# ③ 形状错必须红
d3 = base_doc(2)
d3["selfcheck"] = {"schema": 1, "status": "notrun", "tag": "native_not_run", "checks": []}
errs3, _ = M.validate_ledger(d3, "bad.json")
ok("未知 status 报错", any("status" in e for e in errs3), str(errs3))
d4 = base_doc(2)
d4["selfcheck"] = {"schema": 1, "status": "not_run", "checks": []}
errs4, _ = M.validate_ledger(d4, "bad2.json")
ok("not_run 缺 tag 报错", any("tag" in e for e in errs4), str(errs4))

# ④ chronic 计数：逐项递增，三次到 chronic；跨资产不串
rep = {"schema": 1, "status": "complete", "overall": "warn", "gate": "soft",
       "images": {"front": "aa", "back": "bb"}, "digest": "dd",
       "checks": [{"id": "C6", "level": "warn", "msg": "色域 0.40", "values": {"jaccard": 0.4},
                   "escalate_under_strict": False}]}
b1 = M.selfcheck_block(rep, prev=None)
ok("第一轮 streak=1", b1["warn_streak"].get("C6") == 1, str(b1["warn_streak"]))
ok("第一轮不是 chronic", b1["chronic_warn"] is False)
b2 = M.selfcheck_block(rep, prev=b1)
b3 = M.selfcheck_block(rep, prev=b2)
ok("第三轮 chronic", b3["warn_streak"]["C6"] == 3 and b3["chronic_warn"] is True, str(b3["warn_streak"]))
other = None   # 另一个资产从零开始（prev 传 None）→ 不继承
b_other = M.selfcheck_block(rep, prev=other)
ok("跨资产不串计数", b_other["warn_streak"]["C6"] == 1, str(b_other["warn_streak"]))
# 连续 6 轮 → chronic_stale（只标旗，移出 active 由 status_scan 侧做）
b6 = b3
for _ in range(3):
    b6 = M.selfcheck_block(rep, prev=b6)
ok("第六轮 chronic_stale", b6["warn_streak"]["C6"] == 6 and b6.get("chronic_stale") is True, str(b6["warn_streak"]))
ok("第三轮还不 stale", b3.get("chronic_stale") is False)

# 断一次清零：本轮 C6 不是 warn
rep_pass = {**rep, "overall": "pass", "gate": "pass",
            "checks": [{"id": "C6", "level": "pass", "msg": "ok", "values": {},
                        "escalate_under_strict": False}]}
b_break = M.selfcheck_block(rep_pass, prev=b3)
ok("断一次清零", b_break["warn_streak"].get("C6") is None, str(b_break["warn_streak"]))


# ⑤ schema 0（老件缺 schema 键）→ 2：逐级迁移，不跳步
d5 = base_doc(0)
d5.pop("schema")
M.migrate_doc(d5, "zero.json")
ok("schema0 逐级到 2", d5["schema"] == 2, str(d5["schema"]))
ok("schema0 迁移块 migrated_from=0", d5["selfcheck"].get("migrated_from") == 0)

# ⑥ 外科式补写不引入 schema/selfcheck（保持最小 diff，迁移只走整份重建）
import json, tempfile, os
with tempfile.TemporaryDirectory() as td:
    pth = os.path.join(td, "asset.json")
    Path(pth).write_text('{\n  "asset": "x",\n  "files": {}\n}\n', encoding="utf-8")
    M._rewrite_preserving(pth, lambda doc: doc["files"].__setitem__("stage", "S4"))
    after = json.loads(Path(pth).read_text(encoding="utf-8"))
    ok("外科补写不加 schema", "schema" not in after, str(list(after)))
    ok("外科补写不加 selfcheck", "selfcheck" not in after)

# ⑦ metric_switched：只 C6 values 变、C1–C5 不动 → 记切换；chronic 从当前数继续
rep_c6 = {**rep, "digest": "d_old",
          "checks": [{"id": "C1", "level": "pass", "msg": "ok", "values": {"iou": 0.95}},
                     {"id": "C6", "level": "warn", "msg": "palette", "values": {"jaccard": 0.35}}]}
p0 = M.selfcheck_block(rep_c6)
rep_c6b = {**rep, "digest": "d_new",
           "checks": [{"id": "C1", "level": "pass", "msg": "ok", "values": {"iou": 0.95}},
                      {"id": "C6", "level": "warn", "msg": "palette",
                       "values": {"jaccard": 0.35, "deltae_max": 0.2}}]}
b_ms = M.selfcheck_block(rep_c6b, prev=p0)
ok("metric_switched 识别", b_ms["transition"] == "metric_switched", str(b_ms.get("transition")))
ok("transition_from 指旧 digest", b_ms["transition_from"] == "d_old", str(b_ms.get("transition_from")))
ok("切换轮 chronic 继续", b_ms["warn_streak"]["C6"] == 2, str(b_ms["warn_streak"]))
ok("detail 带保留数", "prev_streak_retained: 1" in (b_ms.get("transition_detail") or ""),
   str(b_ms.get("transition_detail")))

# 换尺子后 C6 变 pass → 不把「不 warn」当断点，进度保留
rep_c6c = {**rep, "digest": "d_new2",
           "checks": [{"id": "C1", "level": "pass", "msg": "ok", "values": {"iou": 0.95}},
                      {"id": "C6", "level": "pass", "msg": "ok", "values": {"deltae_max": 0.1}}]}
b_ms2 = M.selfcheck_block(rep_c6c, prev=p0)
ok("切换轮不清零", b_ms2["warn_streak"].get("C6") == 1, str(b_ms2["warn_streak"]))

# ⑦b C2 仅补记录项（profile_dev_*）→ core 不变，记 metric_switched，不冒充输入变化
rep_c2 = {**rep, "digest": "c2_old",
          "checks": [{"id": "C1", "level": "pass", "msg": "ok", "values": {"iou": 0.95}},
                     {"id": "C2", "level": "pass", "msg": "corr", "values": {"corr": 0.9804}}]}
p2 = M.selfcheck_block(rep_c2)
rep_c2b = {**rep, "digest": "c2_new",
           "checks": [{"id": "C1", "level": "pass", "msg": "ok", "values": {"iou": 0.95}},
                      {"id": "C2", "level": "pass", "msg": "corr",
                       "values": {"corr": 0.9804, "profile_dev_max_px": 246,
                                  "profile_dev_max_row": 39, "profile_dev_frac": 0.368}}]}
b_c2 = M.selfcheck_block(rep_c2b, prev=p2)
ok("C2 记录项记 metric_switched", b_c2["transition"] == "metric_switched", str(b_c2.get("transition")))
ok("C2 记录项 core 不变", p2["core_digest"] == b_c2["core_digest"], str(p2["core_digest"]))
ok("C2 detail 说明 record-only", "record-only" in (b_c2.get("transition_detail") or ""),
   str(b_c2.get("transition_detail")))

# C1 读数变了 → inputs_changed，正常清零重计
rep_ic = {**rep, "digest": "d_new3",
          "checks": [{"id": "C1", "level": "pass", "msg": "ok", "values": {"iou": 0.80}},
                     {"id": "C6", "level": "warn", "msg": "palette", "values": {"jaccard": 0.35}}]}
b_ic = M.selfcheck_block(rep_ic, prev=p0)
ok("inputs_changed 识别", b_ic["transition"] == "inputs_changed", str(b_ic.get("transition")))
ok("inputs_changed 仍 warn 继续计数", b_ic["warn_streak"]["C6"] == 2, str(b_ic["warn_streak"]))

# ⑧ reference_anchor 占位：默认 null，可放 dict，不许填字符串
ok("reference_anchor 默认 null", p0["reference_anchor"] is None and "reference_anchor" in p0)
anch = {**p0, "reference_anchor": {"ref": "art/front.png", "status": "manual"}}
errs, _ = M.validate_ledger({**base_doc(2), "selfcheck": anch}, "a.json")
ok("anchor dict 合法", not [e for e in errs if "selfcheck" in e], str([e for e in errs if "selfcheck" in e][:3]))
bad = {**p0, "reference_anchor": "art/front.png"}
errs2, _ = M.validate_ledger({**base_doc(2), "selfcheck": bad}, "b.json")
ok("anchor 字符串报错", any("reference_anchor" in e for e in errs2), str(errs2[:2]))

rep_ev = {"checks": [{"id": "C4", "level": "fail", "cause": "far_debris",
                      "summary": "远端碎屑", "evidence": [{"view": "back", "bbox": [1, 2, 3, 4],
                                                           "metric": "far_px", "value": 10}]}]}
b_ev = M.selfcheck_block(rep_ev)
ok("checks_summary 前置 C4", b_ev["checks_summary"][0]["id"] == "C4", str(b_ev["checks_summary"]))
ok("checks_summary 保留 bbox", b_ev["checks_summary"][0]["evidence"][0]["bbox"] == [1, 2, 3, 4])
ok("checks_summary ≤3", len(b_ev["checks_summary"]) <= 3)

print("%d/%d" % (len(N) - len(FAIL), len(N)))
for f in FAIL:
    print("FAIL", f)
sys.exit(1 if FAIL else 0)
