# -*- coding: utf-8 -*-
"""import_smoke.py — 导入可达性：AST 说「声明齐了」，它说「真的导得进」（2026-12-13）。

为什么 AST 不够（用户判断，docs/024 L01 的残余）：
`cleanroom_audit` 只能证明「requirements 里写了、路径里插了」。但
    声明了 ≠ 装上了；插了路径 ≠ 目标模块在
干净检出上真正会炸的是后者。所以 A 闸补这一条**实际导入**：

    对每个包（含 tools.* / infrastructure.* 子包，带 __init__.py）跑一次 import：
      OK        导入成功
      SKIP      ModuleNotFoundError 的缺失名属于 bpy 家族（本机/CI 无 Blender，按设计跳过）
      FAIL      其它任何异常（缺第三方、缺仓内件、__init__ 里写错）

只导包、不导脚本：脚本顶层可能有 argparse/sys.exit 之类副作用，逐个 import
等于把它们跑一遍；脚本级可达性由 testrun（每个文件子进程）覆盖。

用法：
  python3 import_smoke.py            # 人读
  python3 import_smoke.py --json
  python3 import_smoke.py --check    # 有 FAIL → rc=1（CI 用）
"""
from __future__ import annotations

import argparse
import importlib
import json
import os as _os
import sys
from pathlib import Path

sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))

from paths_hash import TOOL_REPO_ROOT  # noqa: E402
HERE = TOOL_REPO_ROOT
SKIP_DIRS = {"reports", "__pycache__", ".git", ".work", "archive", "vendor", "node_modules", "tests"}
BPY = {"bpy", "bmesh", "mathutils", "addon_utils", "bpy_extras", "bpy_types",
       "bgl", "gpu", "blf", "idprop", "rna_prop_ui", "aud", "bl_math"}


def packages(root: Path) -> list[str]:
    """所有带 __init__.py 的包（点分路径），递归覆盖 tools.* / infrastructure.* 子包。"""
    root = Path(root)
    out = []
    for dp, dns, fns in _os.walk(root):
        dns[:] = [d for d in dns if d not in SKIP_DIRS and not d.startswith(".")]
        p = Path(dp)
        if p == root or "__init__.py" not in fns:
            continue
        out.append(p.relative_to(root).as_posix().replace("/", "."))
    return sorted(out)


def scan(root=None) -> dict:
    root = Path(root or HERE)
    ok, fail, skip = [], [], []
    sys.path.insert(0, str(root))
    for name in packages(root):
        try:
            importlib.import_module(name)
            ok.append(name)
        except ModuleNotFoundError as e:
            missing = (e.name or "").split(".")[0]
            if missing in BPY or missing.startswith("bpy_"):
                skip.append({"pkg": name, "why": f"needs bpy（{missing}）"})
            else:
                fail.append({"pkg": name, "err": f"ModuleNotFoundError: {missing}"})
        except Exception as e:  # noqa: BLE001
            fail.append({"pkg": name, "err": f"{type(e).__name__}: {e}"})
    return {"root": str(root), "ok": ok, "fail": fail, "skip": skip}


def main() -> int:
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root", nargs="?", default=str(HERE))
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    from core.cli import require_input_dir
    if not require_input_dir(a.root, "扫描根目录"):
        return 2
    rep = scan(a.root)
    if a.json:
        print(json.dumps(rep, ensure_ascii=False, indent=1))
    else:
        print(f"导入可达性：{len(rep['ok'])} 个族包 OK / {len(rep['skip'])} 个 SKIP / "
              f"{len(rep['fail'])} 个 FAIL")
        for s in rep["skip"]:
            print(f"  · SKIP {s['pkg']}  {s['why']}")
        for f in rep["fail"]:
            print(f"  × FAIL {f['pkg']}  {f['err']}")
    return 1 if (a.check and rep["fail"]) else 0


if __name__ == "__main__":
    sys.exit(main())
