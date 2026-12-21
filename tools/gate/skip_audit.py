"""测试生命周期审计：skip 不是通过，永久 skip 是债（2026-12-13）。

为什么不能只看 skip 率：10 个 bpy 专属测试按设计跳过，和一个"资产已删、测试还在
print+return"性质完全不同。前者是环境边界，后者是**报告里的假通过**。
本模块把每个 skip 归成四类，只对"该管的那几类"出结论：

  environmental —— 环境缺失（无 bpy / Blender / Node / Pillow / trimesh / 单仓 checkout）。
                   按设计跳过，放行。
  temporary     —— 资产或外部依赖**暂时**缺。必须有 `# skip-until: YYYY-MM-DD`；
                   没有 = 无法追踪（ERROR）；超期 = 复查（ERROR，期限到了还没人处理）。
                   临期（EXPIRING_DAYS 天内）= WARNING，提前提醒续期或删测。
  obsolete      —— 依赖已永久消失（"已清"/"已迁走"/"不再存在"）。ERROR：
                   应删除、迁移或重写测试，不能留着当装饰。
  unclassified  —— 原因文本认不出。ERROR：要么补关键词，要么写 `# skip-until:`。

另外抓一种"伪 skip"：`print("[skip] ...")` 后面跟 `return`。它在 unittest 报告里
算**通过**，比 skip 更隐蔽（`test_vrm_humanoid` 实测踩过）。

**不只看次数**：一个 temporary 反复出现不等于 obsolete——是否死亡要看依赖还在不在、
业务契约还有没有。本判据只把"声称缺件"与"期限"摆出来，删除决定留给人。

首次上线用基线冻结（同 scripts_root_baseline / except_pass_baseline 的成熟先例）：
存量登记进 baselines/skip_audit_baseline.json，只拦**新增**。

期限不可被基线洗白（2026-12-21）：基线只豁免「无期限/未分类/obsolete/伪 skip」的存量，
**过期项永远直接 ERROR**（当年被冻结的债到期也必须拦红）；`--freeze` 遇到过期项拒绝写基线。
存量债也有日落（2026-12-21）：基线记录冻结日 `__frozen__`，冻结超过 LEGACY_GRACE_DAYS 天仍未
还清（补 skip-until / 删测 / 归类）的条目直接 ERROR，基线不再等于永久豁免。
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
from datetime import date, timedelta
from pathlib import Path

HERE = TOOL_REPO_ROOT
BASELINE = HERE / "baselines" / "skip_audit_baseline.json"

ENV_RX = re.compile(
    r"bpy|blender|node|pillow|trimesh|websockets|环境无|本机无|没装|未安装|需联网|需要联网|"
    r"checkout|不是 git 仓库|技能包|不可导入|导入期退出|"
    r"没有 \w+ 元素|没有 \w+ 字段|无该字段|"  # 数据形态 ≠ 缺件
    r"\Arequires real POSIX Flake8\Z",  # 真实 POSIX / Flake8 测试的完整环境条件
    re.I)
OBSOLETE_RX = re.compile(r"已清|已迁走|永久|不再存在|已删除|已退役")
UNTIL_RX = re.compile(r"skip-until\s*:\s*(\d{4}-\d{2}-\d{2})")
EXPIRING_DAYS = 14       # 临期预警窗口：到期前两周开始提醒
LEGACY_GRACE_DAYS = 90   # 基线冻结存量债的日落宽限：冻结后 90 天内必须还清
META_KEY = "__frozen__"  # 基线 meta：{"on": 冻结日, "grace_days": 宽限天数}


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


def scan(root: Path | None = None, today: date | None = None) -> list:
    """→ [{file, line, kind, reason, cls, deadline, verdict}]。

    verdict ∈ {"ok", "no-deadline", "expired", "obsolete", "unclassified", "pseudo-skip"}
    只有 "ok" 是干净；其余由 report() 决定 ERROR / WARNING。
    today 可注入（模拟未来日期验收期限机制）。
    """
    root = Path(root or HERE)
    tests = root / "tests"
    today = today or date.today()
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
            row = {"file": rel, "line": node.lineno, "kind": name,
                   "reason": reason, "cls": cls,
                   "deadline": str(dl) if dl else None, "verdict": verdict}
            if verdict == "expired":
                row["overdue_days"] = (today - dl).days
            out.append(row)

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


def freeze(rows, path: Path | None = None, today: date | None = None) -> dict:
    """把当前非 ok 项按 (file, reason) 计数冻结，并写入冻结日与日落宽限。

    存在过期项时拒绝冻结（抛 ValueError）：把已过期的债写进基线等于永久洗白。
    """
    expired = [r for r in rows if r["verdict"] == "expired"]
    if expired:
        sample = "；".join(f"{r['file']}:{r['line']}（期限 {r['deadline']}）"
                           for r in expired[:5])
        raise ValueError(f"有 {len(expired)} 条 skip 已过期，先处理或续期再冻结基线：{sample}")
    frozen_on = (today or date.today()).isoformat()
    base: dict = {META_KEY: {"on": frozen_on, "grace_days": LEGACY_GRACE_DAYS}}
    for r in rows:
        if r["verdict"] == "ok":
            continue
        k = f"{r['file']}::{r['reason'][:60]}"
        base[k] = base.get(k, 0) + 1
    p = Path(path or BASELINE)
    write_json(p, base, indent=1, sort_keys=True, newline=True)
    return base


def baseline_due(base: dict):
    """→ 基线冻结债的日落日期（date）或 None（老基线无 meta）。"""
    meta = base.get(META_KEY) if isinstance(base, dict) else None
    if not isinstance(meta, dict):
        return None
    try:
        grace = int(meta.get("grace_days") or LEGACY_GRACE_DAYS)
        return date.fromisoformat(str(meta.get("on"))) + timedelta(days=grace)
    except (TypeError, ValueError):
        return None


def report(rows, base: dict | None = None, today: date | None = None) -> tuple:
    """→ (errors, warnings)。

    - expired：过期 forever 直接 ERROR，不看基线（基线的 freeze 也拒绝收录过期项）；
    - 其余非 ok：基线内的存量不报红，只报新增；但基线冻结债超过日落宽限（默认 90 天）
      仍未还清 → ERROR（基线不是永久豁免）；
    - ok 但带期限且落在临期窗口：WARNING，提醒续期或删测。
    """
    base = base or {}
    today = today or date.today()
    due = baseline_due(base)
    errors, warns = [], []
    seen: dict = {}
    for r in rows:
        if r["verdict"] == "ok":
            dl = r.get("deadline")
            if dl and r.get("cls") == "temporary":
                try:
                    # 必须用注入的 today（与 scan/expired/日落判定同一时点），否则模拟日期自测失真。
                    left = (date.fromisoformat(dl) - today).days
                except ValueError:
                    left = None
                if left is not None and 0 <= left <= EXPIRING_DAYS:
                    warns.append(f"{r['file']}:{r['line']} [temporary/expiring] "
                                 f"期限 {dl} 还剩 {left} 天（临期提醒，请续期或删测）：{r['reason'][:70]}")
            continue
        tag = f"{r['file']}:{r['line']}"
        msg = f"{tag} [{r['cls']}/{r['verdict']}] {r['reason'][:70]}"
        if r["verdict"] == "expired":
            overdue = r.get("overdue_days")
            tail = f"已过 {overdue} 天" if isinstance(overdue, int) else "已过"
            errors.append(msg + f"  ← 期限 {r['deadline']} {tail}，复查是否还缺件（删测/续期/补回资产）")
            continue
        k = f"{r['file']}::{r['reason'][:60]}"
        seen[k] = seen.get(k, 0) + 1
        if seen[k] <= int(base.get(k, 0)):
            if due is not None and today > due:
                errors.append(msg + f"  ← 基线冻结宽限已于 {due.isoformat()} 到期，仍未还清"
                                    f"（补 `# skip-until:` 期限 / 删测 / 归类）")
            continue        # 基线内：存量债，不拦新增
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
        try:
            base = freeze(rows)
        except ValueError as exc:
            print(f"× 拒绝冻结：{exc}")
            return 1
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
    verdict = "FAIL" if errors else ("WARN" if warns else "OK")
    print(f"skip-audit：{verdict}（错误 {len(errors)} / 预警 {len(warns)}）")
    # 基线自己报门牌：这份「OK」读的是 HEAD 里的基线，还是只在本机成立
    from diagnostics.probes import provenance as PR
    print("skip_audit/provenance：")
    rc = PR.report([BASELINE], root=root)
    return rc or (0 if not errors else 1)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
