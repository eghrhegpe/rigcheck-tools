"""skirt_physics_lock.py — P3 物理参数锁定 schema（只做身份，不做读数）

    python3 skirt/skirt_physics_lock.py --check configs/skirt_physics_lock.json
    python3 skirt/skirt_physics_lock.py --check <doc.json> --json out.json

为什么只做 schema（2026-12-14 裁决）：
    当前 `bone_follow` 是确定性、无惯性、无随机的补偿层。PhysBones / KawaiiPhysics /
    手工 K 的结果带时间步长、预热帧、随机种子、求解器版本，和前者**不是同一统计族**。
    在 engine/version/step/seed/iterations 这些身份没进 `identity()` 之前，
    物理读数不许与当前跟随读数混在一起算分布。

本件因此只回答两个问题：
    ① 一份物理配置声明完整吗（缺项必须显式写 null，不许省略、不许「当默认」）；
    ② 它的指纹是多少（参数一改就换指纹）。
它**不**给任何 mm 阈值，也**不**读 PenGate 配置——出现阈值字段即判非法。

状态语义：
    draft_unlocked  engine/params 里有 null：可以存档，不能当基线
    locked          全部字段非 null 且有 fingerprint：可作为物理工况身份引用
"""
import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402
import argparse
import hashlib
import json
import re
import sys

SCHEMA = "skirt_physics_lock/1"
REQUIRED = {
    "engine": ("engine", "engine_version"),
    "params": ("stiffness", "damping", "mass", "radius", "gravity", "drag"),
    "solver": ("step_s", "substeps", "iterations", "solver_name"),
    "determinism": ("seed", "warmup_frames", "reset_policy", "initial_state"),
    "identity": ("driver_revision", "follow_config_id", "collision_mode"),
    "stability": ("metric", "tolerance", "max_frames"),
}
FORBIDDEN_KEY = re.compile(r"(threshold|_mm$|pen_gate|pen_threshold)", re.I)


def validate(doc):
    """→ (problems, missing_values)。problems 为空才算 schema 合法。"""
    problems, gaps = [], []
    if not isinstance(doc, dict):
        return ["根不是对象"], []
    if doc.get("schema") != SCHEMA:
        problems.append("schema 必须是 %s" % SCHEMA)
    for block, keys in REQUIRED.items():
        b = doc.get(block)
        if not isinstance(b, dict):
            problems.append("缺 block: %s" % block)
            continue
        for k in keys:
            if k not in b:
                problems.append("%s.%s 未声明（缺项要显式写 null，不许省略）" % (block, k))
            elif b[k] is None:
                gaps.append("%s.%s" % (block, k))
    for k in _walk_keys(doc):
        if FORBIDDEN_KEY.search(k):
            problems.append("非法字段 %r：本件不承载阈值/毫米判据" % k)
    if doc.get("status") not in ("draft_unlocked", "locked"):
        problems.append("status 必须是 draft_unlocked / locked")
    if doc.get("status") == "locked" and gaps:
        problems.append("status=locked 但有 %d 个 null 字段" % len(gaps))
    return problems, gaps


def _walk_keys(doc, prefix=""):
    if isinstance(doc, dict):
        for k, v in doc.items():
            yield k
            for kk in _walk_keys(v, k):
                yield kk
    elif isinstance(doc, list):
        for v in doc:
            for kk in _walk_keys(v, prefix):
                yield kk


def fingerprint(doc):
    """参数指纹：只覆盖会影响模拟结果的字段，不含 status/notes。"""
    payload = {b: {k: (doc.get(b) or {}).get(k) for k in keys} for b, keys in REQUIRED.items()}
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check")
    ap.add_argument("--json")
    a = ap.parse_args()
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    if argv and argv != sys.argv[1:]:
        a = ap.parse_args(argv)
    if not a.check:
        print("ERROR 需要 --check <doc.json>")
        return 2
    doc = read_json(a.check)
    problems, gaps = validate(doc)
    res = {"schema": SCHEMA, "ok": not problems, "problems": problems,
           "null_fields": gaps, "fingerprint": fingerprint(doc),
           "status": doc.get("status"),
           "can_be_baseline": (not problems) and not gaps}
    if a.json:
        open(a.json, "w", encoding="utf-8").write(json.dumps(res, ensure_ascii=False, indent=1))
    print("PHYSLOCK %s" % json.dumps(res, ensure_ascii=False))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())