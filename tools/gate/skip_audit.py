"""测试生命周期审计：skip 不是通过，永久 skip 是债（2026-12-13）。

为什么不能只看 skip 率：10 个 bpy 专属测试按设计跳过，和一个"资产已删、测试还在
print+return"性质完全不同。前者是环境边界，后者是**报告里的假通过**。
本模块把每个 skip 归成四类，只对"该管的那几类"出结论：

  environmental —— 环境缺失（无 bpy / Blender / Node / Pillow / trimesh / 单仓 checkout）。
                   按设计跳过，放行。
  temporary     —— 资产或外部依赖**暂时**缺。必须有 `# skip-until: YYYY-MM-DD`；
                   没有 = 无法追踪（ERROR）；超期 = 该复查（WARNING）。
  obsolete      —— 依赖已永久消失（"已清"/"已迁走"/"不再存在"）。ERROR：
                   应删除、迁移或重写测试，不能留着当装饰。
  unclassified  —— 原因文本认不出。ERROR：要么补关键词，要么写 `# skip-until:`。

另外抓一种"伪 skip"：`print("[skip] ...")` 后面跟 `return`。它在 unittest 报告里
算**通过**，比 skip 更隐蔽（`test_vrm_humanoid` 实测踩过）。

**不只看次数**：一个 temporary 反复出现不等于 obsolete——是否死亡要看依赖还在不在、
业务契约还有没有。本判据只把"声称缺件"与"期限"摆出来，删除决定留给人。

首次上线用基线冻结（同 scripts_root_baseline / except_pass_baseline 的成熟先例）：
存量登记进 baselines/skip_audit_baseline.json，只拦**新增**。
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/gate)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import read_json, write_json  # noqa: E402

from rigcheck_util import ensure_utf8_stdio

ensure_utf8_stdio()      # 纯 Python 直跑件打印 ✓⚠→ 必须兜底（docs/143）

import argparse
import ast
import re
import sys
from datetime import date
from pathlib import Path

HERE = TOOL_REPO_ROOT
BASELINE = HERE / "baselines" / "skip_audit_baseline.json"

ENV_RX = re.compile(
    r"bpy|blender|node|pillow|trimesh|websockets|环境无|本机无|没装|未安装|"
    r"checkout|不是 git 仓库|技能包|不可导入|导入期退出|"
    r"没有 \w+ 元素|没有 \w+ 字段|无该字段|"  # 数据形态 ≠ 缺件
    r"\Arequires real POSIX Flake8\Z",  # 真实 POSIX / Flake8 测试的完整环境条件
    re.I)
OBSOLETE_RX = re.compile(r"已清|已迁走|永久|不再存在|已删除|已退役")
UNTIL_RX = re.compile(r"skip-until\s*:\s*(\d{4}-\d{2}-\d{2})")


def _text_of(node) -> str:
    """skip 的原因参数（Constant 或 f-string 的静态部分）。"""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        parts = []
        for v in node.values:
            if isinstance(v, ast.Constant):
                parts.append(str(v.value))
            else:
                parts.append("{…}")
        return "".join(parts)
    return ""


def classify(reason: str) -> str:
    if not reason:
        return "unclassified"
    if OBSOLETE_RX.search(reason):
        return "obsolete"
    if ENV_RX.search(reason):
        return "environmental"
    return "temporary"


def _line_text(lines, ln: int) -> str:
    return lines[ln - 1] if 0 < ln <= len(lines) else ""


def scan(root: Path | None = None) -> list:
    """→ [{file, line, kind, reason, cls, deadline, verdict}]。

    verdict ∈ {"ok", "no-deadline", "expired", "obsolete", "unclassified", "pseudo-skip"}
    只有 "ok" 是干净；其余由 report() 决定 ERROR / WARNING。
    """
    root = Path(root or HERE)
    tests = root / "tests"
    today = date.today()
    out = []
    for p in sorted(tests.glob("test_*.py")):
        try:
            src = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        lines = src.splitlines()
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        rel = f"tests/{p.name}"

        # ① self.skipTest("…") / skipIf / skipUnless 装饰器
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            name = getattr(fn, "attr", None) or getattr(fn, "id", None)
            if name not in ("skipTest", "skipIf", "skipUnless", "skip"):
                continue
            args = node.args
            reason = ""
            if name == "skipTest" and args:
                reason = _text_of(args[0])
            elif name in ("skipIf", "skipUnless") and len(args) >= 2:
                reason = _text_of(args[1])
            if not reason:
                continue
            cls = classify(reason)
            dl = None
            m = UNTIL_RX.search(_line_text(lines, node.lineno)) or UNTIL_RX.search(_line_text(lines, node.lineno - 1))
            if m:
                try:
                    dl = date.fromisoformat(m.group(1))
                except ValueError:
                    dl = None
            if cls == "environmental":
                verdict = "ok"
            elif cls == "obsolete":
                verdict = "obsolete"
            elif dl is None:
                verdict = "no-deadline"
            elif dl < today:
                verdict = "expired"
            else:
                verdict = "ok"
            out.append({"file": rel, "line": node.lineno, "kind": name,
                        "reason": reason, "cls": cls,
                        "deadline": str(dl) if dl else None, "verdict": verdict})

        # ② print("[skip] …") 紧跟 return：伪 skip，报告里算通过
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            body = node.body
            for i, st in enumerate(body[:-1]):
                if not isinstance(st, ast.Expr) or not isinstance(st.value, ast.Call):
                    continue
                f = st.value.func
                if getattr(f, "id", None) != "print":
                    continue
                txt = " ".join(_text_of(a) for a in st.value.args)
                nxt = body[i + 1]
                if "[skip]" in txt and isinstance(nxt, ast.Return):
                    out.append({"file": rel, "line": st.lineno, "kind": "print+return",
                                "reason": txt[:80], "cls": "temporary",
                                "deadline": None, "verdict": "pseudo-skip"})
    return out


def load_baseline(path: Path | None = None) -> dict:
    p = Path(path or BASELINE)
    if not p.is_file():
        return {}
    try:
        return read_json(p)
    except (OSError, ValueError):
        return {}


def freeze(rows, path: Path | None = None) -> dict:
    """把当前非 ok 项按 (file, reason) 计数冻结。"""
    base: dict = {}
    for r in rows:
        if r["verdict"] == "ok":
            continue
        k = f"{r['file']}::{r['reason'][:60]}"
        base[k] = base.get(k, 0) + 1
    p = Path(path or BASELINE)
    write_json(p, base, indent=1, sort_keys=True, newline=True)
    return base


def report(rows, base: dict | None = None) -> tuple:
    """→ (errors, warnings)。基线内的存量不报红，只报新增。"""
    base = base or {}
    errors, warns = [], []
    seen: dict = {}
    for r in rows:
        if r["verdict"] == "ok":
            continue
        k = f"{r['file']}::{r['reason'][:60]}"
        seen[k] = seen.get(k, 0) + 1
        if seen[k] <= int(base.get(k, 0)):
            continue        # 基线内：存量债，不拦新增
        tag = f"{r['file']}:{r['line']}"
        msg = f"{tag} [{r['cls']}/{r['verdict']}] {r['reason'][:70]}"
        if r["verdict"] == "expired":
            warns.append(msg + f"  ← 期限 {r['deadline']} 已过，复查是否还缺件")
        else:
            errors.append(msg)
    return errors, warns


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="审计测试跳过原因与期限")
    parser.add_argument("root", nargs="?", type=Path, default=HERE)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="审计，不写基线（默认）")
    mode.add_argument("--freeze", action="store_true", help="重新生成基线")
    options = parser.parse_args(argv[1:] if argv is not None else [])
    root = options.root
    if not any(path.is_file() for path in (root / "tests").glob("test_*.py")):
        parser.error(f"未找到 tests/test_*.py，无法审计：{root}")
    rows = scan(root)
    if options.freeze:
        base = freeze(rows)
        print(f"冻结 {len(base)} 条 skip 债 → {BASELINE}")
        return 0
    errors, warns = report(rows, load_baseline())
    from collections import Counter
    c = Counter(r["cls"] for r in rows)
    print(f"skip 总 {len(rows)} 处：environmental {c['environmental']} / "
          f"temporary {c['temporary']} / obsolete {c['obsolete']}")
    for w in warns:
        print(f"· WARN {w}")
    for e in errors:
        print(f"× {e}")
    print(f"skip-audit：{'OK' if not errors else 'FAIL'}（新增 {len(errors)} / 超期 {len(warns)}）")
    # 基线自己报门牌：这份「OK」读的是 HEAD 里的基线，还是只在本机成立
    from diagnostics.probes import provenance as PR
    print("skip_audit/provenance：")
    rc = PR.report([BASELINE], root=root)
    return rc or (0 if not errors else 1)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
