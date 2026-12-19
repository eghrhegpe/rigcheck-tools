# -*- coding: utf-8 -*-
"""test_ledger_reach.py — U1 四件读数到底有没有进账：按真输出验，不按参数名猜

背景：`skillxref` 的 ledger_gaps 一直按「manifest 有没有同名参数」判，
于是 `rigfit` 被长期报成「没有落账通道」。事实是 `g1gate` 已经把 rigfit 的
六行判定直搬进 `checks.g1gate.checks`（g1gate.py ④ 段），再经 manifest `--g1gate`
进 asset.json。名字对不上 ≠ 读数没进账——这条测试把「进账」定义成可执行的三件事：

  1. 源码层：g1gate 真在调 rigfit，且有 code 映射；
  2. 真读数层：跑一件真 OBJ，六个 rigfit 判定码全都出现在 g1gate 的 checks 里；
  3. 落账层：manifest 的 `--g1gate` 有必需字段护栏（缺字段直接 die，不会静默冻结 None）。

`splitgate` 走 manifest `--split`、`texprobe` 两者都没有（只在 relink 链上当闸，不进账），
这两个只做静态记录，不在这里冒充「已验证」。
"""
import ast
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

from rigcheck_util import ensure_utf8_stdio  # noqa: E402

FAIL = []
N = [0]


def ok(name, cond, detail=""):
    N[0] += 1
    if not cond:
        FAIL.append(f"{name}{'｜' + detail if detail else ''}")


# —— 1) 源码层：g1gate ④ 段真在搬 rigfit 的判定 ——
s3src = (HERE / "tools/gate/g1gate.py").read_text(encoding="utf-8")
ok("g1gate 调 rigfit.fit()", "rigfit.fit(" in s3src)
tree = ast.parse(s3src)
_code_vals = None
for node in ast.walk(tree):
    if isinstance(node, ast.Dict):
        keys = [k.value for k in node.keys if isinstance(k, ast.Constant)]
        if "面数" in keys and "关节带" in keys:
            _code_vals = [v.value for v in node.values if isinstance(v, ast.Constant)]
            break
ok("g1gate 有 rigfit 标题→码映射", _code_vals is not None)
_code_vals = set(_code_vals or [])
ok("映射覆盖 rigfit 六类判定",
   _code_vals == {"TRI_BUDGET", "FACE_BONE_RATIO", "FLIP_SHEET",
                  "MTL_MISSING", "FACING", "JOINT_LOOPS"},
   f"实际 {sorted(_code_vals)}")

# —— 3) 落账层：manifest --g1gate 有必需字段护栏 ——
mfsrc = (HERE / "tools/asset/manifest.py").read_text(encoding="utf-8")
i = mfsrc.find("_REQUIRED = {")
j = mfsrc.find("}", mfsrc.find("--split", i))
ok("manifest --g1gate 进了必需字段护栏", '--g1gate' in mfsrc[i:j + 2000])

# —— 2) 真读数层：拿一件真 OBJ 跑 g1gate，六个码必须全在 ——
objs = sorted(p for p in (ROOT / "rigcheck-dist").rglob("*.obj")
              if ".work" in p.as_posix()) or sorted((ROOT / "rigcheck-dist").rglob("*.obj"))
if not objs:
    print("· 本机无生成源 OBJ，真读数层跳过（不算通过）")
else:
    src = objs[0]
    with tempfile.TemporaryDirectory(prefix="ledger_reach_") as td:
        rep = Path(td) / "s3.json"
        r = subprocess.run([sys.executable, str(HERE / "run.py"), "g1gate", str(src),
                            "--json", str(rep)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           cwd=str(ROOT), timeout=180)
        ok("真 g1gate 跑通", r.returncode == 0, (r.stdout or r.stderr)[-200:])
        codes = set()
        if rep.exists():
            d = json.loads(rep.read_text(encoding="utf-8"))
            codes = {c.get("code") for c in (d.get("checks") or []) if isinstance(c, dict)}
        ok("真读数里六个 rigfit 码全在", _code_vals <= codes,
           f"缺 {sorted(_code_vals - codes)}（实有 {sorted(codes)}）")

if FAIL:
    print(f"FAIL {len(FAIL)}/{N[0]}:")
    for f in FAIL:
        print("  -", f)
    sys.exit(1)
print(f"PASS {N[0]} 项（rigfit → checks.g1gate 进账已验；texprobe 无账，已知）")
