# -*- coding: utf-8 -*-
"""test_status_split.py — 拆件闸门接入首屏判定（docs/790）"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import status_scan as ss  # noqa: E402

FAIL = []


def eq(name, a, b):
    if a != b:
        FAIL.append(f"{name}: {a!r} != {b!r}")


def data(poses=100, failed=0):
    return {"checks": {"deform_probe": {"poses_run": poses, "failed_poses": failed, "gate_mm": 9.0}}}


def rec(split, ptr=5):
    return {"status": "PASS_WITH_LIMITS", "pointer": ptr, "split": split}


# ── 1. 拆件是上游结构闸：MONOLITH 一律先报
eq("SPLIT_FAIL → SPLIT_BLOCKED", ss._verdict(rec({"verdict": "SPLIT_FAIL"}), data()), "SPLIT_BLOCKED")
eq("旧档 MONOLITH 仍拦", ss._verdict(rec({"verdict": "MONOLITH"}), data()), "SPLIT_BLOCKED")
eq("MONOLITH 压过形变失败", ss._verdict(rec({"verdict": "MONOLITH"}), data(failed=61)), "SPLIT_BLOCKED")

# ── 2. PARTIAL：形变绿时单列，形变失败时形变更严重
eq("PARTIAL + 形变绿 → SPLIT_PARTIAL", ss._verdict(rec({"verdict": "PARTIAL"}), data()), "SPLIT_PARTIAL")
eq("PARTIAL + 形变失败 → 形变优先", ss._verdict(rec({"verdict": "PARTIAL"}), data(failed=61)), "DEFORM_FAIL_KNOWN")

# ── 3. 没测不许当全绿
eq("无 split 读数 + 形变绿 → SPLIT_UNKNOWN", ss._verdict(rec(None), data()), "SPLIT_UNKNOWN")
eq("无 split 读数 + 形变失败 → 形变优先", ss._verdict(rec(None), data(failed=61)), "DEFORM_FAIL_KNOWN")

# ── 4. 合格拆件 + 形变绿才是 PASS
eq("SPLIT_PASS + 形变绿 → PASS", ss._verdict(rec({"verdict": "SPLIT_PASS"}), data()), "PASS")
eq("旧档 SPLIT_OK 视为通过", ss._verdict(rec({"verdict": "SPLIT_OK"}), data()), "PASS")
eq("SPLIT_OK + 无形变读数 → PASS_NO_DEFORM",
   ss._verdict(rec({"verdict": "SPLIT_OK"}), data(poses=0)), "PASS_NO_DEFORM")

# ── 5. 源码守卫
src = (Path(__file__).resolve().parent / "status_scan.py").read_text(encoding="utf-8")
for name in ("SPLIT_BLOCKED", "SPLIT_PARTIAL", "SPLIT_UNKNOWN"):
    if name not in src:
        FAIL.append(f"源码缺状态 {name}")
if "_split_summary" not in src:
    FAIL.append("源码缺 _split_summary")

if FAIL:
    print(f"FAIL {len(FAIL)}")
    for f in FAIL:
        print("  ×", f)
    sys.exit(1)
print("PASS 9 项")
