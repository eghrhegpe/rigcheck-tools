"""manifest.py — 把闸门/探针结果固化成 asset.json（P1 基线）

    python manifest.py --asset ch_congyu --kind character --source "..." \
        --blend PATH --glb PATH --gate reports/glb_gate_x.json --probe reports/probe_x.json \
        --bind no-weights --out DIR/asset.json

status 由事实推导，不手填：
    BLOCKED            闸门 FAIL，或绑定不成立
    PASS_WITH_LIMITS   闸门 PASS 但探针有超线姿态（须在 known_limits 里写明）
    PASS               全绿
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rigcheck_util import resolve, atomic_write_text, probe_failed_poses, probe_caliber  # noqa: E402  （读数路径读侧对偶 + 原子写，docs/217 / R43-F3）
from split.split_gate import USE_TIERS as _SPLIT_USE_TIERS  # noqa: E402  （档位 token 单一真源：split_gate）

# asset.json 形态版本（R43-F3）：缺省=0（R43 前的老件）。改结构时 bump 并在读侧做迁移。
ASSET_SCHEMA = 2
# 逐版本迁移（docs/1126 §九）：读侧必须按 v(n)→v(n+1) 逐级推进，禁止跳步；迁移块只标 not_run，不伪造 pass。
_MIGRATIONS = {}   # 由 _migrate_1_to_2 在下方注册


def _die(msg):
    """校验类失败统一出口：stderr 打印 + **退出码 2**（R38-F33）。

    为什么不写 `raise SystemExit("msg")`：那玩意儿退出码是 **1**，而 run.py 的子进程
    契约（run.py:623 `if p.returncode >= 2:`）把 rc=1 当「判词红但跑完了」放行
    ⇒ deliver 链里 manifest 的任何校验失败都被静默吞掉：deliver 报成功、asset.json
    根本没写出（实测 `--gen BAD_FORMAT_NO_EQUALS` 即此形态）。校验失败必须落 2 档。
    """
    print(msg, file=sys.stderr)
    raise SystemExit(2)


# ── asset.json 字段契约（12-05）：只校**形状**，不校业务值 ─────────────────────
# 现状快照（rigcheck-dist 8 本真账全量扫描，12-05）：13 个顶层键，asset/kind/source/
# generated/files/bind/known_limits/geometry/rig/checks/status/refs 8/8 全有，
# reasons 6/8，schema 仅新写件有（老件缺 = 0）。下面这张表就是那份读数的固化。
#
# 为什么现在补：`ASSET_SCHEMA` 从 R43-F3 埋到今天，全仓**没有一处读它**；scan_asset /
# docgen / viewer 三个读侧各自认字段，谁写错类型都只能等下游炸或静默成 0。
# 口径三条：
#   1. 已知键类型错 = 错（rc 2，不落盘）——类型是客观的，不存在「这次例外」；
#   2. 未知键 = 提醒不阻断——形状会演进（vrm_spring 12-02 才加），不能把演进判成故障；
#   3. 缺 required = 错——下游按这些键取数，少一个就是半份账。
_REQUIRED_TOP = {
    "asset": str, "kind": str, "source": str, "generated": str,
    "files": dict, "bind": str, "known_limits": list,
    "geometry": dict, "rig": dict, "checks": dict, "status": str, "refs": dict,
}
_OPTIONAL_TOP = {"reasons": list, "schema": int, "selfcheck": dict, "selfcheck_history": list}

# 自洽块形状（docs/1126 §三）：status 三态，tag 区分 native/migrated 的 not_run
_SC_LEVELS = {"pass", "warn", "fail", "untested", "na"}
_SC_STATUS = {"complete", "incomplete", "not_run"}
_SC_OVERALL = {"pass", "warn", "fail", "untested"}
_SC_GATE = {"hard", "soft", "pass", "not_run"}
_FILE_STR = ("blend", "glb", "vrm", "gen_fbx", "gen_obj", "gen_outfit", "gen_version",
             "primary_outfit", "stage", "stage_gen", "vrm_spring", "deliverable_lost",
             "use_tier", "part_map",
             "blend_sha", "glb_sha", "vrm_sha", "vrm_spring_sha", "sha_src", "sha_stamped")
_FILE_NUM = ("blend_mb", "glb_mb", "vrm_mb", "vrm_spring_mb")
_FILE_DICT = ("outfits", "archived")
_GEO_INT = ("vertices", "triangles", "materials", "images")
_GEO_NUM = ("height_m",)
_GEO_LIST = ("up_extent",)
_RIG_INT = ("skins", "joints", "max_influences", "unweighted_vertices", "morph_targets")
_RIG_LIST = ("weight_sum_range", "animations")
# 服装子块是「整套账的迷你版」：deliver --outfit 写的形状必须与顶层同校（docs/715）
# 服装子块会写 reasons（顶层同名字段在 _OPTIONAL_TOP）：子块自己的判词列表，
# 不登记就会被当「契约外键」——12-05 实测 --outfit 路径每次都刷两行提醒。
_BLOCK_EXTRA = {"bind": str, "status": str, "generated": str,
                "known_limits": list, "checks": dict, "geometry": dict, "rig": dict,
                "reasons": list}


def _type_ok(v, spec) -> bool:
    """JSON 的 true/false 在 Python 里是 int 的子类——数字位不许被 bool 冒充。"""
    if spec is int:
        return isinstance(v, int) and not isinstance(v, bool)
    if spec is float:
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    return isinstance(v, spec)


def _shape(block, spec: dict, path: str, errs: list, warns: list, extra_ok=True,
           nullable=frozenset()):
    """按 spec 校一个 dict 段；未登记的键只提醒（口径 2）。

    `nullable` 里的键值是 None 时跳过（None 在这里是一个**有意义的取值**：该形态不存在），
    但仍算「已登记」——不能借 nullable 免掉契约外键提醒。
    """
    for k, want in spec.items():
        if k in block and block[k] is None and k in nullable:
            continue
        if k in block and not _type_ok(block[k], want):
            errs.append(f"{path}.{k}: 期望 {want.__name__}，实际 "
                        f"{type(block[k]).__name__}"
                        f"{'（null）' if block[k] is None else ''}")
    if extra_ok:
        for k in block:
            if k not in spec:
                warns.append(f"{path}.{k}：契约外键（形状演进请同步 validate_ledger）")


def validate_ledger(doc, path: str = "<doc>", require_full: bool = True):
    """→ (errors, warnings)。errors 非空时调用方**必须不落盘**（R21-F4 同律）。

    `require_full=False` 给外科式补写（--stage / --ref-art / --stamp-sha）用：只校
    「在场键的类型」，不要求整份账齐全——那些入口的契约是「只动一格」，强求 kind/files
    会把老账的一次阶段回填变成一次整账重写（test_manifest_schema_only_on_full_build_not_surgical
    守的就是这条边界）。整份交付仍走严格要求。
    """
    errs, warns = [], []
    if not isinstance(doc, dict):
        return [f"{path}: 顶层不是对象（实际 {type(doc).__name__}）"], warns
    for k, want in _REQUIRED_TOP.items():
        if k not in doc:
            if require_full:
                errs.append(f"{path}: 缺必需键 {k}")
        elif not _type_ok(doc[k], want):
            errs.append(f"{path}.{k}: 期望 {want.__name__}，实际 {type(doc[k]).__name__}")
    _shape({k: doc[k] for k in _OPTIONAL_TOP if k in doc}, _OPTIONAL_TOP, path, errs, warns)
    for k in doc:
        if k not in _REQUIRED_TOP and k not in _OPTIONAL_TOP:
            warns.append(f"{path}.{k}：契约外键（形状演进请同步 validate_ledger）")

    files = doc.get("files")
    if isinstance(files, dict):
        _file_block_shape(files, f"{path}.files", errs, warns)

    geo = doc.get("geometry")
    if isinstance(geo, dict):
        _shape(geo, {**{k: int for k in _GEO_INT}, **{k: float for k in _GEO_NUM},
                     **{k: list for k in _GEO_LIST}}, f"{path}.geometry", errs, warns)

    rig = doc.get("rig")
    if isinstance(rig, dict):
        _shape(rig, {**{k: int for k in _RIG_INT}, **{k: list for k in _RIG_LIST}},
               f"{path}.rig", errs, warns)

    checks = doc.get("checks")
    if isinstance(checks, dict):
        for k, v in checks.items():
            if not isinstance(v, dict):
                errs.append(f"{path}.checks.{k}: 期望 dict（判词段），实际 {type(v).__name__}")

    refs = doc.get("refs")
    if isinstance(refs, dict):
        if "character_art" in refs and not isinstance(refs["character_art"], str):
            errs.append(f"{path}.refs.character_art: 期望 str")
        if "outfits" in refs and not isinstance(refs["outfits"], dict):
            errs.append(f"{path}.refs.outfits: 期望 dict")

    if "selfcheck" in doc:
        _selfcheck_shape(doc["selfcheck"], f"{path}.selfcheck", errs, warns)
    outfits = (doc.get("files") or {}).get("outfits") if isinstance(doc.get("files"), dict) else None
    if isinstance(outfits, dict):
        for name, sub in outfits.items():
            if isinstance(sub, dict) and "selfcheck" in sub:
                _selfcheck_shape(sub["selfcheck"], f"{path}.files.outfits.{name}.selfcheck", errs, warns)
    return errs, warns


# files 段里「没有就是 null」的键：件指针与体积。只交付 GLB 的件 blend 真是 null，
# 把它判成类型错会逼调用方编一个 ""（假指针）或「0 MB」（假体积）。字符串元数据
# （stage / primary_outfit / sha_src 等）不在其中：那些缺了是还没登记，不是不存在。
_NULLABLE_FILE = ({"blend", "glb", "vrm", "gen_fbx", "gen_obj"} | set(_FILE_NUM))


def _file_block_shape(block: dict, path: str, errs: list, warns: list):
    """files 段（顶层或服装子块）同一套形状；服装子块额外带 bind/status/checks 等整账键。"""
    spec = {**{k: str for k in _FILE_STR}, **{k: float for k in _FILE_NUM},
            **{k: dict for k in _FILE_DICT}}
    _shape(block, spec, path, errs, warns, nullable=_NULLABLE_FILE)

    outfits = block.get("outfits")
    if isinstance(outfits, dict):
        for name, sub in outfits.items():
            if not isinstance(sub, dict):
                errs.append(f"{path}.outfits.{name}: 期望 dict（服装子块），实际 {type(sub).__name__}")
                continue
            # nullable 要一起传：子块和顶层是「同一套形状」，顶层放行 blend:null，
            # 子块也必须放行——不然只交付 GLB 的服装子块永远落不了盘（12-05 实测）。
            _shape(sub, {**spec, **_BLOCK_EXTRA}, f"{path}.outfits.{name}", errs, warns,
                   nullable=_NULLABLE_FILE)


def _enforce_contract(doc, path: str, require_full: bool = True):
    """落盘前闸门：错误不写、提醒照写（rc 2 由 _die 负责）。"""
    errs, warns = validate_ledger(doc, path, require_full=require_full)
    for w in warns:
        print("· " + w)
    if errs:
        _die(f"× asset.json 不符合字段契约，未落盘（{path}）：\n"
             + "\n".join("  - " + e for e in errs)
             + "\n  口径见 manifest.py `validate_ledger`；存量账问题先修账再补写。")


def _selfcheck_shape(block, path, errs, warns):
    """自洽块形状（schema 1）。只校形状与枚举，不校数值。"""
    if not isinstance(block, dict):
        errs.append(f"{path}: 期望 dict")
        return
    if not isinstance(block.get("status"), str) or block.get("status") not in _SC_STATUS:
        errs.append(f"{path}.status: 期望 {'/'.join(sorted(_SC_STATUS))}，实际 {block.get('status')!r}")
    if "overall" in block and block["overall"] not in _SC_OVERALL:
        errs.append(f"{path}.overall: 未知取值 {block['overall']!r}")
    if "gate" in block and block["gate"] not in _SC_GATE:
        errs.append(f"{path}.gate: 未知取值 {block['gate']!r}")
    if "tag" in block and block["tag"] not in ("native_not_run", "migrated_not_run"):
        errs.append(f"{path}.tag: 未知取值 {block['tag']!r}（只认 native_not_run / migrated_not_run）")
    if block.get("status") == "not_run" and not block.get("tag"):
        errs.append(f"{path}: not_run 必须带 tag（native_not_run / migrated_not_run），否则分不清来源")
    for k, typ in (("schema", int), ("digest", str), ("migrated_from", int),
                   ("chronic_warn", bool), ("warn_streak", dict), ("images", dict),
                   ("views", list), ("checks", list), ("semantic_check", type(None))):
        if k in block and not isinstance(block[k], typ):
            errs.append(f"{path}.{k}: 期望 {getattr(typ, '__name__', 'null')}")
    for k in ("core_digest", "transition_from", "transition_detail"):
        if block.get(k) is not None and not isinstance(block[k], str):
            errs.append(f"{path}.{k}: 期望 str 或 null")
    if "reference_anchor" in block and not isinstance(block["reference_anchor"], (dict, type(None))):
        errs.append(f"{path}.reference_anchor: 期望 dict 或 null（占位，未接入参考立绘）")
    if "transition" in block and block["transition"] not in (None, "metric_switched", "inputs_changed"):
        errs.append(f"{path}.transition: 未知取值 {block['transition']!r}")
    checks = block.get("checks")
    if isinstance(checks, list):
        for i, c in enumerate(checks):
            if not isinstance(c, dict):
                errs.append(f"{path}.checks[{i}]: 期望 dict")
                continue
            if c.get("level") not in _SC_LEVELS:
                errs.append(f"{path}.checks[{i}].level: 未知取值 {c.get('level')!r}")
            if not isinstance(c.get("values", {}), dict):
                errs.append(f"{path}.checks[{i}].values: 期望 dict（几何读数）")


def _migrate_0_to_1(doc):
    """schema 0（R43 前没有 schema 键）→ 1：只盖章，不动结构。"""
    doc["schema"] = 1


def _migrate_1_to_2(doc):
    """schema 1 → 2：补 selfcheck 块，只标 not_run（不伪造读数）。"""
    if not isinstance(doc.get("selfcheck"), dict):
        doc["selfcheck"] = {"schema": 1, "status": "not_run", "tag": "migrated_not_run",
                            "migrated_from": 1, "checks": [],
                            "semantic_check": None,
                            "semantic_reason": "not implemented（VLM rubric 未建）"}
    doc["schema"] = 2


_MIGRATIONS[0] = _migrate_0_to_1
_MIGRATIONS[1] = _migrate_1_to_2


def migrate_doc(doc, path=""):
    """按 ASSET_SCHEMA 逐版本推进；缺迁移函数就硬失败，不许静默半迁移。"""
    origin = int(doc.get("schema") or 0)
    v = origin
    while v < ASSET_SCHEMA:
        fn = _MIGRATIONS.get(v)
        if fn is None:
            _die(f"{path}：schema {v} → {v + 1} 没有迁移函数，拒绝落盘（docs/1126 §九）")
        fn(doc)
        v += 1
    sc = doc.get("selfcheck")
    if origin < ASSET_SCHEMA and isinstance(sc, dict) and sc.get("tag") == "migrated_not_run":
        sc["migrated_from"] = origin
    return doc


def _digest_norm(v):
    """digest 用：float 收敛到 4 位、容器递归排序（与 view_selfcheck.digest_of 同口径）。"""
    if isinstance(v, float):
        return round(v, 4)
    if isinstance(v, dict):
        return {k: _digest_norm(v[k]) for k in sorted(v)}
    if isinstance(v, (list, tuple)):
        return [_digest_norm(x) for x in v]
    return v


# 仅记录、不判级的 values 前缀：不计入 core_digest，避免「补读数」被误判成输入变化
_RECORD_ONLY = {"C2": ("profile_dev_", "edge_", "corr", "legacy_metrics")}


def _core_values(c):
    vals = dict(c.get("values") or {})
    for pref in _RECORD_ONLY.get(c.get("id"), ()):
        vals = {k: v for k, v in vals.items() if not k.startswith(pref)}
    return vals


def _core_digest(checks):
    """除 C6 与记录项外的判据指纹——只用来区分「判据扩展」与「输入变了」。"""
    payload = [[c.get("id"), c.get("level"), _digest_norm(_core_values(c))]
               for c in (checks or []) if isinstance(c, dict) and c.get("id") != "C6"]
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _sc_transition(prev, block):
    """digest 变了看是谁变了：只 C6 values 变 → metric_switched；其余变 → inputs_changed。"""
    pd, cd = (prev or {}).get("digest"), block.get("digest")
    if not pd or not cd or pd == cd:
        return None, None, None
    if (prev or {}).get("core_digest") and (prev or {}).get("core_digest") == block.get("core_digest"):
        pc = {c.get("id"): c for c in ((prev or {}).get("checks") or []) if isinstance(c, dict)}
        bc = {c.get("id"): c for c in (block.get("checks") or []) if isinstance(c, dict)}
        def _sig(c, core=True):
            vals = _core_values(c) if core else (c.get("values") or {})
            return (c.get("level"), _digest_norm(vals))
        def _changed(cmp):
            return sorted(i for i in set(pc) | set(bc)
                         if (pc.get(i) is None) != (bc.get(i) is None)
                         or (pc.get(i) is not None and cmp(pc[i]) != cmp(bc[i])))
        ids_core = _changed(lambda c: _sig(c, True))
        ids_all = _changed(lambda c: _sig(c, False))
        ids = ids_core or ids_all
        if ids == ["C6"]:
            return ("metric_switched", pd,
                    "C6 level driven by Jaccard-gated max(palette_deltae, mean_color_deltae) (2026-12-08); "  # name-ok: 说明串含量程编号 C6，不是资产名
                    "palette-only missed whole-image drift (+10: palette 0.26 vs true 3.05); "
                    "bare max() false-red on material-composition differences (shots_制服 mean 4.36); "
                    "C1–C5 unchanged")
        if ids == ["C2"]:
            return ("metric_switched", pd,
                    "C2 metric upgraded to edge_diff, record-only (2026-12-08); "
                    "corr/profile_dev retired from verdict; edge fields excluded from core_digest; "
                    "C1/C3–C5 unchanged")
        return ("metric_switched", pd,
                f"record-only metric expanded: {','.join(ids) or 'values'}; levels unchanged")
    return ("inputs_changed", pd, "C1–C5 读数或指纹变化")


def selfcheck_block(rep, prev=None, tag=None, now=None):
    """自洽报告 → asset.json 的 selfcheck 块（含 chronic 连续 warn 计数，按资产独立存放）。"""
    now = now or datetime.now().astimezone().isoformat(timespec="seconds")
    if not isinstance(rep, dict):
        return {"schema": 1, "status": "not_run", "tag": tag or "native_not_run",
                "checks": [], "semantic_check": None, "reference_anchor": None,
                "semantic_reason": "not implemented（VLM rubric 未建）"}
    checks = []
    for c in rep.get("checks") or []:
        if not isinstance(c, dict):
            continue
        c2 = {"id": c.get("id"), "level": c.get("level"), "msg": c.get("msg"),
              "values": c.get("values") or {},
              "escalate_under_strict": bool(c.get("escalate_under_strict"))}
        for k in ("cause", "summary", "evidence", "crop"):
            if c.get(k): c2[k] = c[k]
        checks.append(c2)
    prev_streak = (prev or {}).get("warn_streak") if isinstance(prev, dict) else {}
    core = _core_digest(checks)
    probe = {"digest": rep.get("digest") or "", "core_digest": core, "checks": checks}
    transition, t_from, t_detail = _sc_transition(prev if isinstance(prev, dict) else None, probe)
    streak = {}
    for c in checks:
        prev_n = int((prev_streak or {}).get(c["id"], 0))
        if c["level"] == "warn":
            streak[c["id"]] = prev_n + 1             # 断一次不进 streak = 清零
        elif transition == "metric_switched" and c["id"] == "C6" and prev_n:
            streak[c["id"]] = prev_n                  # 换尺子导致的「不 warn」不算断点，进度留到下轮
    block = {
        "schema": int(rep.get("schema") or 1),
        "generated": rep.get("generated") or now,
        "tool_rev": rep.get("tool_rev") or "view_selfcheck",
        "status": rep.get("status") or ("incomplete" if rep.get("n_untested") else "complete"),
        "overall": rep.get("overall") or str(rep.get("verdict") or "").lower(),
        "gate": rep.get("gate") or ("hard" if rep.get("n_fail") else "pass"),
        "views": sorted((rep.get("images") or {}).keys()),
        "images": rep.get("images") or {},
        "contact_sheet": rep.get("contact_sheet_path"),
        "color_report": rep.get("color_report_path"),
        "checks": checks,
        "checks_summary": [
            {k: c.get(k) for k in ("id", "level", "cause", "summary", "evidence", "crop") if c.get(k)}
            for c in checks if c.get("level") in ("fail", "warn", "untested")
        ][:3],
        "digest": rep.get("digest") or "",
        "core_digest": core,
        "transition": transition,
        "transition_from": t_from,
        "transition_detail": t_detail,
        "warn_streak": streak,
        "chronic_warn": any(n >= 3 for n in streak.values()),
        "c2": next((
            {"level": c.get("level"), "edge_verdict": (c.get("values") or {}).get("edge_verdict"),
             "edge_max_px": (c.get("values") or {}).get("edge_max_px"),
             "edge_max_run": (c.get("values") or {}).get("edge_max_run"),
             "edge_band_delta_max": (c.get("values") or {}).get("edge_band_delta_max"),
             "flagged_views": (c.get("values") or {}).get("edge_flagged_views")}
            for c in checks if c.get("id") == "C2"), None),
        "chronic_stale": any(n >= 6 for n in streak.values()),
        "semantic_check": None,
        "semantic_reason": "not implemented（VLM rubric 未建）",
        "reference_anchor": None,                     # 跨视图自洽的绝对锚点（参考立绘）；未接入
    }
    if transition == "metric_switched":
        retained = int((prev_streak or {}).get("C6", 0))
        block["transition_detail"] = f"{t_detail}；prev_streak_retained: {retained}"
    return block


def _sc_block_for(rep, prev, tag, old_schema):
    """组装 selfcheck 块；迁移来的块额外记 migrated_from，回填时分得清来源。"""
    block = selfcheck_block(rep, prev=prev, tag=tag)
    if tag == "migrated_not_run":
        block["migrated_from"] = old_schema
    return block


def _sc_history(old, block, limit=10):
    """最近 10 次自洽结论（generated/digest/overall/gate/status/views），幂等可回溯。"""
    keep = list(old or [])
    keep.append({k: block.get(k) for k in ("generated", "digest", "overall", "gate",
                                           "status", "views", "chronic_warn",
                                           "transition", "transition_from")})
    return keep[-limit:]


def load(p):
    if not p or not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)

def _fsha(p):
    """交付件在**固化这一刻**的内容指纹（分块读，纯 stdlib）。

    为什么必须由 manifest 写：`backup_manifest.sha256` 是「全树重算」的快照，doctor 每次
    都覆盖它，于是 `status_scan` 的 mtime 复核只能证明「距上次重算以来没变」——真重导过
    只要跑过一次 doctor 就永久洗成 `copy_only`（2026-12-01 台账审计：8 件 mtime 比冻结晚
    1.3~16.3h，仓内最早的清单快照已晚于该 mtime，判据不可证伪）。随读数一起冻结的这份
    才是「探针所测的那份内容还在不在」的自证基准。件读不到 → None（判据退回备份清单）。
    """
    if not p or not os.path.exists(p):
        return None
    try:
        import hashlib
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for blk in iter(lambda: f.read(1 << 20), b""):
                h.update(blk)
        return h.hexdigest()
    except OSError:
        return None


def _resolve_out_ptr(raw):
    """asset.json 里的交付指针（仓库相对 / 绝对）→ 绝对路径。"""
    if not raw:
        return None
    return raw if os.path.isabs(raw) else os.path.join(_REPO_PATH, *raw.replace("\\", "/").split("/"))


def _part_map_check_block(glb, map_ptr, out_path):
    """deliver 固化前校验 `files.part_map` 侧车；不一致直接 rc=2 拒绝落盘。

    映射表绑定 glb_sha256 与 declared_ids。重导 GLB 后忘记核对映射，若静默通过，
    下游会按旧 ID→role 选错件；这里把「陈旧/损坏映射」挡在台账落盘之前。
    返回可写入 `checks.part_map` 的证据块；PASS 才返回。
    """
    from part import part_map as pm
    raw = str(map_ptr).replace("\\", "/")
    cands = [raw] if os.path.isabs(raw) else [
        os.path.join(os.path.dirname(os.path.abspath(out_path)), raw),
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(out_path))), raw),
        os.path.join(_REPO_PATH, raw),
    ]
    mp_path = next((c for c in cands if os.path.isfile(c)), None)
    if not mp_path:
        _die("PART_MAP_MISSING: files.part_map=%r 在盘上找不到（找了 %s）" % (map_ptr, cands))
    res = pm.check(glb, mp_path)
    if res.get("verdict") != "PASS":
        codes = "; ".join("%s: %s" % (c.get("code"), c.get("msg"))
                          for c in (res.get("codes") or []))
        _die("PART_MAP_FAIL: %s（%s）——重导后先核对映射并升 map_rev，再重跑 deliver"
             % (map_ptr, codes))
    try:
        with open(mp_path, encoding="utf-8") as fh:
            map_rev = json.load(fh).get("map_rev")
    except (OSError, ValueError):
        map_rev = None
    return {
        "verdict": res["verdict"], "tool_rev": pm.PART_MAP_REV, "map_rev": map_rev,
        "map": str(map_ptr), "src_sha256": res["glb_sha256"][:16],
        "glb_sha256": res["glb_sha256"],
        "total_parts": res["total_parts"], "mapped_parts": res["mapped_parts"],
        "total_vertices": res["total_vertices"],
        "mapped_vertices": res["mapped_vertices"], "coverage": res["coverage"],
        "codes": res["codes"],
    }


def _rewrite_preserving(path, mutate):
    """外科式改一个已有 asset.json：只动 `mutate(doc)` 返回的键，保持原缩进与行尾。

    与 `--backfill-over` 同一套规矩（实测整份重跑会洗掉 geometry/rig 段），diff 才看得清
    是补数还是改版。改完 `raise SystemExit(0)` 由调用方决定。
    """
    with open(path, encoding="utf-8", newline="") as f:
        raw = f.read()
    doc = json.loads(raw)   # 外科式补写保持最小 diff：不在这里迁 schema（迁移只走整份重建，见 docs/1126 §九）
    mutate(doc)
    lines = raw.splitlines()
    ind = (len(lines[1]) - len(lines[1].lstrip())) if len(lines) > 1 else 2
    nl = "\r\n" if "\r\n" in raw else "\n"
    txt = json.dumps(doc, ensure_ascii=False, indent=ind or 2).replace("\n", nl)
    if not raw.endswith("\n"):
        txt = txt.rstrip("\r\n")
    elif not txt.endswith("\n"):
        txt += nl          # 原本有行尾就保留，否则每次外科补写都多一条「删掉最后换行」的噪声 diff
    _enforce_contract(doc, path, require_full=False)   # 12-05：外科式补写不许把坏形状写深一层
    # R43-F3：原子落盘（原 write 非原子——中途崩会把 asset.json 写成半截）
    atomic_write_text(path, txt, newline="")
    return doc


def files_sha(blend=None, glb=None, vrm=None, from_files=None):
    """交付件内容指纹 → `{"glb_sha": ..., "blend_sha": ..., "vrm_sha": ...}`，写进 asset.json 的 files 段。

    这是「冻结时刻所测内容」的自证基准：`backup_manifest.sha256` 会被 doctor 全树重算覆盖，
    只能证明「距上次重算以来没变」。算不出的件 → 省略该键，`status_scan` 自动退回备份清单口径
    （判据变弱但不误杀）。`from_files` = 已写好的 files 段（事后补写时按指针解析文件）。
    """
    out = {}
    # vrm 指针（files.vrm，ADR-001 样板件）同样进指纹通道：VRM 件重生成（如 licenseUrl 修复）
    # 后 --stamp-sha 一并刷新，别让它停在旧 sha 上假绿（2026-12-02 引擎实测轮补）。
    for key, path in (("blend", blend), ("glb", glb), ("vrm", vrm)):
        if not path and isinstance(from_files, dict):
            path = _resolve_out_ptr(from_files.get(key))
        h = _fsha(path) if path else None
        if h:
            out[f"{key}_sha"] = h
    if out and "sha_src" not in out:
        out["sha_src"] = "stamped" if from_files is not None else "freeze"
    return out


_STATUS_RANK = {"BLOCKED": 3, "PASS_WITH_LIMITS": 2, "PASS": 1}


def _worst_status(*statuses):
    """多服装状态取最坏：BLOCKED > PASS_WITH_LIMITS > PASS（docs/715 §四②）。"""
    valid = [s for s in statuses if s in _STATUS_RANK]
    return max(valid, key=_STATUS_RANK.get) if valid else "PASS"


def _infer_primary_outfit(refs, asset_json):
    """从 refs.character_art 的服装层目录推断顶层 files 属于哪套（仅当目录真实存在）。

    存量多服饰资产（如芳乃）没有 `files.primary_outfit`；首次交付旁套时顺手补写，
    免去 status/overlay 靠 `gen_outfit` 或「顶层默认」猜。
    """
    try:
        from rigcheck_util import implicit_main_outfit
        return implicit_main_outfit(refs or {}, os.path.dirname(os.path.abspath(asset_json))) or ""
    except Exception:
        return ""


def _file_block(blend, glb, old=None):
    """一套服装的交付文件块（files 顶层 / files.outfits.<服装> 共用同一形状）。

    顶层 files 是主服装指针 + 兼容旧读取链；`files.outfits.<服装>` 存非主服装，
    字段与顶层同形（blend/glb/mb/指纹），这样 status/deliver 读一处就够。
    """
    old = old if isinstance(old, dict) else {}
    block = {
        "blend": _norm(blend),
        "glb": _norm(glb),
        "blend_mb": round(os.path.getsize(blend) / 1048576, 1) if blend and os.path.exists(blend) else None,
        "glb_mb": round(os.path.getsize(glb) / 1048576, 1) if glb and os.path.exists(glb) else None,
        **files_sha(blend=blend, glb=glb),
    }
    # gen_* 是手工登记的选版生成源事实，重跑该服装的 deliver 不能洗掉（docs/714 §五）
    for k, v in old.items():
        if k.startswith("gen_"):
            block[k] = v
    # 只补读数、没传新文件时保留旧冻结指纹；传了新文件则新指纹优先（不能被旧值覆盖）。
    # `stage` 同律：阶段指针是**手工事实**（1005 §七之二 决策：落到服装层），重跑 deliver 不许洗掉
    # ——与 known_limits / gen_* 一个道理：洗掉后台账就退化成「只有读数、没有位置」。
    for k in ("blend_sha", "glb_sha", "sha_src", "sha_stamped", "stage", "use_tier"):
        if k not in block and k in old:
            block[k] = old[k]
    return block


# 180 的 worst[:3] 指纹：同一轮 probe_deform 对同一件是确定性的，逐字相等才认定同轮
# （按文件名 reports/<asset>_deform.json 找会漏掉 unicorn_tripo 与 probe_frame_* 两种命名）。
def worst_fingerprint(rs):
    return [(w.get("bone"), w.get("max_mm"), w.get("gt_edge")) for w in (rs or [])[:3]]


def peak_of(all_poses):
    """all_poses 里**按 max_mm** 最坏的一条（台账「形变最坏」该用它）。

    探针的 `worst` 是按 `(gt_edge, max_mm)` 排序截断的（probe_deform.py:355），所以
    `worst[0].max_mm` 是「撕边最多的那个姿态的峰值」，不是全量峰值——8 件实测 7 件低报
    （芳乃 64.87 显示 vs 139.31 真值，碧蓝独角兽 48.77 vs 83.38），`worst_bone` 归因也跟着偏。
    """
    rows = [r for r in (all_poses or []) if isinstance(r.get("max_mm"), (int, float))]
    return max(rows, key=lambda r: r["max_mm"]) if rows else None


def s3_block(s3):
    """g1gate --json → checks.g1gate（R41-F2：G1 白模出口体检 / 绑定 U1 入口的机器证据）。

    判据版本随读数走（与 glb_gate 同款）：g1gate_rev 记成 tool_rev，status 可比对。
    checks 只留非 PASS 行（PASS 行没有行动信息）；readouts 保全三数/件数/岛数，
    rev=2 起另含 lineage_guess / strata（同线分位）。
    topk（前 3 件 + bbox/高度带）单独冻结：这是"计数不是位置"的落点——
    没有它，台账只能说"有几件可疑"，说不出"可疑在哪"。
    """
    return {
        "verdict": s3.get("verdict"),
        "rc": s3.get("rc"),
        "tool_rev": s3.get("g1gate_rev"),
        "src_file": os.path.basename(str(s3.get("file") or "")),
        "src_sha256": s3.get("src_sha"),
        "checks": [c for c in (s3.get("checks") or [])
                   if isinstance(c, dict) and c.get("level") != "PASS"],
        "readouts": s3.get("readouts"),
        "topk": s3.get("topk") or [],
    }


def split_block(sg):
    """split_gate --out → checks.split（拆件形态门禁的机器证据）。

    为什么进账：`skillxref` ③ 点过名——U1 的拆件门跑完没有落点，等于没跑过；
    ④ deliver 链不含拆件闸，拆件 FAIL 也照交。冻结 verdict + 统计 + 非 PASS 行，
    交付台账才能回答「这件到底拆没拆、谁判的」。
    """
    codes = [c for c in (sg.get("codes") or [])
             if isinstance(c, dict) and str(c.get("level", "")).upper() != "PASS"]
    return {
        "verdict": sg.get("verdict"),
        "tool_rev": sg.get("split_gate_rev") or sg.get("rev"),
        "file": os.path.basename(str(sg.get("file") or "")),
        "stats": sg.get("stats"),
        "codes": codes,
    }


def shots_block(path):
    """deliver_shots.json → checks.shots（图那一半的机器证据）。

    为什么进账：只把 PNG 落在件目录里，下一轮无从判断「这张图是哪一版 glb、哪个引擎、
    哪一次渲染」；有了 dir + 双 sha256 + epoch，图和数才是同一条链上的两份证据。
    读不出来就返回 ok=False + error，不冒充「图已留」。
    """
    try:
        with open(path, encoding="utf-8") as f:
            sj = json.load(f)
    except (OSError, ValueError) as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}", "src_file": os.path.basename(str(path))}
    return {
        "ok": bool(sj.get("ok")),
        "dir": sj.get("dir"),
        "contact": os.path.basename(str(sj.get("contact") or "")) or None,
        "contact_sha256": sj.get("contact_sha256"),
        "source_sha256": sj.get("source_sha256"),
        "epoch": sj.get("epoch"),
        "size": sj.get("size"),
        "sidecar": bool(sj.get("sidecar")),
        "views": len(sj.get("views") or []),
        "taken_at": sj.get("taken_at"),
        "src_file": os.path.basename(str(path)),
    }


def merge_limits(old, new, reset=False):
    """known_limits 的保全规则：与 refs 同一套——重跑 manifest 不主动洗掉手工条目。

    - reset=True：显式清空（只保留本次 --note）；
    - new 为空：**保留旧条目**（这是 2026-11-28 多次「重跑 deliver 洗掉 known_limits」的根因）；
    - 否则：以本次 --note 为新列表（保持 deliver「一次给全量」的语义）。
    """
    old = list(old or [])
    new = list(new or [])
    if reset:
        return new
    return new if new else old


# 仓库根 = _rigcheck/ 的上一级。比较用 normcase（Windows 大小写不敏感），
# 输出用原始大小写——否则 Windows 上 relpath 会把 README.md 写成 readme.md，
# Linux 侧大小写敏感时解不开（R11-F4 / 分发测试实测）。
_REPO_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir))
_REPO_ROOT = os.path.normcase(_REPO_PATH)


def _norm_bases():
    """_norm 的基准仓根序列（2026-12-03 账本搬家）。

    指针口径 = 「相对件实际住的仓根」：交付件住 dist 就写 dist 根相对（pack_stage 按 dist 根读），
    生成源住 assets 就写 assets 根相对（存量 dist 账的 gen_* 全是这形，2026-12-04 芳乃实测）。
    rigcheck-assets / rigcheck-dist 物理上是主仓子目录，`main/…` 也罩得住嵌套件——
    **嵌套仓先判、主仓垫底**，否则存量 `千恋万花-*/…` 写法全被加前缀冲掉。
    读侧对偶 status_scan._resolve_ptr 同口径（先同根后跨根、第一个存在为准）。
    """
    from rigcheck_util import auto_bind_root
    bases = [os.path.join(_REPO_PATH, "rigcheck-assets")]
    br = auto_bind_root(_REPO_PATH)          # 子目录布局优先，兄弟布局兜底（同一实现）
    if br:
        bases.append(str(br))
    bases.append(_REPO_PATH)
    return [b for b in bases if os.path.isdir(b)]


def _norm(p):
    """把交付文件路径归一化：仓库内的绝对路径转成相对**所属仓根**的相对路径（正斜杠、保留大小写）。

    资产 .blend/.glb 按白名单不进 git，asset.json 若锁死绝对路径，
    换机器/挪目录即失效（莲交付件丢失即此隐患）。统一存相对路径更稳。
    """
    if not p:
        return p
    # 外平台绝对路径（POSIX 上的 `Z:/…`、`Z:\…`）：本机 os.path 不认它是绝对，
    # abspath 会把它当**相对**路径拼上 CWD → 产出 `_rigcheck/Z:/not/our/x.glb`
    # 这种伪相对路径写进权威账本（Linux 云端复现，12-05）。与下面「跨盘符 ValueError
    # 保留原样」同一口径：求不出相对就不改写。Windows 上 `Z:/…` 本来就进不了这个分支。
    if os.name != "nt" and re.match(r"^[A-Za-z]:[\\/]", p):
        return p
    # 已经是相对指针（`fixture.blend`、`千恋万花-丛雨/x.blend`）就**原样留着**。
    # 以前这里照样 abspath，于是「相对指针」被 cwd 解析再归一化，凭空长出 `_rigcheck/` 前缀——
    # 12-12 manifest golden 三件全红就是这条（probe 写相对、golden 也是相对，只有现算多前缀）。
    if not os.path.isabs(p):
        return p.replace("\\", "/")
    absp = os.path.abspath(p)
    norm = os.path.normcase(absp)
    try:
        for base in _norm_bases():
            rootn = os.path.normcase(base)
            if norm == rootn or norm.startswith(rootn + os.sep):
                # 正斜杠：Windows 上 os.path.relpath 会给反斜杠，asset.json 跨平台（Linux 渲染机/
                # 网页 viewer）解不开——与 backup_manifest.sha256 / status.json 的正斜杠口径统一（R10-F4）。
                return os.path.relpath(absp, base).replace(os.sep, "/")
    except ValueError:
        # 跨盘符等无法求相对路径的情形，保留原样
        pass
    return p


# 只对这几个键做数字转换。其余一律留字符串——`model=3.10` 若被转成 float 会变 3.1，
# 版本号这类标识一旦被数值化就再也还原不回来（2026-11-29）。
_GEN_NUMERIC = {"cost", "cost_credits", "face_count", "face_count_target",
                "islands", "texel", "seed", "seconds"}


def _coerce(k: str, v: str):
    """`--gen pbr=true` → True；`--gen cost=40` → 40；`--gen model=3.10` → "3.10"。"""
    low = v.strip().lower()
    if low in ("true", "yes"):
        return True
    if low in ("false", "no"):
        return False
    if k not in _GEN_NUMERIC:
        return v
    try:
        return int(low)
    except ValueError:
        pass
    try:
        return float(low)
    except ValueError:
        return v


def _parse_gen(pairs, variants):
    """把 `--gen k=v` / `--gen-variant "path|verdict|note"` 收成 generation 节。

    为什么不另立 gen.json：同资产 N 个生成件就是 N 份台账，撞 AGENTS「单台账」纪律，
    还要扩 .gitignore 白名单与 viewer glob。生成端信息放这里，交付实测仍归 files/checks，
    两边各管一段、一份文件说完（docs/124 §五）。
    """
    if not pairs and not variants:
        return None
    gen = {}
    for p in pairs:
        if "=" not in p:
            _die(f"--gen 要写成 key=value：{p!r}")
        k, v = p.split("=", 1)
        k = k.strip()
        if k == "variants":
            _die("variants 用 --gen-variant 传，不要塞进 --gen")
        gen[k] = _coerce(k, v)
    out = []
    for v in variants:
        parts = [x.strip() for x in v.split("|")]
        item = {"path": _norm(parts[0])}
        if len(parts) > 1 and parts[1]:
            item["verdict"] = parts[1]
        if len(parts) > 2 and parts[2]:
            item["note"] = parts[2]
        out.append(item)
    if out:
        gen["variants"] = out
    return gen


_VIEW_KEYS = {"front", "left", "right", "back", "tpose", "sheet", "figma", "lineart"}


def _apply_ref_edits(refs, ref_art, ref_views):
    """只改 refs：--ref-art 写顶层 character_art，--ref-view 写 outfits.<服装>。

    这是 manifest 里唯一的 refs 写入点；调用方必须只传已有的 asset.json（见 main 的
    metadata-only 分支），不能走整份重建——否则 files/bind/geometry/rig/checks 会被洗掉。
    """
    if ref_art:
        refs["character_art"] = ref_art
    for item in ref_views:
        eq = item.find("=")
        if eq <= 1 or eq + 1 >= len(item) or "." not in item[:eq]:
            _die(f"--ref-view 格式应为 OUTFIT.KEY=REL：{item!r}")
        head, rel = item[:eq], item[eq + 1:]
        outfit, key = head.rsplit(".", 1)
        # 防呆：OUTFIT.views.KEY 会把「OUTFIT.views」当服装名，静默写出伪服装键
        # （丛雨实测：「校服.views」/「居家服.views」就是这么来的——docs/715 §末尾的示例命令本身就多写了一层 .views）。
        if "." in outfit:
            _die(
                f"--ref-view 的服装名不能含点：{item!r}\n"
                f"  正确写法（views 是内部段名，不写进参数）：--ref-view {head.split('.')[0]}.{key}={rel}"
            )
        if key == "character_art":
            refs.setdefault("outfits", {}).setdefault(outfit, {})["character_art"] = rel
        elif key in _VIEW_KEYS:
            refs.setdefault("outfits", {}).setdefault(outfit, {}).setdefault("views", {})[key] = rel
        else:
            _die(f"--ref-view 未知 KEY={key!r}（可用：character_art / {'/'.join(sorted(_VIEW_KEYS))}）")


def _checks_from_probe(probe, src_path):
    """→ `checks` 段落（deform_probe / 可选 deform_pose）。搬自 main，逻辑逐字未改。

    只读入参：`probe` 是 glb_probe 的 JSON，`src_path` 只用于 `src_report` 追源。
    独立成函数不是为了短：这里 8 处「别低报」的口径注释（180 / 181 / R38-F6 /
    R39-F1）混在 767 行里没人会读到，读不到就会再犯一次。
    """
    if not probe:
        return {}          # 没传 --probe 与「传了空文件」同义：不产段
    out = {}
    # 180：worst 是「最坏前几条」，把它们的 gt_edge 相加当「超线边总数」会低报 3.6~16 倍
    # （实测 8 件：独角兽 1,545 显示 vs 6,247 真值、祭 6,625 vs 105,733）。
    # 真值在探针的 all_poses（截断前全量），固化成 over_total 随读数一起走。
    _ap = probe.get("all_poses") or []
    # 读数出处（R38-F6）：新报告自带 measured_from；存量报告没有该字段时按 blend 路径判
    # （glb_probe 把 blend 回填成 GLB 路径，故「.glb 结尾」= GLB 侧）。判不出就 None，
    # 不猜——宁可在 status 里显示「来源未记」也不给一个看起来确定的假来源。
    _mf = probe.get("measured_from")
    if not _mf:
        _b = str(probe.get("blend") or "").lower()
        _mf = "glb" if _b.endswith(".glb") else ("blend" if _b else None)
    # 峰值同族补第二个数（12-01 审计）：worst 按 gt_edge 排序截断，`worst[0].max_mm` 是
    # 「撕边最多姿态的峰值」而非全量峰值——8 件实测 7 件低报（芳乃 64.87 vs 真 139.31）。
    _pk = peak_of(_ap)
    out["deform_probe"] = {
        "armature": probe.get("armature"),
        # 被测件归属：探针侧一直写 `blend`，固化时丢掉 → 任务卡只能拿「37% 坏姿态」
        # 去卡一件不知道是哪份 blend 的账（docs/1108 §八）。原样带过去。
        # 2026-12-11：这条**原样透传**漏了 `_norm`，探针侧写的是绝对路径 ⇒ asset.json
        # 里只有这一段锁死本机路径（toollint 规则 13 只报它一份，实测鞍马小春）。
        # 透传字段也要归一，否则「写侧单源」在 passthrough 处就断了。
        **({"blend": _norm(probe.get("blend"))} if probe.get("blend") else {}),
        **({"src_sha": probe.get("src_sha")} if probe.get("src_sha") else {}),
        # 判据版本随读数走（R39-F1）：探针侧的探针版本，固化后 status 才能报「判据漂移」。
        "tool_rev": probe.get("tool_rev"),
        # 读数「从哪儿量的」＋「哪些形变引擎里没有」（R38-F6）：此前 non_exported_modifiers
        # 在探针侧采集、stdout 里明写「读数偏乐观」，固化时整段丢弃 → asset.json 看不出
        # 这份 over_total/peak_mm 是 .blend 侧读数，交付通道里没有任何痕迹能揭穿它。
        "measured_from": _mf,
        "non_exported_modifiers": [
            {"mesh": x.get("mesh"), "type": x.get("type")}
            for x in (probe.get("non_exported_modifiers") or []) if isinstance(x, dict)
        ][:8],
        "double_deform_fixed": probe.get("double_deform_fixed") or [],
        # 偏乐观 = .blend 侧读数 + 存在不随 GLB 走的修改器。给一个显式词，consumer 不用
        # 自己拿两个字段拼判据（status 会据此点名要求重跑 deliver）。
        **({"readout_caveat": "blend_side_optimistic"}
           if (_mf != "glb" and probe.get("non_exported_modifiers")) else {}),
        "poses_run": probe.get("poses_run"),
        "failed_poses": probe.get("failed_poses"),
        "over_total": sum((r.get("gt_edge") or 0) for r in _ap) if _ap else None,
        "over_poses_listed": len(_ap) or None,
        **({"peak_mm": _pk.get("max_mm"), "peak_bone": _pk.get("bone"),
            "peak_axis": _pk.get("axis"), "peak_deg": _pk.get("deg"),
            "peak_gt_edge": _pk.get("gt_edge")} if _pk else {}),
        # 出处随数走（181）：存量件吃过亏——报告按「件」命名（unicorn_tripo / probe_frame_*），
        # 按 reports/<asset>_deform.json 猜会认错轮次
        "src_report": os.path.basename(src_path),
        "probe_generated": probe.get("generated"),
        # 旋转被约束接管（Rigify 的 DEF 骨）的次数：>0 说明这份工程的形变数字不完整，
        # 不是资产坏，是量错了对象——得用 glb_probe.py 量导出的 GLB。
        "poses_blocked": probe.get("poses_blocked") or 0,
        "blocked_bones": probe.get("blocked_bones") or [],
        "gate_mm": probe.get("gate_mm"),
        "height_m": probe.get("height_m"),
        "worst": probe.get("worst", [])[:5],
        "bone_axis_outside": [
            {"bone": b["bone"], "outside": b["outside"], "stations": b["stations"],
             "max_dist_mm": b["max_dist_mm"]}
            for b in probe.get("bone_axis", []) if b["outside"] > 0
        ][:6],
        "roll_flags": probe.get("roll_flags", [])[:6],
    }
    # 新口径判词（2026-12-06）：只在新探针（带 deform_verdict）上写，存量读数不加键——
    # 老报告没有 p99 全量，凭空补 verdict_* 会让 asset.json 看起来像按新口径重判过。
    if isinstance(probe.get("deform_verdict"), dict):
        _dv = probe["deform_verdict"]
        out["deform_probe"].update({
            # failed_poses 仍是「任一边超线」的历史口径，下游判 PASS 走 verdict_failed_poses；
            # 两列并排，口径差（长边/尾部）一眼可见。
            "verdict_failed_poses": _dv.get("failed_poses"),
            "verdict_caliber": probe_caliber(probe),
            "failed_poses_p99": _dv.get("failed_p99"),
            "failed_poses_spike": _dv.get("failed_spike"),
            "over_by_obj": _dv.get("over_by_obj") or None,
            "over_long": _dv.get("over_long"),
            "over_short": _dv.get("over_short"),
        })
    # 命名复合姿态（P2）：多骨同时摆，对接 forge 的绑定验收口径。
    # 单独成节，不并进 deform_probe 的 worst（那是单骨扫描）。
    np_runs = [r for r in probe.get("named_poses", []) if "gt_edge" in r]
    np_skipped = probe.get("named_pose_skipped") or 0
    if np_runs or np_skipped:
        # 一个姿态都没匹配到也要留痕：否则「0/48 通过」和「根本没跑」在 asset.json 里长得一样。
        out["deform_pose"] = {
            "named_pose_runs": probe.get("named_pose_runs"),
            "named_pose_failed": probe.get("named_pose_failed"),
            "named_pose_skipped": np_skipped,
            "named_pose_blocked": probe.get("named_pose_blocked") or 0,
            # 同一份探针报告出来的，版本号跟 deform_probe 走（R39-F1）。
            "tool_rev": probe.get("tool_rev"),
            "worst": sorted(np_runs,
                            key=lambda r: (r["gt_edge"], r["max_mm"]), reverse=True)[:5],
        }
    return out

def _checks_from_anim(anim):
    """→ `checks` 段落（anim_probe）。搬自 main，逻辑逐字未改。

    逐边跨帧最坏是动作侧真值（anim_probe 已算，manifest 原先整段丢掉）；
    `frames` 与 `frames_sampled` 双写是存量兼容——app.js 曾把「采样帧数」当
    「全片帧数」标（180 的教训），键名里的 sampled 就是那次的疤。
    """
    if not anim:
        return {}
    out = {}
    frames = anim.get("frames", [])
    # 180：逐边跨帧最坏是动作侧真值（anim_probe L118-124 已算，manifest 原先丢掉不固化）；
    # by_action[k].frames 只是「采样到的帧数」（deliver --step 默认 4），不是动作总帧数——
    # 原先 app.js 直接标「N 帧」，25% 采样冒充全片。键名改成 frames_sampled，让口径自己说话。
    es = {e.get("action"): e for e in (anim.get("edge_summary") or [])}
    by_action = {}
    for f in frames:
        key = f["action"]
        cur = by_action.setdefault(key, {"max_mm": 0.0, "frames_sampled": 0, "worst_frame": None})
        cur["frames_sampled"] += 1
        if f["max_mm"] > cur["max_mm"]:
            cur["max_mm"] = f["max_mm"]
            cur["worst_frame"] = f["frame"]
    for key, cur in by_action.items():
        cur["frames"] = cur["frames_sampled"]        # 旧键保留（存量 asset.json 与 status_scan 在读）
        e = es.get(key) or {}
        cur["edges_over_gate"] = e.get("edges_over_gate")
        cur["edges_total"] = e.get("edges_total")
    out["anim_probe"] = {
        "armature": anim.get("armature"),
        "gate_mm": anim.get("gate_mm"),
        # 判据版本随读数走（R39-F1）：glb_probe 侧与 anim_probe 侧各带一个，取本读数里的。
        "tool_rev": anim.get("tool_rev"),
        "frames_sampled": len(frames),
        "by_action": by_action,
    }
    return out


def _arg_parser():
    """命令行声明（24 个参数、65 行）——`main` 骨架里最不该占篇幅的一段。

    搬出来只为可读：想知道 manifest 能吃什么，只读这一个函数；
    想知道账怎么算，不必先翻过 24 条 add_argument。
    """
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset", help="资产 id；--check 时不需要")
    ap.add_argument("--check", metavar="ASSET_JSON", default="",
                    help="只读审计：按字段契约校一本现有 asset.json，不写盘。"
                         "errors → rc 2，提醒 → ·，全过 → rc 0")
    ap.add_argument("--repair-notes", action="store_true",
                    help="存量账修复（只动 checks 段）：把 *_note 的字符串值包成 {\"note\": ...}（契约要求 dict），"
                         "然后原子落盘；不能与其他重建/ref 参数同用")
    ap.add_argument("--kind", default="character")
    ap.add_argument("--source", default="")
    ap.add_argument("--blend")
    ap.add_argument("--glb")
    ap.add_argument("--gate")
    ap.add_argument("--probe")
    ap.add_argument("--anim", help="anim_probe.py 输出的 JSON（真实动作逐帧形变）")
    ap.add_argument("--split", help="split_gate.py --out 的 JSON（拆件形态门禁；"
                                    "落到 checks.split，deliver 的 1/5 步）")
    ap.add_argument("--selfcheck", help="view_selfcheck 报告 JSON（<shots_dir>/selfcheck.json）；"
                                        "缺省 = native_not_run，不冒充通过（docs/1126 §三）")
    ap.add_argument("--g1gate", help="g1gate.py --json 输出的 JSON（G1 白模出口体检总判定；"
                    "冻结进 checks.g1gate，让绑定 U1 入口有机器证据「G1 出口体检已过」）")
    ap.add_argument("--shots", help="deliver_shots.py 落的 deliver_shots.json（deliver --shots auto 产出）；"
                                    "冻结进 checks.shots：目录 / contact sha256 / 源 glb sha256 / epoch，"
                                    "让这张现状图能被 view_signature 认领，而不是无血缘图")
    ap.add_argument("--bind", default="-",
                    help="ok / no-weights / no-modifier / names-mismatch / na / -；"
                         "na = 本件不打算绑定（静态展示件/高面数道具），绑定与形变/动作判据不适用")
    ap.add_argument("--outfit", default="",
                    help="多服饰交付：把本次 --blend/--glb/读数写进 "
                         "files.outfits.<服装>，不覆盖顶层主服装指针（docs/715 §四①）")
    ap.add_argument("--primary-outfit", default="",
                    help="声明顶层 files 属于哪套服装：写 files.primary_outfit；"
                         "单用（不带交付参数）= 只改这一个键")
    ap.add_argument("--stage", default="",
                    help="把阶段指针固化进台账：不带 --outfit 写 `files.stage`（主服装），"
                         "带 --outfit 写 `files.outfits.<服装>.stage`。形如 S4 / S3.5。"
                         "单用 = 只改这一个键（1005 §七之二 决策：阶段指针落到服装层，"
                         "asset.json 是机读真源，说明.md 只留人读入口）")
    ap.add_argument("--stage-gen", default="",
                    help="把生成侧 G-阶段写进 `files.stage_gen`（ADR-007）。形如 G0–G4。"
                         "单用 = 只改这一个键，与 --stage 互斥")
    ap.add_argument("--use-tier", default="",
                    help="资产用途档位 → files.use_tier：full_swap（默认，可换装/生产，须部件拆分）"
                         " / fixed_outfit（固定服装：拆件形态只记录不拦）。"
                         "单用 = 只改这一个键；随 deliver 传 = 写进新台账")
    ap.add_argument("--note", action="append", default=[])
    ap.add_argument("--reset-limits", action="store_true",
                    help="显式清空 known_limits 再只写本次 --note"
                         "（默认：--note 为空时保留旧条目，防止重跑洗掉）")
    ap.add_argument("--backfill-verdict", action="store_true",
                    help="只往现有 asset.json 的 checks.deform_probe 补新口径判词"
                         "（p99>门 或 max>2×门，2026-12-06），不重跑探针、不动其它段")
    ap.add_argument("--backfill-over", action="store_true",
                    help="只往现有 asset.json 补 checks.deform_probe.over_total（180），"
                         "不重跑整份 manifest（存量件重跑会改坏 rig.animations 等交付事实）")
    ap.add_argument("--stamp-sha", action="store_true",
                    help="只往现有 asset.json 的 files 段补交付件内容指纹（glb_sha/blend_sha，"
                         "标 sha_src=stamped），给 status_scan 一个不随 doctor 重算漂移的"
                         "新鲜度基准；不重跑探针、不动其它段")
    ap.add_argument("--gen", action="append", default=[],
                    metavar="K=V",
                    help="生成端信息，可重复：vendor=hunyuan model=3.0 topology=triangle "
                         "job=<id> ref=<相对路径> cost=40")
    ap.add_argument("--gen-variant", action="append", default=[],
                    metavar="PATH|VERDICT|NOTE",
                    help="同资产的多个生成件，可重复（小春=混元件+tripo 件）："
                         "\"obj原始模型（混元3d-3.0）/小春.obj|rigfit OK|1 连通块\"")
    ap.add_argument("--ref-art", default="",
                    help="基准立绘（设定图）相对资产目录的路径，如 "
                         "校服-三视图/立绘姿势/朝武芳乃-原始立绘.png；"
                         "写进 asset.json 的 refs.character_art（顶层主服装槽），"
                         "run.py overlay / --all 就靠它自动取基准。"
                         "多服饰的第二套请用 --ref-view <服装>.character_art=REL，"
                         "别用 --ref-art 覆盖顶层。只改 refs、不重建交付段，且要求 asset.json 已存在")
    ap.add_argument("--ref-view", action="append", default=[],
                    metavar="OUTFIT.KEY=REL",
                    help="服装视角登记（存储 v2 权威层），可重复。OUTFIT=服装名（如 常服），"
                         "KEY=character_art/front/left/right/back/tpose/sheet/figma/lineart；"
                         "REL=资产目录相对路径（指向任意现有位置，不搬文件）。"
                         "只改 refs、不重建交付段，且要求 asset.json 已存在。"
                         "KEY=character_art 写 refs.outfits.<服装>.character_art，"
                         "其余写 refs.outfits.<服装>.views.<KEY>。"
                         "单服装资产可不建 outfits，用 --ref-art 一条即够。")
    ap.add_argument("--out", help="asset.json 输出路径；--check 时不需要")
    return ap


def _verdict(rec, bind_val, probe, anim, checks, kept_deform, kept_anim, kept_anim_gate):
    """→ (status, reasons_new)。搬自 main，判据逐字未改。

    这里是全仓唯一把「读数」翻成「判词」的地方，四条 bad 各自有来历：
      · gate_bad  —— GLB 结构性错误（骨架/权重/网格），直接 BLOCKED；
      · bind_bad  —— BLENDER 侧权重缺失，同样 BLOCKED；
      · probe_bad —— 单骨形变超 gate（用**本次**读数；没重跑才回落到旧读数）；
      · anim_bad  —— 文件自带动作逐帧超 gate（同上回落逻辑）。
    只在本次重跑该维度时才写 reasons，避免与「保留的旧 reasons」重复两条措辞（R41 审计）。
    """
    gate_bad = bool(rec and rec.get("verdict") == "FAIL")
    # bind="na"（静态展示件）：绑定/形变/动作三条判据整体不适用，只留结构闸门。
    # 不是「绑定算过」——asset.json 里读得到 na，下游据此知道本件从未被绑过。
    _static = bind_val == "na"
    bind_bad = bind_val in {"no-weights", "no-modifier", "names-mismatch"}
    # 坏姿态数走读侧唯一实现：新报告用 deform_verdict（p99>gate 或 max>2×gate），
    # 老报告回落到 failed_poses（任一条边超 gate）。回落不重判——老读数没有 p99 全量。
    probe_bad = (probe_failed_poses(probe) > 0 if probe is not None
                 else probe_failed_poses(kept_deform) > 0)
    anim_bad = (bool(anim.get("gate_mm") and any(
                    a["max_mm"] > anim["gate_mm"]
                    for a in (checks.get("anim_probe") or {}).get("by_action", {}).values()))
                if anim is not None else bool(kept_anim_gate and any(
                    (a.get("max_mm") or 0) > kept_anim_gate
                    for a in (kept_anim.get("by_action") or {}).values()
                    if isinstance(a, dict))))
    if _static:
        # 静态展示件：三条绑定侧判据整体不适用（读数仍留在 checks 里，只是不进判词），
        # 否则一件没有骨架的雕像会永远 BLOCKED。
        bind_bad = probe_bad = anim_bad = False

    if gate_bad or bind_bad:
        status = "BLOCKED"
    elif probe_bad or anim_bad:
        status = "PASS_WITH_LIMITS"
    else:
        status = "PASS"
    reasons_new = []
    if anim_bad and anim is not None:
        worst = max(checks["anim_probe"]["by_action"].items(), key=lambda kv: kv[1]["max_mm"])
        reasons_new.append(
            f"文件自带动作本身超线：{worst[0]} 帧 {worst[1]['worst_frame']} 达 {worst[1]['max_mm']:.0f}mm"
            f"（gate {anim['gate_mm']:.1f}mm）")
    elif anim_bad:
        reasons_new.append("文件自带动作超线：沿用上次 anim_probe 读数（见 checks.anim_probe）")
    # status 与判词对齐（R41 审计 B 缺口）：形变超线历来只进 status 不进 reasons，
    # PASS_WITH_LIMITS 会变成「有判词却无理由」。只在**本次重跑了 probe** 时写，
    # 沿用旧读数时旧 reasons 由下面的保留逻辑负责，避免同一维度两条措辞。
    if probe_bad and probe is not None:
        _dv = probe.get("deform_verdict") if isinstance(probe.get("deform_verdict"), dict) else {}
        _detail = ""
        if _dv:
            _detail = (f"（尾线 {_dv.get('failed_p99') or 0} + 尖峰 {_dv.get('failed_spike') or 0}；"
                       f"旧口径任一边超线会报 {probe.get('failed_poses') or 0}）")
        if _dv:
            reasons_new.append(
                f"形变超线：{probe_failed_poses(probe)} 个单骨姿态判定为坏{_detail}，"
                f"明细见 checks.deform_probe")
        else:
            reasons_new.append(
                f"形变超线：{probe.get('failed_poses') or 0} 个单骨姿态超 gate，"
                f"明细见 checks.deform_probe")
    if bind_val == "no-weights":
        reasons_new.append(
            "有顶点带权重的顶点数 < 网格顶点数（check_bind 的 weighted<verts），"
            "明细见 deliver 日志；注意这不等于「全部为空」，GLB 侧以 glb_gate/unweighted_vertices 为准")
    if gate_bad:
        reasons_new.append("GLB 结构性错误，见 checks.glb_gate.findings")
    if _static:
        reasons_new.append("静态件（bind=na）：绑定/形变/动作判据不适用，仅结构闸门有效")
    return status, reasons_new


def _mode_backfill_over(args, probe):
    """"--backfill-over：拿探针的 all_poses 全量重算 over_total/峰值，只改这一格。"

