# -*- coding: utf-8 -*-
"""test_status_split.py — 拆件闸门接入首屏判定（docs/790）"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from infrastructure.registry import status_scan as ss  # noqa: E402

FAIL = []
N = [0]


def eq(name, a, b):
    N[0] += 1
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
src = (Path(__file__).resolve().parent.parent / "infrastructure/registry/status_scan.py").read_text(encoding="utf-8")
for name in ("SPLIT_BLOCKED", "SPLIT_PARTIAL", "SPLIT_UNKNOWN"):
    if name not in src:
        FAIL.append(f"源码缺状态 {name}")
if "_split_summary" not in src:
    FAIL.append("源码缺 _split_summary")

# ── 10. 发现层缓存（_walk_files）的寿命：一趟扫描一套，不许跨扫描泄漏（12-06 性能改造）
import tempfile

_tmp = Path(tempfile.mkdtemp())
(_tmp / "生成源").mkdir()
(_tmp / "生成源" / "a.obj").write_text("v 0 0 0\n", encoding="utf-8")
ss._LISTING.clear()
ss._WALK.clear()
eq("首趟命中 1 件", len(ss._mesh_files(_tmp, ".obj")), 1)
(_tmp / "生成源" / "b.obj").write_text("v 0 0 0\n", encoding="utf-8")
ss._WALK.clear()                      # = scan_tree 开头做的事
eq("清缓存后必须看见新件", len(ss._mesh_files(_tmp, ".obj")), 2)
if "_WALK.clear()" not in src:
    FAIL.append("scan_tree 未清 _WALK —— 缓存会跨扫描泄漏（旧读数冒充新读数）")

# ── 10b. 一个资产目录只走一次盘：多个后缀 / 多次发现调用共用同一趟写盘（12-06）
ss._LISTING.clear()
ss._WALK.clear()
_walks = []
_orig_walk = ss.os.walk
def _counting_walk(p, *a, **k):
    _walks.append(str(p))
    return _orig_walk(p, *a, **k)
ss.os.walk = _counting_walk
try:
    ss._mesh_files(_tmp, ".obj")
    ss._mesh_files(_tmp, ".blend")
    ss._mesh_files_by_outfit(_tmp, ".obj")
finally:
    ss.os.walk = _orig_walk
eq("3 次发现调用只走 1 趟盘", len(_walks), 1)

# ── 11. 单资产模式 scan_tree(only=)：过滤口径与 partial 标记（12-06，brief 提速）
_t2 = Path(tempfile.mkdtemp())
for _n in ("甲-资产", "乙-资产"):
    (_t2 / _n).mkdir()
    (_t2 / _n / "asset.json").write_text("{}", encoding="utf-8")
_only = ss.scan_tree(_t2, only="甲")
eq("only 只命中 1 件", [a["dir"] for a in _only["assets"]], ["甲-资产"])
eq("only 必带 partial 标记", _only.get("partial"), True)
eq("only 不做全树指针普查", _only["md_dangling"], [])
eq("only miss 给空表", ss.scan_tree(_t2, only="丙")["assets"], [])
eq("全树模式不带 partial", ss.scan_tree(_t2).get("partial"), False)
# 轻量清单必须与 scan_tree 的 assets 同源同序（brief 的用法/拼错提示走它）
eq("asset_dir_names 与 assets 同序",
   ss.asset_dir_names(_t2), [a["dir"] for a in ss.scan_tree(_t2)["assets"]])

if FAIL:
    print(f"FAIL {len(FAIL)}")
    for f in FAIL:
        print("  ×", f)
    sys.exit(1)
print(f"PASS {N[0]} 项")
