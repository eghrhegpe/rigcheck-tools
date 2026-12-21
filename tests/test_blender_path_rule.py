r"""test_blender_path_rule.py — 规则 2（Blender 路径旁路）必须认三种安装位形态。

2026-12-11 实测的失效：旧正则只有 `Blender[^"']{0,20}blender\.exe` 一条（Windows 形态），
本机 7 处 Linux 硬编码 `…/blender-5.2.5-linux-x64/`（后面接可执行名）全数漏判，规则 2 命中 0，
规则形同虚设。凡「字面量里出现安装目录」都该红，运行时取值一律 blender_path.try_find()。
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from infrastructure.registry import blender_path  # noqa: E402
import toollint  # noqa: E402

FAIL, N = [], [0]


def ok(name, cond, detail=""):
    N[0] += 1
    if not cond:
        FAIL.append(f"{name}{(' — ' + detail) if detail else ''}")


# ---- 1) 该判红的形态（本机真实出现过） ----
RED = [
    'BLENDER = "/home/user/dev/_tools/blender-5.2.5-linux-x64/blender"',  # noqa: B2  规则 2 的样本，不是安装位
    'BLENDER = "/home/user/opt/blender-5.2.5-linux-x64/blender"',  # noqa: B2  规则 2 的样本，不是安装位
    'BLENDER_PY = "/home/user/dev/_tools/blender-5.2.5-linux-x64/5.2/python/bin/python3.13"',  # noqa: B2  规则 2 的样本，不是安装位
    'DEFAULT_BLENDER = "/usr/bin/blender"',  # noqa: B2  规则 2 的样本，不是安装位
    '_DEV_PATTERNS = ("dev/_tools/blender*/blender",)',  # noqa: B2  规则 2 的样本，不是安装位
    r"Blender 5.2\blender.exe",  # noqa: B2  规则 2 的样本，不是安装位
]
for s in RED:
    ok(f"应判红：{s[:56]}", bool(toollint.RE_BLENDER_PATH.search(s)))

# ---- 2) 不该判红：正常取值 / 注释 / 变量名 ----
GREEN = [
    "BLENDER = blender_path.find()",
    'w = shutil.which("blender")',
    'subprocess.run([bl, "-b", "-P", x])',
    'title = "blender"',
    "# 用 blender -b --python 跑",
    '_ENV = ("RIGCHECK_BLENDER", "BLENDER_EXE")',
]
for s in GREEN:
    ok(f"不该判红：{s[:52]}", not toollint.RE_BLENDER_PATH.search(s))

# ---- 3) `# noqa: B2` 是唯一豁免口 ----
ok("noqa: B2 被认", bool(toollint.RE_BLENDER_OK.search(
    '_FAKE = "/fake/blender"  # noqa: B2')))
ok("noqa 前缀不同不误认", not toollint.RE_BLENDER_OK.search("# noqa: E402"))
ok("裸 noqa 不算", not toollint.RE_BLENDER_OK.search("# noqa"))


# ---- 4) 端到端：临时工具仓里的命中与豁免 ----
import tempfile  # noqa: E402

with tempfile.TemporaryDirectory() as td:
    root = Path(td)
    (root / "hard.py").write_text(
        'BLENDER = "/home/user/opt/blender-5.2.5-linux-x64/blender"\n', encoding="utf-8")  # noqa: B2  规则 2 的样本，不是安装位
    (root / "okay.py").write_text(
        'import blender_path\nBLENDER = blender_path.find()\n', encoding="utf-8")
    (root / "waived.py").write_text(
        '_FAKE = "/fake/blender"  # noqa: B2\n', encoding="utf-8")
    (root / "tests").mkdir()
    (root / "tests" / "deep.py").write_text(
        'BLENDER = "/opt/blender-9.9/blender"\n', encoding="utf-8")  # noqa: B2  规则 2 的样本，不是安装位

    hits = toollint.check_blender_bypass(root)
    names = sorted(h[0] for h in hits)
    ok("根目录硬编码被抓", "hard.py" in names, str(names))
    ok("合规文件不进结果", "okay.py" not in names, str(names))
    ok("noqa 豁免生效", "waived.py" not in names, str(names))
    ok("tests/ 子目录也被扫", "tests/deep.py" in names, str(names))
    ok("命中数恰好 2", len(hits) == 2, f"got {len(hits)}: {names}")


# ---- 5) bundled_python：从安装目录推自带解释器，找不到回落不抛 ----
sys_ok = blender_path.bundled_python("/nonexistent/blender")  # noqa: B2  规则 2 的样本，不是安装位
ok("bundled_python 找不到时不抛", isinstance(sys_ok, str) and sys_ok != "")
real = blender_path.try_find()
if real:
    bp = blender_path.bundled_python(real)
    ok("bundled_python 解析出 blender 目录下的 python",
       "/python/bin/python3" in bp or bp == sys.executable, bp)
else:
    ok("本机无 blender 时跳过 bundled_python 解析", True)


# ---- 6) 环境变量四名都认 ----
import os  # noqa: E402
import unittest.mock as mock  # noqa: E402
# 用真实存在的可执行当假值：try_find 会校验 Path(v).exists()，不存在的变量按「没设」处理
# （这是防误配的正确行为——写错路径不该静默通过，而该继续往下探测）
probe = sys.executable
for key in ("RIGCHECK_BLENDER", "BLENDER_EXE", "RIG_BLENDER", "BLENDER"):
    env = {k: "" for k in ("RIGCHECK_BLENDER", "BLENDER_EXE", "RIG_BLENDER", "BLENDER")}
    env[key] = probe
    with mock.patch.dict(os.environ, env, clear=False):
        os.environ.pop("BLENDER", None) if key != "BLENDER" else None
        got = blender_path.try_find()
        ok(f"{key} 优先于探测", got == probe, str(got))

# 变量指向不存在的路径 → 不当成有效配置，继续探测（不静默）
with mock.patch.dict(os.environ, {"RIGCHECK_BLENDER": "/nope/not-here"}, clear=False):
    got2 = blender_path.try_find()
    ok("失效环境变量被跳过", got2 != "/nope/not-here", str(got2))


# ---- 7) RIGCHECK_NO_SYSTEM_BLENDER=1：分片车道禁用系统自动探测，只认显式环境变量 ----
off_env = {"RIGCHECK_NO_SYSTEM_BLENDER": "1"}
for k in ("RIGCHECK_BLENDER", "BLENDER_EXE", "RIG_BLENDER", "BLENDER"):
    off_env[k] = ""
with mock.patch.dict(os.environ, off_env, clear=False):
    for k in ("RIGCHECK_BLENDER", "BLENDER_EXE", "RIG_BLENDER", "BLENDER"):
        os.environ.pop(k, None)
    ok("NO_SYSTEM_BLENDER 下 try_find 不探测系统路径", blender_path.try_find() is None,
       str(blender_path.try_find()))
    _exe, _why = blender_path.asset_runtime()
    ok("NO_SYSTEM_BLENDER 下 asset_runtime 拒判并带开关名",
       _exe is None and "RIGCHECK_NO_SYSTEM_BLENDER" in _why, _why)
with mock.patch.dict(os.environ, {"RIGCHECK_NO_SYSTEM_BLENDER": "1", "RIGCHECK_BLENDER": probe}, clear=False):
    ok("NO_SYSTEM_BLENDER 仍尊重显式 RIGCHECK_BLENDER",
       blender_path.try_find() == probe, str(blender_path.try_find()))
with mock.patch.dict(os.environ, {"RIGCHECK_NO_SYSTEM_BLENDER": "0"}, clear=False):
    ok("NO_SYSTEM_BLENDER=0 视为未开启", blender_path.auto_discovery_disabled() is False)


if FAIL:
    print(f"FAIL {len(FAIL)}/{N[0]}")
    for f in FAIL:
        print("  ×", f)
    sys.exit(1)
print(f"PASS（{N[0]} 项）")