为什么独立：这是**整份重写的例外**——不重建账，只把「最坏前 N 条」那段的真值补正。
两道身份核对（armature/gate_mm/height_m/poses_run + worst[:3] 指纹）比什么都重要：
实测丛雨与独角兽的 gate_mm/height_m/poses_run 完全相同，只比那三项会放行拿错报告的补写。
    """
    if probe is None:
        _die("--backfill-over 需要 --probe（真值来自探针 all_poses 全量）")
    with open(args.out, encoding="utf-8") as f:
        raw = f.read()
    doc = json.loads(raw)
    dp = (doc.get("checks") or {}).get("deform_probe")
    if not dp:
        _die(f"{args.out} 没有 checks.deform_probe 段：先跑 deliver 再补")
    # 身份核对用 armature：实测两份不同资产的报告 gate_mm/height_m/poses_run 完全相同
    # （丛雨与独角兽都是 9.0 / 0.9995 / 438），只比这三项会放行拿错报告的补写。
    for k in ("armature", "gate_mm", "height_m", "poses_run"):
        if dp.get(k) is not None and probe.get(k) is not None and dp[k] != probe[k]:
            _die(f"--probe 与 asset.json 的 {k} 不一致（{probe[k]} vs {dp[k]}）"
                             f"——这份报告不是该件的，拒绝补写")
    rows = probe.get("all_poses") or []
    if not rows:
        _die("--probe 的 all_poses 为空：没有全量姿态，补不出真值")
    # 同轮指纹：armature 相同也可能是重跑（丛雨盘上 congyu_tripo 与 probe_frame_congyu_sym
    # 就差 1 个 failed_poses）。worst[:3] 逐字相同才认定同一轮——实测三件全中，
    # 而按文件名 reports/<asset>_deform.json 找会漏掉 unicorn_tripo 与 probe_frame_* 两种命名。
    _k = worst_fingerprint
    if dp.get("worst") and _k(dp["worst"]) != _k(probe.get("worst") or []):
        _die(f"--probe {os.path.basename(args.probe)} 的 worst[:3] 与 asset.json 不一致："
                         f"{_k(probe.get('worst') or [])} vs {_k(dp['worst'])}——不同探针轮次，拒绝混写")

    def _fill(d):
        p = d["checks"]["deform_probe"]
        p["over_total"] = sum((r.get("gt_edge") or 0) for r in rows)
        p["over_poses_listed"] = len(rows)
        p["over_src_probe"] = os.path.basename(args.probe)      # 出处自证：别再靠文件名猜
        p["over_src_generated"] = probe.get("generated")
        pk = peak_of(rows)                                      # 台账「形变最坏」该用的峰值
        if pk:
            p["peak_mm"], p["peak_bone"] = pk.get("max_mm"), pk.get("bone")
            p["peak_axis"], p["peak_deg"], p["peak_gt_edge"] = (
                pk.get("axis"), pk.get("deg"), pk.get("gt_edge"))

    _rewrite_preserving(args.out, _fill)
    sub = sum((w.get("gt_edge") or 0) for w in (dp.get("worst") or []))
    new = load(args.out)["checks"]["deform_probe"]
    print(f"BACKFILL_OVER {args.out}：over_total={new['over_total']}（{len(rows)} 姿态全量，"
          f"源报告 {new['over_src_probe']} @ {new['over_src_generated']}）"
          f"｜旧 worst[:5] 子集和 {sub}"
          + (f"｜峰值补写 {new.get('peak_mm')}mm @ {new.get('peak_bone')}"
             if new.get("peak_mm") is not None else "｜all_poses 无 max_mm，峰值未补"))
    raise SystemExit(0)


def _mode_backfill_verdict(args, probe):
    """--backfill-verdict：按新口径（p99>门 或 max>2×门）补写存量 asset.json 的判词。

    与 --backfill-over 同一套身份核对，理由也一样：盘上同轮报告不止一份（丛雨有
    congyu_deform 与 probe_frame_congyu_sym），只比 poses_run/gate 会拿错轮次。
    只改四格：verdict_failed_poses / verdict_caliber / failed_poses_p99 / failed_poses_spike；
    旧的 failed_poses（任一边超线）原样保留——它是历史口径，不是待修的错误。
    """
    if probe is None:
        _die("--backfill-verdict 需要 --probe（真值来自探针 all_poses 全量）")
    with open(args.out, encoding="utf-8") as f:
        doc = json.loads(f.read())
    dp = (doc.get("checks") or {}).get("deform_probe")
    if not dp:
        _die(f"{args.out} 没有 checks.deform_probe 段：先跑 deliver 再补")
    for k in ("armature", "gate_mm", "height_m", "poses_run"):
        if dp.get(k) is not None and probe.get(k) is not None and dp[k] != probe[k]:
            _die(f"--probe 与 asset.json 的 {k} 不一致（{probe[k]} vs {dp[k]}）——拒绝补写")
    rows = probe.get("all_poses") or []
    if not rows:
        _die("--probe 的 all_poses 为空：没有全量姿态，补不出判词")
    _k = worst_fingerprint
    if dp.get("worst") and _k(dp["worst"]) != _k(probe.get("worst") or []):
        _die(f"--probe {os.path.basename(args.probe)} 的 worst[:3] 与 asset.json 不一致"
             f"——不同探针轮次，拒绝混写")
    g = float(dp.get("gate_mm") or probe.get("gate_mm") or 0)
    if g <= 0:
        _die("gate_mm 缺失/非正，无法按新口径重判")
    fp99 = sum(1 for r in rows if (r.get("p99_mm") or 0) > g)
    fsp = sum(1 for r in rows if (r.get("max_mm") or 0) > 2 * g)
    fver = sum(1 for r in rows
               if (r.get("p99_mm") or 0) > g or (r.get("max_mm") or 0) > 2 * g)

    def _fill(d):
        p = d["checks"]["deform_probe"]
        p["verdict_failed_poses"] = fver
        p["verdict_caliber"] = "p99>gate 或 max>2×gate"
        p["failed_poses_p99"] = fp99
        p["failed_poses_spike"] = fsp
        p["verdict_src_probe"] = os.path.basename(args.probe)   # 出处自证
        p["verdict_src_generated"] = probe.get("generated")
        if probe.get("tool_rev"):           # 不写 null：老报告没版本号，别把空键塞进账
            p["tool_rev"] = probe["tool_rev"]

    _rewrite_preserving(args.out, _fill)
    new = load(args.out)["checks"]["deform_probe"]
    print(f"BACKFILL_VERDICT {args.out}：旧口径 {new.get('failed_poses')}/{new.get('poses_run')}"
          f" → 新口径 {fver}/{new.get('poses_run')}（尾线 {fp99} + 尖峰 {fsp}）"
          f"｜源 {new.get('verdict_src_probe')}")
    raise SystemExit(0)


def _mode_stamp_sha(args):
    """"--stamp-sha：给现有 asset.json 补交付件指纹（存量件当年没记）。"

诚实标注基线建于此刻：`sha_src="stamped"` + 时刻，status_scan 据此把新鲜度判据标成
「自补写起」而不是「自冻结起」。有 --outfit 时只戳那套服装的子块。
    """
    if not os.path.exists(args.out):
        _die(f"--stamp-sha 找不到 asset.json：{args.out}")
    outfit = (args.outfit or "").strip()

    if outfit:
        def _stamp_outfit(d):
            fl = d.get("files") or {}
            outfits = fl.get("outfits")
            if not isinstance(outfits, dict) or not isinstance(outfits.get(outfit), dict):
                _die(f"--stamp-sha --outfit {outfit}："
                                 f"asset.json 没有 files.outfits.{outfit}")
            block = outfits[outfit]
            block = {**{k: v for k, v in block.items() if not k.endswith("_sha")},
                     **files_sha(from_files=block), "sha_src": "stamped",
                     "sha_stamped": datetime.now().astimezone().isoformat(timespec="seconds")}
            d["files"] = {**fl, "outfits": {**outfits, outfit: block}}

        _rewrite_preserving(args.out, _stamp_outfit)
        block = ((load(args.out).get("files") or {}).get("outfits") or {}).get(outfit) or {}
        got = [k for k in ("blend_sha", "glb_sha") if block.get(k)]
        print(f"STAMP_SHA {args.out} [files.outfits.{outfit}]："
              f"{' '.join(got) or '两件都读不到，未写指纹'}"
              f"（基线自 {block.get('sha_stamped')} 起，冻结之前的漂移查不出来）")
        raise SystemExit(0)

    def _stamp(d):
        fl = d.get("files") or {}
        merged = {**{k: v for k, v in fl.items() if not k.endswith("_sha")},
                  **files_sha(from_files=fl), "sha_src": "stamped",
                  "sha_stamped": datetime.now().astimezone().isoformat(timespec="seconds")}
        # vrm_mb 同指纹一起刷：手抄过 10⁶ 口径（7.05MB 写成 7.1，实为 6.7），机器重算纠偏
        vp = _resolve_out_ptr(fl.get("vrm"))
        if vp and os.path.exists(vp):
            merged["vrm_mb"] = round(os.path.getsize(vp) / 1048576, 1)
        d["files"] = merged

    doc = _rewrite_preserving(args.out, _stamp)
    fl = doc.get("files") or {}
    got = [k for k in ("blend_sha", "glb_sha", "vrm_sha") if fl.get(k)]
    print(f"STAMP_SHA {args.out}：{' '.join(got) or '交付件都读不到，未写指纹'}"
          f"（基线自 {fl.get('sha_stamped')} 起，冻结之前的漂移查不出来）")
    raise SystemExit(0)

# --primary-outfit：只声明「顶层 files 属于哪套服装」，不重跑交付链。
# 存量多服饰资产（顶层 files 是私服、refs.character_art 是校服）用它把口径写清楚，
# overlay 默认基准按它取图，避免拿校服立绘量私服模型。


def _mode_stage(args):
    """"--stage：metadata-only 单键写，把阶段号落到 files.stage（或服装子块的 .stage）。"

与整份重建互斥：只动这一格，其余原样。
    """
    raw_stage = args.stage.strip()
    m = re.fullmatch(r"[Ss]?(\d+(?:\.\d+)?)", raw_stage)
    if not m:
        _die(f"--stage 形如 S4 / S3.5，收到 {raw_stage!r}")
    stage_norm = "S" + m.group(1)
    if not os.path.exists(args.out):
        _die(f"--stage 找不到 asset.json：{args.out}")
    if any((args.blend, args.glb, args.gate, args.probe, args.anim, args.gen,
            args.gen_variant, args.note, args.reset_limits, args.stamp_sha,
            args.backfill_over, args.backfill_verdict, args.ref_view, args.ref_art,
            args.primary_outfit)):
        _die("--stage 只改阶段键，不与其他写参数同用"
                         "（整份重建请随后单独跑一次 --stage）")
    outfit = (args.outfit or "").strip()

    def _set_stage(d):
        fl = d.get("files")
        if not isinstance(fl, dict):
            _die("asset.json 没有 files 段，--stage 不知道该写哪")
        if outfit:
            outs = fl.get("outfits")
            if not isinstance(outs, dict) or not isinstance(outs.get(outfit), dict):
                _die(f"--stage --outfit {outfit}：asset.json 没有 "
                                 f"files.outfits.{outfit}（先 `deliver --outfit {outfit}` 建块）")
            fl = {**fl, "outfits": {**outs, outfit: {**outs[outfit], "stage": stage_norm}}}
        else:
            fl = {**fl, "stage": stage_norm}
        d["files"] = fl

    _rewrite_preserving(args.out, _set_stage)
    where = f"files.outfits.{outfit}.stage" if outfit else "files.stage"
    print(f"STAGE {args.out}：{where} = {stage_norm}")
    raise SystemExit(0)


def _mode_stage_gen(args):
    """"--stage-gen（ADR-007）：生成侧 G-阶段进台账，与 --stage 同款单键写。"
    """
    raw = args.stage_gen.strip()
    m = re.fullmatch(r"[Gg]([0-4])", raw)
    if not m:
        _die(f"--stage-gen 形如 G0–G4，收到 {raw!r}")
    gen_norm = "G" + m.group(1)
    if not os.path.exists(args.out):
        _die(f"--stage-gen 找不到 asset.json：{args.out}")
    if any((args.blend, args.glb, args.gate, args.probe, args.anim, args.gen,
            args.gen_variant, args.note, args.reset_limits, args.stamp_sha,
            args.backfill_over, args.backfill_verdict, args.ref_view, args.ref_art,
            args.primary_outfit, args.stage)):
        _die("--stage-gen 只改阶段键，不与其他写参数同用"
                         "（整份重建请随后单独跑一次）")

    def _set_stage_gen(d):
        fl = d.get("files")
        if not isinstance(fl, dict):
            _die("asset.json 没有 files 段，--stage-gen 不知道该写哪")
        d["files"] = {**fl, "stage_gen": gen_norm}

    _rewrite_preserving(args.out, _set_stage_gen)
    print(f"STAGE {args.out}：files.stage_gen = {gen_norm}")
    raise SystemExit(0)


def _mode_use_tier(args):
    """--use-tier（2026-12-17）：asset.json 的用途档位 → files.use_tier，单键写。

    档位是拆件闸的判定输入（split_gate USE_TIERS）：只认 full_swap / fixed_outfit，
    其他值 _die（rc 2）——不许写成自由文本，否则 gate 侧只能静默退回默认档。
    """
    tier = args.use_tier.strip()
    if tier not in _SPLIT_USE_TIERS:
        _die(f"--use-tier 只认 {_SPLIT_USE_TIERS}，收到 {tier!r}")
    if not os.path.exists(args.out):
        _die(f"--use-tier 找不到 asset.json：{args.out}")
    if any((args.blend, args.glb, args.gate, args.probe, args.anim, args.gen,
            args.gen_variant, args.note, args.reset_limits, args.stamp_sha,
            args.backfill_over, args.backfill_verdict, args.ref_view, args.ref_art,
            args.primary_outfit, args.stage, args.stage_gen)):
        _die("--use-tier 只改档位键，不与其他写参数同用"
             "（整份重建请随后单独跑一次 --use-tier）")

    def _set_tier(d):
        fl = d.get("files")
        if not isinstance(fl, dict):
            _die("asset.json 没有 files 段，--use-tier 不知道该写哪")
        d["files"] = {**fl, "use_tier": tier}

    _rewrite_preserving(args.out, _set_tier)
    print(f"USE_TIER {args.out}：files.use_tier = {tier}")
    raise SystemExit(0)


def _mode_outfit(args, target_outfit, old_doc, old_files, old_outfits, primary_decl, limits, status, reasons_new, checks_new, geom_new, rig_new, probe, anim, gate):
    """非主服装交付：写 `files.outfits.<服装>` 子块，顶层交付事实一字不动。

    为什么独立成模式：服装子块是「整套账的迷你版」，但它与顶层**不对称**——顶层是
    覆盖式重建，子块是合并式重写（只补读数时旧指针/旧判词/旧限制都要保住）。
    历史上这两个分支各修过一次却漏了对面（R41 审计 C：子块出现「gate PASS + GLB
    结构性错误」自相矛盾的判词，就是顶层修了、这里没同步）。放在一起写，才看得见谁缺了谁。
    """
    sc_rep = load(args.selfcheck)     # 服装子块自己的自洽报告；没给就是 not_run/沿用旧块
    # ── 多服饰：非主服装交付写 files.outfits.<服装>，顶层交付事实一字不动 ──
    if target_outfit:
        if not os.path.exists(args.out):
            _die(f"--outfit {target_outfit} 需要已有 asset.json：{args.out} 不存在")
        old_block = old_outfits.get(target_outfit) or {}
        # 只补读数（--gate/--probe/--anim）时沿用该服装原指针，不能把 blend/glb 写成 null。
        _blend_src = args.blend or _resolve_out_ptr(old_block.get("blend"))
        _glb_src = args.glb or _resolve_out_ptr(old_block.get("glb"))
        block = {
            **_file_block(_blend_src, _glb_src, old_block),
            "bind": args.bind if args.bind != "-" or not old_block.get("bind") else old_block["bind"],
            # 只补文件不重跑读数时，旧探针/限制/状态不能被空值洗掉——与顶层 `_kept_checks`
            # 同一保全策略（docs/181：重跑 deliver 洗掉 known_limits 的教训扩到服装子块）。
            "status": status if (gate is not None or probe is not None or anim is not None)
                      else (old_block.get("status") or status),
            "generated": datetime.now().astimezone().isoformat(timespec="seconds"),
            "checks": {**(old_block.get("checks") or {}), **checks_new},
            "known_limits": limits,
        }
        if sc_rep:
            block["selfcheck"] = selfcheck_block(sc_rep, prev=old_block.get("selfcheck"))
            block["selfcheck_history"] = _sc_history(old_block.get("selfcheck_history"),
                                                    block["selfcheck"])
        elif old_block.get("selfcheck"):
            block["selfcheck"] = old_block["selfcheck"]   # 不合并：子块各自为政，顶层一字不动
        if geom_new:
            block["geometry"] = geom_new
        elif old_block.get("geometry"):
            block["geometry"] = old_block["geometry"]
        if rig_new:
            block["rig"] = rig_new
        elif old_block.get("rig"):
            block["rig"] = old_block["rig"]
        # reasons 与顶层同一套合并（R41 审计 C）：只补读数时保留未重跑维度的判词，
        # 但 gate 本次重跑过，已不成立的「GLB 结构性错误」必须剔掉——不然服装块
        # 会出现「gate PASS + GLB 结构性错误」自相矛盾的判词。顶层分支曾修过，
        # 这里原先漏同步，属不对称回归。
        _kept_block_reasons = []
        if probe is None and anim is None:
            _kept_block_reasons = [r for r in (old_block.get("reasons") or [])
                                   if "GLB 结构性错误" not in r]
        _reasons_block = _kept_block_reasons + [
            r for r in reasons_new if r not in _kept_block_reasons]
        if _reasons_block:
            block["reasons"] = _reasons_block
        files_new = dict(old_files)
        outfits_new = dict(old_outfits)
        outfits_new[target_outfit] = block
        files_new["outfits"] = outfits_new
        if not files_new.get("primary_outfit") and primary_decl:
            files_new["primary_outfit"] = primary_decl
        other_statuses = [b.get("status") for n, b in outfits_new.items()
                          if n != target_outfit and isinstance(b, dict)]
        overall = _worst_status(old_doc.get("status"), status, *other_statuses)

        def _mut_outfit(d):
            d["files"] = files_new
            d["status"] = overall

        _rewrite_preserving(args.out, _mut_outfit)
        print(f"{overall:<18} {args.asset} [files.outfits.{target_outfit}] → {args.out}")
        raise SystemExit(0)


def main():
    ap = _arg_parser()
    args = ap.parse_args()
    if args.check:
        doc = load(args.check)
        if doc is None:
            _die(f"--check 读不到 {args.check}")
        errs, warns = validate_ledger(doc, args.check)
        for w in warns:
            print("· " + w)
        for e in errs:
            print("× " + e)
        if any("checks." in e and "期望 dict" in e for e in errs):
            print("提示：checks.*_note 为 str 时可用 --repair-notes 修复（只动这一形状）。")
        print(f"账本契约：{len(errs)} 错 / {len(warns)} 条提醒（{args.check}）")
        raise SystemExit(2 if errs else 0)
    if not args.asset or not args.out:
        ap.error("--asset 与 --out 必填（除非用 --check 只读审计）")
    if args.repair_notes:
        _rp_conf = [flag for flag, val in (
            ("--blend", args.blend), ("--glb", args.glb), ("--gate", args.gate),
            ("--probe", args.probe), ("--anim", args.anim), ("--split", args.split),
            ("--selfcheck", args.selfcheck), ("--g1gate", args.g1gate), ("--shots", args.shots),
            ("--note", args.note), ("--reset-limits", args.reset_limits),
            ("--backfill-verdict", args.backfill_verdict), ("--backfill-over", args.backfill_over),
            ("--stamp-sha", args.stamp_sha), ("--gen", args.gen),
            ("--gen-variant", args.gen_variant), ("--outfit", args.outfit),
            ("--primary-outfit", args.primary_outfit), ("--stage", args.stage),
            ("--stage-gen", args.stage_gen), ("--ref-art", args.ref_art),
            ("--ref-view", args.ref_view),
        ) if val]
        if args.bind != "-":
            _rp_conf.append("--bind")
        if _rp_conf:
            _die("--repair-notes 只修 checks.*_note，不能和重建/ref 参数同用："
                 + "、".join(_rp_conf))
        if not os.path.exists(args.out):
            _die(f"--repair-notes 需要已有 asset.json：{args.out} 不存在")
        _fixed = []

        def _wrap_notes(doc):
            checks = doc.get("checks")
            if not isinstance(checks, dict):
                _die("asset.json 的 checks 不是 dict，--repair-notes 拒绝处理")
            for k in [k for k, v in checks.items() if isinstance(v, str) and k.endswith("_note")]:
                checks[k] = {"note": checks[k]}
                _fixed.append(k)

        _rewrite_preserving(args.out, _wrap_notes)
        print(f"REPAIR_NOTES {args.out}：包装 {len(_fixed)} 个 checks.*_note"
              + (f"（{', '.join(_fixed)}）" if _fixed else "（无需修复，仅过契约校验）"))
        raise SystemExit(0)
    if (args.outfit or "").strip() and (args.primary_outfit or "").strip():
        _die("--outfit 与 --primary-outfit 不要同用：前者写服装子块，后者改顶层归属")
    if args.primary_outfit:
        _primary_extra = [
            flag for flag, val in (
                ("--blend", args.blend), ("--glb", args.glb), ("--gate", args.gate),
                ("--probe", args.probe), ("--anim", args.anim), ("--g1gate", args.g1gate),
                ("--note", args.note),
                ("--reset-limits", args.reset_limits), ("--gen", args.gen),
                ("--gen-variant", args.gen_variant), ("--backfill-over", args.backfill_over),
                ("--backfill-verdict", args.backfill_verdict),
                ("--stamp-sha", args.stamp_sha), ("--source", args.source),
            ) if val
        ]
        if args.bind != "-":
            _primary_extra.append("--bind")
        if _primary_extra:
            _die("--primary-outfit 只声明顶层 files 归属，不能和重建参数同用："
                             + "、".join(_primary_extra))

    gate = load(args.gate)
    probe = load(args.probe)
    anim = load(args.anim)
    s3g = load(args.g1gate)
    sgd = load(args.split)
    sc_rep = load(args.selfcheck)

    # probe/anim 报告的必需字段护栏（R15-F9 收尾）：探针顶层字段全走 .get() 容错，
    # 探针改字段名 → 这里读出 None/0 → asset.json 静默缺块（gate 段早有 raise 护栏，这两段没有）。
    # frames 条目字段是直接下标（KeyError 会炸），顶层才是静默面——这里只挡顶层必需键。
    _REQUIRED = {
        # R17-F1：poses_blocked/blocked_bones/named_poses 是 run.py「.blend 空跑→GLB 补跑」
        # 的触发源（run.py:458-459 .get(...,0) 静默归零会让空跑伪装成通过），必须进护栏。
        "--probe": ("--probe", probe, ("armature", "gate_mm", "height_m", "poses_run", "failed_poses",
                                       "poses_blocked", "blocked_bones", "named_poses")),
        "--anim": ("--anim", anim, ("armature", "gate_mm", "frames")),
        # R41-F2：g1gate 的判定/读数口径变了而这里照抄 None = 冻结一份查不出的假证据。
        "--g1gate": ("--g1gate", s3g, ("file", "src_sha", "g1gate_rev", "verdict", "rc", "checks")),
        # split_gate 的 verdict/stats 是 checks.split 的全部信息，缺了就冻结一份查不出的证据
        "--split": ("--split", sgd, ("verdict", "stats")),
    }
    _REQ_PATHS = {"--probe": args.probe, "--anim": args.anim, "--g1gate": args.g1gate,
                  "--split": args.split}
    for flag, doc_json, required in _REQUIRED.values():
        if doc_json is None:
            continue
        missing = [k for k in required if k not in doc_json]
        if missing:
            _die(
                f"{flag} {_REQ_PATHS[flag]} 缺必需字段：{missing}\n"
                f"探针报告 schema 变了？manifest 消费端按字段名取值，缺了会静默写 None/0。"
                f"重跑对应探针，或修 manifest 的消费字段。")

    # --g1gate 单传 = 外科式补固化（与 --backfill-over 同规矩）。不能走整份重建：
    # 没有 --blend/--glb 时 files 指针会被写成 null（交付台账当场丢指针）。
    # 带重建参数时走正常 checks_new 路径（deliver 透传即此形）。
    if s3g and not any((args.blend, args.glb, args.gate, args.probe, args.anim,
                        args.gen, args.gen_variant, args.note, args.reset_limits)) \
            and args.bind == "-" and not (args.ref_view or args.ref_art):
        if not os.path.exists(args.out):
            _die(f"--g1gate 单传需要已有 asset.json：{args.out} 不存在。"
                 "先跑 deliver/manifest 生成完整文件")
        _outfit = (args.outfit or "").strip()

        def _mut_s3(d):
            if _outfit:
                blk = (d.setdefault("files", {}).setdefault("outfits", {})
                       .setdefault(_outfit, {}))
                blk.setdefault("checks", {})["g1gate"] = s3_block(s3g)
            else:
                d.setdefault("checks", {})["g1gate"] = s3_block(s3g)

        _rewrite_preserving(args.out, _mut_s3)
        print(f"G1GATE_ONLY {args.out}：只更新 checks.g1gate"
              + (f"（服装 {_outfit}）" if _outfit else "")
              + "；files/bind/known_limits 未动")
        raise SystemExit(0)

    # 180：存量件补 over_total 只能外科式写。实测拿盘上旧报告重跑整份 manifest：
    # ① 缺 --gate → geometry/rig 整段消失（asset.json 看着生成了其实缺块）；
    # ② 补上 --anim 后 rig.animations 被换成 R21-F2 之前 blend 侧报告的幻影名
    #    （独角兽实测 5 个真动作只剩 2 个，reasons 也跟着指错动作）。
    # 所以这里只动一个键，并保持原缩进与行尾，diff 才看得清是补数还是改版。
    if args.backfill_over:
        _mode_backfill_over(args, probe)

    if args.backfill_verdict:
        _mode_backfill_verdict(args, probe)

    # --stamp-sha：只给现有 asset.json 补交付件指纹（存量 8 件当年没记，判据只能靠会被
    # doctor 重算的 backup_manifest）。诚实标注基线建于此刻：sha_src="stamped" + 时刻，
    # status_scan 据此把新鲜度判据标成「自补写起」而不是「自冻结起」。
    if args.stamp_sha:
        _mode_stamp_sha(args)

    if args.primary_outfit and not any((
            args.blend, args.glb, args.gate, args.probe, args.anim, args.gen,
            args.gen_variant, args.note, args.reset_limits, args.stamp_sha,
            args.backfill_over, args.ref_view, args.ref_art, args.stage)) and args.bind == "-":
        if not os.path.exists(args.out):
            _die(f"--primary-outfit 找不到 asset.json：{args.out}")
        if (args.outfit or "").strip():
            _die("--outfit 与 --primary-outfit 不要同用：前者写服装子块，后者改顶层归属")

        def _set_primary(d):
            fl = d.get("files")
            if not isinstance(fl, dict):
                _die("asset.json 没有 files 段，--primary-outfit 不知道该声明哪套")
            fl["primary_outfit"] = args.primary_outfit
            d["files"] = fl

        _rewrite_preserving(args.out, _set_primary)
        print(f"PRIMARY_OUTFIT {args.out}：files.primary_outfit={args.primary_outfit}")
        raise SystemExit(0)

    # --stage：把「现在处于 S 几」从 说明.md 的手写段升成台账事实（按服装层）。
    # 起因（docs/1005 §七之二）：莲 说明.md 顶部写「S4 完 / 下一步 S5」，12-02 新段写
    # 「S3.5 完（水手服权威源入库），未开绑」——同一文件两个阶段真源，`_parse_pointer` 只能取一个，
    # 于是 brief/status/table 看到的阶段与真实进度分叉。阶段落在
    # `files.stage`（主服装）与 `files.outfits.<服装>.stage`，`status_scan` 据此派生、
    # 与 说明.md 手写指针不符时报 `STAGE_LEDGER_CONFLICT`。
    if args.stage:
        _mode_stage(args)

    # --stage-gen（ADR-007）：生成侧 G-阶段进台账。与 --stage 同款 metadata-only 单键写。
    if args.stage_gen:
        _mode_stage_gen(args)

    # --use-tier：档位进台账（files.use_tier）。跟重建参数同用时走下方整份重建路径写进 files；
    # 单独传 = 只改这一格。
    if args.use_tier:
        if args.use_tier.strip() not in _SPLIT_USE_TIERS:
            _die(f"--use-tier 只认 {_SPLIT_USE_TIERS}，收到 {args.use_tier!r}")
        if (not any((args.blend, args.glb, args.gate, args.probe, args.anim,
                     args.gen, args.gen_variant, args.note, args.reset_limits))
                and args.bind == "-" and not (args.ref_view or args.ref_art)
                and not args.split and not getattr(args, "g1gate", "")
                and not args.stage and not args.stage_gen and not args.primary_outfit
                and not args.stamp_sha and not args.backfill_over
                and not args.backfill_verdict):
            _mode_use_tier(args)

    # 防呆（2026-12-01）：没有任何交付/探针输入就重建 = 把已有 asset.json 洗成空壳。
    # refs 登记走上面的 metadata-only 分支；补读数走 --backfill-over / --stamp-sha；
    # 整份重建必须至少带 --blend/--glb/--gate/--probe/--anim 之一（deliver 链天然满足）。
    if (not any((args.blend, args.glb, args.gate, args.probe, args.anim,
                 args.gen, args.gen_variant, args.note, args.reset_limits))
            and args.bind == "-" and not (args.ref_view or args.ref_art)):
        _die(
            "拒绝重建：没有任何 --blend/--glb/--gate/--probe/--anim/--gen/--note 输入。\n"
            "只登记 refs 请用 --ref-view/--ref-art；补读数用 --backfill-over/--stamp-sha；"
            "整份重建请按 deliver 链传参。")

    # gate 报告必须对得上当前 --glb：manifest 按文件路径匹配读数。
    # 旧版匹配不到就静默丢掉 geometry/rig/glb_gate 整段，asset.json 看着生成了其实缺块。
    if args.gate and gate is None:
        _die(f"--gate 文件不存在或读不了：{args.gate}")
    rec = None
    if gate is not None and args.glb:
        target = os.path.normcase(os.path.abspath(args.glb))
        for r in gate.get("records", []):
            if os.path.normcase(str(resolve(r["file"]))) == target:
                rec = r
                break
        if rec is None:
            _die(
                f"--gate {args.gate} 里没有 {args.glb} 的记录。\n"
                "manifest 按文件路径匹配 gate 读数：换过交付文件（重导出/加贴图）后，"
                "必须对新文件重跑 python _rigcheck\\glb_gate.py，"
                "否则 geometry/rig/glb_gate 会整段缺失。")

    # refs / known_limits 都是**手工维护**的元数据：重跑 manifest 不该把它们洗掉。
    # 两者用同一套保全策略（merge_limits），别再一个保留一个覆盖（2026-11-29 的教训）。
    old_doc = {}
    old_exists = os.path.exists(args.out)
    if old_exists:
        try:
            with open(args.out, encoding="utf-8") as f:
                old_doc = json.load(f)
        except (OSError, ValueError):
            old_doc = {}
    # --ref-view / --ref-art 是**手工元数据登记**，不是整份重建。2026-12-01 实测：
    # 单跑 `--ref-view` 原先会继续走下面的整份 doc 组装（files/bind 取默认空值），
    # 结果 bind: ok→-、blend/glb 指针 null、geometry/rig/checks 整段消失。
    # 这里改成 metadata-only 分支：只允许改 refs，且必须是已有 asset.json；
    # 与重建参数同用直接拒绝，避免“看似只登记”的入口再洗交付件。
    _rebuild_conflicts = [
        (flag, bool(val)) for flag, val in (
            ("--blend", args.blend), ("--glb", args.glb), ("--gate", args.gate),
            ("--probe", args.probe), ("--anim", args.anim), ("--note", args.note),
            ("--reset-limits", args.reset_limits), ("--gen", args.gen),
            ("--gen-variant", args.gen_variant), ("--backfill-over", args.backfill_over),
                ("--backfill-verdict", args.backfill_verdict),
            ("--stamp-sha", args.stamp_sha), ("--source", args.source),
            ("--outfit", args.outfit), ("--primary-outfit", args.primary_outfit),
        ) if val
    ]
    if args.bind != "-":
        _rebuild_conflicts.append(("--bind", True))
    if args.ref_view or args.ref_art:
        if _rebuild_conflicts:
            _die(
                "--ref-view/--ref-art 只登记 refs，不能和重建参数同用："
                + "、".join(flag for flag, _ in _rebuild_conflicts)
                + "\n先只改 refs，再单独跑 manifest 重建；否则会混写交付事实。")
        if not os.path.exists(args.out):
            _die(
                f"--ref-view/--ref-art 需要已有 asset.json：{args.out} 不存在。"
                "先跑 deliver/manifest 生成完整文件，再登记 refs。")

        def _mut_refs(d):
            refs = d.get("refs")
            if not isinstance(refs, dict):
                refs = {}
                d["refs"] = refs
            _apply_ref_edits(refs, args.ref_art, args.ref_view)

        _rewrite_preserving(args.out, _mut_refs)
        n_view = len(args.ref_view)
        print(f"REF_ONLY {args.out}：只更新 refs（ref-art={'是' if args.ref_art else '否'}，"
              f"ref-view={n_view} 条）；files/bind/geometry/rig/checks 未动")
        raise SystemExit(0)

    refs = old_doc.get("refs") or {}
    # 147 A4：checks 与 refs/known_limits 同等级保全（AGENTS「重跑 deliver 洗掉 known_limits」
    # 教训只修了手工元数据；机器段同样会洗——事后单独固化只传 --gate 时，旧 probe/anim
    # 段静默消失且无必需字段护栏、status_scan 不红）。保全策略：旧 checks 打底，本次
    # 传入的 flag 在其上覆盖（--gate 单传 → 保留旧 deform_probe/anim_probe 段，glb_gate 段刷新）。
    _kept_checks = dict(old_doc.get("checks") or {})
    _old_files = old_doc.get("files") or {}
    _old_outfits = _old_files.get("outfits") if isinstance(_old_files.get("outfits"), dict) else {}
    target_outfit = (args.outfit or "").strip()
    if target_outfit:
        # 非主服装：known_limits 读该服装子块，顶层主服装的条目一字不动
        limits = merge_limits((_old_outfits.get(target_outfit) or {}).get("known_limits"),
                              args.note, args.reset_limits)
    else:
        limits = merge_limits(old_doc.get("known_limits"), args.note, args.reset_limits)

    _primary_decl = (args.primary_outfit or _old_files.get("primary_outfit")
                     or _old_files.get("gen_outfit")
                     or _infer_primary_outfit(refs, args.out))
    # R38-F9：顶层 files 里除「本次会刷新的指针/指纹」之外的键一律兜底保留。
    # 原先只保住 gen_* / primary_outfit / outfits —— deliver 全量重建会静默洗掉
    # stage（阶段指针机读真源！）/ archived / vrm + vrm_mb/vrm_sha / sha_stamped，
    # 跑完 status 随即报 STAGE_LEDGER_MISSING 或指针丢失，而 manifest 返回 0。
    # vrm 指纹顺手按保留的指针重算（文件在盘上时 = 本刻冻结值），否则保留旧值。
    _kept_files = {k: v for k, v in _old_files.items()
                   if k in ("stage", "archived", "vrm", "vrm_mb", "vrm_sha", "sha_stamped", "use_tier",
                            "part_map")}
    _old_schema = int((old_doc or {}).get("schema") or 0)
    # 新建（out 不存在）不是「迁移」：没有旧结构可迁，tag 必须是 native_not_run。
    _sc_tag = None if sc_rep else (
        "migrated_not_run" if (old_exists and _old_schema < 2) else "native_not_run")
    doc = {
        "schema": ASSET_SCHEMA,   # R43-F3：形态版本，老件缺此键视为 0
        "asset": args.asset,
        "kind": args.kind,
        # source 是手工登记事实：deliver 不传 --source 时沿用旧值，别洗成 ""（12-17 实测）
        "source": args.source or old_doc.get("source") or "",
        "generated": datetime.now().astimezone().isoformat(timespec="seconds"),
        "files": {
            "blend": _norm(args.blend),
            "glb": _norm(args.glb),
            "blend_mb": round(os.path.getsize(args.blend) / 1048576, 1) if args.blend and os.path.exists(args.blend) else None,
            "glb_mb": round(os.path.getsize(args.glb) / 1048576, 1) if args.glb and os.path.exists(args.glb) else None,
            # 保全键放在 files_sha 之前：本次重算的 vrm_sha 必须赢过保留值（顺序即优先级）
            **_kept_files,
            # 档位：本次显式传了就以本次为准（覆盖 _kept_files 里保留的旧值）
            **({"use_tier": args.use_tier.strip()} if getattr(args, "use_tier", "") else {}),
            # 冻结指纹：status_scan 的新鲜度判据优先比这个，而不是会被 doctor 重算覆盖的
            # backup_manifest.sha256（后者只能证明「距上次重算以来没变」）
            # 注意：这里**不重算** vrm_sha——保留旧值才能让「vrm 在 stamp 后被换过」
            # 继续被 status 抓到；重算会把漂移洗成新基线（R38-F9 只做保全）。
            **files_sha(blend=args.blend, glb=args.glb),
            # docs/714 §五：选版生成源指针（FBX 权威 / OBJ 派生）与 refs 同级，
            # 是手工登记的事实——重跑 deliver 不能像 docs/181 那样把它们洗掉。
            **{k: v for k, v in _old_files.items() if k.startswith("gen_")},
            # 多服饰（docs/715 §四①）：顶层 files 是**主服装**的兼容主指针；
            # 其余服装交付在 files.outfits.<服装>，重跑主服装 deliver 不得洗掉子块。
            **({"primary_outfit": _primary_decl} if _primary_decl else {}),
            **({"outfits": _old_files["outfits"]} if _old_files.get("outfits") else {}),
        },
        # 只补一格读数（如 --gate-only 重冻结）时 bind 没有重跑：沿用旧值，
        # 不能洗成 "-"。deliver 链显式传 --bind（run.py），不受影响。
        "bind": (args.bind if args.bind != "-" or not old_doc.get("bind")
                 else old_doc.get("bind")),
        "known_limits": limits,
        # refs 是 _REQUIRED_TOP 之一：空也要写 {}。12-05 实测：门新件首写（没有旧账可继承）
        # 时这里把键省了，_enforce_contract 判「缺必需键 refs」→ 首写路径被自家契约锁死。
        # 空对象是「还没有参考图」这个事实，缺键是「半份账」，两者不能混。
        "refs": refs,
        # superseded：被取代/已删版本的留档读数（手工块，不允许被重建洗掉）
        **({"superseded": old_doc["superseded"]} if old_doc.get("superseded") else {}),
        # 输入侧：件从哪来（多件并存时列在 variants）。没传 --gen 就不写这个键，
        # 旧台账不受影响——存量资产不追认（docs/124 §五）。
        **({"generation": _parse_gen(args.gen, args.gen_variant)}
           if (args.gen or args.gen_variant) else {}),
        # 闸门报告（docs/1126）：缺报告 = native_not_run，不伪造 pass；历史留最近 10 次
        "selfcheck": _sc_block_for(sc_rep, old_doc.get("selfcheck"), _sc_tag, _old_schema),
        **({"selfcheck_history": _sc_history(old_doc.get("selfcheck_history"),
                                            _sc_block_for(sc_rep, old_doc.get("selfcheck"),
                                                          _sc_tag, _old_schema))}
           if sc_rep else {}),
    }
    checks_new = {}

    geom_new = rig_new = None
    if rec:
        geom_new = {
            "vertices": rec.get("vertices"),
            "triangles": rec.get("triangles"),
            "materials": rec.get("materials"),
            "images": rec.get("images"),
            "height_m": rec.get("height"),
            "up_extent": rec.get("up_extent"),
        }
        rig_new = {
            "skins": rec.get("skins"),
            "joints": rec.get("joints"),
            "max_influences": rec.get("max_influences"),
            "weight_sum_range": rec.get("weight_sum_range"),
            "unweighted_vertices": rec.get("unweighted_vertices", 0),
            "animations": rec.get("animations"),
            "morph_targets": rec.get("morph_targets"),
        }
        if not target_outfit:
            doc["geometry"] = geom_new
            # 旧账里非 GLB 能读出的骨系事实（groups / humanoid_vrm / spring）保全：
            # 只认本次 rec 会把 VRM humanoid 21 骨与 spring 37 链 88 节洗没（12-17 实测）
            _old_rig = old_doc.get("rig") if isinstance(old_doc.get("rig"), dict) else {}
            doc["rig"] = {**{k: _old_rig[k] for k in ("groups", "humanoid_vrm", "spring") if k in _old_rig},
                          **rig_new}
        checks_new["glb_gate"] = {
            "verdict": rec.get("verdict"),
            "findings": [f for f in rec.get("findings", []) if f["level"] != "INFO"],
            # 判据版本随读数走（R39-F1 / docs/738 方案 A）：探针**已经产出**了 tool_rev、
            # rule_deps 与 src_sha256，固化时丢掉 = 判据一改旧读数静默作废而 nobody 查得出。
            # glb_gate 把判据版本放在**报告顶层**（一次扫描一份判据版本），记录级
            # 没有这两个键——只认 rec 会恒写 null，重冻结永远清不掉 RULE_REV_UNKNOWN
            # （2026-12-03 实测）。记录级优先（未来按件分版本），顶层兜底。
            "tool_rev": rec.get("tool_rev") or gate.get("tool_rev"),
            "rule_deps": rec.get("rule_deps") or gate.get("rule_deps") or {},
            **({"src_sha256": rec.get("src_sha256")} if rec.get("src_sha256")
               else ({"src_sha256_list": rec.get("src_sha256_list")}
                     if rec.get("src_sha256_list") else {})),
        }

    # G1 白模出口体检总判定（R41-F2）：此前 g1gate 的 verdict 只进 stdout/--json，绑定 U1 开绑入口
    # 没有机器证据「G1 出口体检已过」，全靠人记得先跑。冻结进 checks.g1gate（判据版本随读数走，
    # 与 glb_gate 同款），status 即可比对版本、点名未固化件。
    if s3g:
        checks_new["g1gate"] = s3_block(s3g)
    if sgd:
        checks_new["split"] = split_block(sgd)
    if getattr(args, "shots", ""):
        checks_new["shots"] = shots_block(args.shots)

    checks_new.update(_checks_from_probe(probe, args.probe))
    checks_new.update(_checks_from_anim(anim))

    # 只补一格读数（--gate-only 等）时，其余维度**没有重跑**：判词从保留的旧
    # checks 推导，不能当成「干净」。2026-12-03 实测：单传 --gate 刷新 glb_gate
    # 会把 PASS_WITH_LIMITS 降成 PASS（deform/anim 段还在，status 却只看本次输入），
    # 交付台账当场降级且不报错。多服饰刷新按该服装自己的旧 checks 判。
    _ref_checks = _kept_checks
    _old_bind = old_doc.get("bind")
    if target_outfit:
        _ob = _old_outfits.get(target_outfit) or {}
        _ref_checks = _ob.get("checks") or {}
        _old_bind = _ob.get("bind", _old_bind)
    _kdp = _ref_checks.get("deform_probe") or {}
    _kap = _ref_checks.get("anim_probe") or {}
    _kap_gate = _kap.get("gate_mm")
    if args.bind != "-":
        _bind_val = args.bind
    elif isinstance(_old_bind, dict):
        _bind_val = _old_bind.get("status") or "-"
    elif isinstance(_old_bind, str):
        _bind_val = _old_bind
    else:
        _bind_val = "-"
    status, reasons_new = _verdict(rec, _bind_val, probe, anim, checks_new,
                                   _kdp, _kap, _kap_gate)

    if target_outfit:
        _mode_outfit(args, target_outfit, old_doc, _old_files, _old_outfits,
                     _primary_decl, limits, status, reasons_new, checks_new,
                     geom_new, rig_new, probe, anim, gate)


    if _kept_checks or checks_new:
        doc["checks"] = {**_kept_checks, **checks_new}
    # 映射表硬门禁：声明了 files.part_map 的资产，deliver 固化前必须现验一次
    # （sha 绑定 / ID 集全等 / 角色表合法）；陈旧或损坏直接 rc=2 不落盘。
    if (not target_outfit and doc["files"].get("part_map")
            and args.glb and os.path.exists(args.glb)):
        doc.setdefault("checks", {})["part_map"] = _part_map_check_block(
            args.glb, doc["files"]["part_map"], args.out)
    other_statuses = [b.get("status") for b in _old_outfits.values() if isinstance(b, dict)]
    doc["status"] = _worst_status(status, *other_statuses)
    # 只补一格读数时，旧 reasons 是**没重跑维度**的判词（deform/anim），不能被洗掉；
    # 但 gate 判词本次重跑过，已不成立的「GLB 结构性错误」要剔掉再拼接。
    _kept_reasons = []
    if probe is None and anim is None:
        _kept_reasons = [r for r in (old_doc.get("reasons") or [])
                         if "GLB 结构性错误" not in r]
    _reasons_all = _kept_reasons + [r for r in reasons_new if r not in _kept_reasons]
    if _reasons_all:
        doc["reasons"] = _reasons_all

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    _enforce_contract(doc, args.out)   # 12-05：先把形状关，再落盘
    # R43-F3：原子落盘（原 json.dump 直写非原子，中途崩=半截 asset.json）
    atomic_write_text(args.out, json.dumps(doc, ensure_ascii=False, indent=1))
    print(f"{doc['status']:<18} {args.asset}  → {args.out}")


if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    main()
