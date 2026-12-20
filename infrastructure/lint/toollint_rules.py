"""toollint 新规则组的**实现体**（规则 18–23）。

为什么独立文件：toollint.py 主体在与并行开发线同时改，拆出来避免抢同一路径；
本文件只导出纯函数，`toollint.py` 负责调用与打印。

五条规则的共同出处：`docs/739`（R38 轮 78 条代码级缺陷审计）。
每条规则都对应台账里**已独立复现**的缺陷，不是「猜测的风险」。

写这类规则的通则（踩过）：
- **必须能定位到行号** —— 报告要能直接跳过去看；
- **必须给豁免机制** —— 否则存量一刷就红 200 条，规则会被当成噪声；
- **豁免要能解释为什么** —— 白名单要写理由，不是「先关掉」。
"""

import os as _os, sys as _sys
# 从 `_rigcheck/infrastructure/lint/` 回到工具仓根，再导入根级公共层。
_TOOL_ROOT = _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
if _TOOL_ROOT not in _sys.path:
    _sys.path.insert(0, _TOOL_ROOT)

import ast
from tools.animation import fastast
import json
import os
import re
from pathlib import Path

from proc_io import read_json  # noqa: E402
from core.astscan import exit_call_name, main_guard_ids, unreachable_after_stop  # noqa: E402
from rigcheck_util import asset_dir_candidates  # 账本搬家：规则 23 跨候选根枚举（2026-12-03）


def _tree_of(p):
    """Share immutable trees by content, including same-size edits within one timestamp."""
    try:
        return fastast.parse(p.read_text(encoding="utf-8", errors="replace"), str(p))
    except (OSError, SyntaxError):
        return None


def _rel(here: Path, p: Path) -> str:
    """规则命中一律回**相对仓根路径**：基线冻结表、去重和报告都用同一把钥匙。

    旧规则回 `p.name`，而 `toollint_rules_baseline.STOCK` 的键是 `tools/viewer/...`；
    分层后子目录文件永远匹配不上基线 → 要么重复报红、要么整条规则在根级失明。
    """
    try:
        return p.relative_to(here).as_posix()
    except ValueError:
        return p.name


def _scan(here: Path, pattern: str, only=None):
    """判据扫描的文件集（单一语义源）。

    口径（2026-12-19 收口）：
      · 默认 = 规范脚本 `registry.script_paths(here)`（根级 + 族目录 + 分层目录）；
        `test_*.py` 模式额外包含 `tests/`（测试退出码规则要能看到分层后的测试）。
      · `only` = pre-commit 增量，按 basename / 相对路径 / stem 解析规范脚本 + tests。
      · `TOOLLINT_SCOPE=root` / `all` 仅作显式调试逃生口（`--tree` 用 all 量任意外部树）。
    旧默认 root 让分类到子目录后的 20 条规则只扫根级 10 件，读数绿但整套失明。
    """
    import fnmatch
    import os
    import registry
    scope = (os.environ.get("TOOLLINT_SCOPE") or "").strip().lower()
    if only:
        only = {str(n) for n in only}
        rels = {n for n in only if "/" in n}
        names = only - rels
        out = set()
        # 2026-12-20：显式相对路径（run_fast 的全层级 staged .py）直接按 here/rel 解析，
        # 不要求文件在 registry.script_paths 池里（scripts/ archive/ 等未声明目录也能判）。
        for n in rels:
            q = here / n
            if q.is_file() and ".git" not in q.parts and fnmatch.fnmatch(q.name, pattern):
                out.add(q)
        if names:
            pool = list(registry.script_paths(here))
            td = here / "tests"
            if td.is_dir():
                pool += sorted(td.glob("*.py"))
            for q in pool:
                if not q.is_file() or ".git" in q.parts:
                    continue
                if not fnmatch.fnmatch(q.name, pattern):
                    continue
                rel = q.relative_to(here).as_posix()
                if q.name in names or q.stem in names or rel in names or rel[:-3] in names:
                    out.add(q)
        return sorted(out)
    if scope == "all":
        return sorted(q for q in here.rglob(pattern) if q.is_file() and ".git" not in q.parts)
    if scope == "root":
        return sorted(q for q in here.glob(pattern) if q.is_file())
    pool = list(registry.script_paths(here))
    if pattern.startswith("test_"):
        td = here / "tests"
        if td.is_dir():
            pool += sorted(td.glob("*.py"))
    out = []
    for q in pool:
        if not q.is_file() or ".git" in q.parts:
            continue
        if fnmatch.fnmatch(q.name, pattern):
            out.append(q)
    return sorted(set(out))



# ────────────────────────────────────────────────────────────────────
# 规则 18：退出码契约（SystemExit(字符串) ⇒ rc=1，调用方常只拦 rc>=2）
# ────────────────────────────────────────────────────────────────────
# 缺陷来源：R38-F33。`raise SystemExit("msg")` 在 Python 里退出码是 **1**（不是 2）。
# 而 run.py:623 的子进程契约是 `if p.returncode >= 2:` ⇒ rc=1 被当「正常」放行。
# 后果：manifest 校验失败（asset.json 根本没写）deliver 却返回 0。
#
# 口径：**只抓「抛字符串」**（SystemExit("...")），不抓 SystemExit(0) / SystemExit(code)——
# 后两者是规规矩矩的退出码，属于正确用法。

class _SystemExitStrVisitor(ast.NodeVisitor):
    """抓 `raise SystemExit(<字符串>)` 与 `sys.exit(<字符串>)`。

    只抓**确定是字符串**的实参：str 字面量 / f-string。`sys.exit(main())` 传的是计算出的
    int，退出码语义正确，不是缺陷（这是本规则第一版误伤 40 处的原因）。
    """

    def __init__(self):
        self.hits = []

    @staticmethod
    def _is_definitely_str(node) -> bool:
        """实参确定是字符串吗？（str 字面量 / f-string / 字符串拼接）"""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return True
        if isinstance(node, ast.JoinedStr):     # f"..."
            return True
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            # "a" + something —— 只要有一侧是 str 字面量就算（str + str 的结果是 str）
            for side in (node.left, node.right):
                if isinstance(side, ast.Constant) and isinstance(side.value, str):
                    return True
        return False

    def visit_Raise(self, node):
        exc = node.exc
        if isinstance(exc, ast.Call) and isinstance(exc.func, ast.Name) and exc.func.id == "SystemExit":
            if exc.args and self._is_definitely_str(exc.args[0]):
                self.hits.append((node.lineno, "raise SystemExit(<字符串>) ⇒ 退出码 1"))
        self.generic_visit(node)

    def visit_Expr(self, node):
        v = node.value
        if (isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute)
                and v.func.attr == "exit" and isinstance(v.func.value, ast.Name)
                and v.func.value.id == "sys"):
            if v.args and self._is_definitely_str(v.args[0]):
                self.hits.append((node.lineno, "sys.exit(<字符串>) ⇒ 退出码 1"))
        self.generic_visit(node)


def check_exit_code_contract(here: Path, only=None):
    """规则 18：`raise SystemExit("msg")` / `sys.exit("msg")` ⇒ 退出码是 1。

    为什么当缺陷：项目里 `run.py` 用子进程退出码分「正常 / 校验失败 / 崩溃」三档，
    契约是 `rc >= 2` = 失败。但 `SystemExit("msg")` 出来是 **1** ⇒ 校验失败被当正常。
    已实测：tools/asset/manifest.py 全部校验类失败都走这条 ⇒ deliver 报成功而 asset.json 没写（R38-F33）。

    **只抓「被当子进程调用的脚本」**：独立 CLI（人直接跑、只看 0/非 0）不是缺陷。
    判据 = 该脚本出现在 run.py 的子进程调用点里（`subprocess.run([... "<name>.py" ...])`），
    而**不是**「run.py 源码里出现过这个文件名」—— 后者会把 run.py 自己也算进去。

    排除 run.py 自身：它是调用方，不是被调用方；它的 SystemExit 是顶层入口语义。
    """
    import ast as _ast

    called = _scripts_called_by_run_py(here)
    hits = []
    # 台账登记的是**相对路径**（"tools/asset/manifest.py"）。分层后脚本都在族目录里，
    # 而 _scan 默认只看根级 → 规则扫不到任何被调用脚本（恒真空转）。
    # 这里改成**按台账清单逐个看**：清单就是「被 run.py 子进程调用的脚本」的唯一真源。
    if only:
        names = {n if str(n).endswith(".py") else str(n) + ".py" for n in only}
        bare = {n for n in names if "/" not in n}
        stems = {Path(n).stem for n in names}
        rels = [r for r in sorted(called)
                if r in names or Path(r).name in names or Path(r).name in bare
                or Path(r).stem in stems]
    else:
        rels = sorted(called)
    for rel in rels:
        p = here / rel
        if not p.is_file():
            continue
        if p.name in ("toollint.py", "toollint_rules.py", "run.py"):
            continue
        try:
            src = p.read_text(encoding="utf-8", errors="replace")   # 非 UTF-8 文件不许把闸门打死（rc=2=没判）
            if "exit" not in src.lower():      # 便宜的文本预筛：没有 exit 字样就不用解析
                continue
            tree = _tree_of(p)
            if tree is None:      # 语法错/读不了：本判据判不了这个文件，跳过而不是崩
                continue
        except (OSError, SyntaxError):
            continue
        vis = _SystemExitStrVisitor()
        vis.visit(tree)
        for ln, what in vis.hits:
            hits.append((rel, ln, what))
    return sorted(hits)


def _scripts_called_by_run_py(here: Path) -> set:
    """run.py 里**以子进程方式**调用的脚本名集合。

    真源 = `rigcheck_tools.TOOLS` 的 `file` 字段（run.py 的 `run_py()` / `run_blender()`
    都经 `_script(name)` 从该表取名）。不要 grep 源码字面量——
    run.py 早已把 `[sys.executable, str(HERE / "x.py")]` 样板收进 `run_py()`，
    源码里根本没有 `"tools/asset/manifest.py"` 这样的字面量（R15-F1 那次收编的后果）。
    """
    try:
        import rigcheck_tools
        return {m["file"] for m in rigcheck_tools.TOOLS.values() if m.get("file")}
    except Exception:
        return set()


# ────────────────────────────────────────────────────────────────────
# 规则 19：脚本式测试的退出码契约（__main__ 不 sys.exit ⇒ rc 恒 0）
# ────────────────────────────────────────────────────────────────────
# 缺陷来源：R38-F63 / R38-F65。
# `test_variant_scan` / `test_stage_strategies` / `test_anim_side` / `test_layout_names`
# 的 __main__ 块只调 run(...) 不接返回值、不 sys.exit ⇒ 判定失败也退 0
# ⇒ run.py selftest 只看 rc ⇒ 对「判据漂移」零判别力，还印「✓ 通过」。
#
# 口径：只抓 **test_*.py**。判据 = 文件里有 `if __name__ == "__main__":` 块，
# 且该块（及其调用的 main/run）**没有** sys.exit / raise SystemExit。

def check_test_exit_code(here: Path, only=None):
    """规则 19：test_*.py 的 __main__ 必须把失败码传出去。

    为什么当缺陷：selftest 是本仓唯一的「判据回归」闸门，它只认子进程 rc。
    丢返回值 ⇒ 测试红了但闸门绿 ⇒ 判据漂移无人知道（R38-F63 实测：真实 rc 全 0，
    同一屏里印着 3/12、9/13 的失败读数）。

    **豁免**：
    - `unittest.main()` —— unittest 自己会 `sys.exit(not wasSuccessful())`，退出码是对的；
    - 无 __main__ 块的纯模块式测试（被别的测试 import 调用）。

    口径：只抓「__main__ 块里既没有 sys.exit / raise SystemExit，也没有 unittest.main()」的。
    """
    hits = []
    for p in _scan(here, "test_*.py", only):
        try:
            src = p.read_text(encoding="utf-8", errors="replace")   # 非 UTF-8 文件不许把闸门打死（rc=2=没判）
            tree = _tree_of(p)
            if tree is None:      # 语法错/读不了：本判据判不了这个文件，跳过而不是崩
                continue
        except (OSError, SyntaxError):
            continue
        main_block = None
        for node in tree.body:
            if (isinstance(node, ast.If) and isinstance(node.test, ast.Compare)):
                src_txt = ast.dump(node.test)
                if "__main__" in src_txt and "__name__" in src_txt:
                    main_block = node
                    break
        if main_block is None:
            continue
        has_exit = False
        for sub in fastast.walk(main_block):
            if isinstance(sub, ast.Call):
                f = sub.func
                if isinstance(f, ast.Name) and f.id == "exit":
                    has_exit = True
                    break
                if (isinstance(f, ast.Attribute) and f.attr == "exit"
                        and isinstance(f.value, ast.Name) and f.value.id == "sys"):
                    has_exit = True
                    break
                # unittest.main() 自己管退出码（会 sys.exit(not wasSuccessful())）
                if isinstance(f, ast.Attribute) and f.attr == "main" \
                        and isinstance(f.value, ast.Name) and f.value.id == "unittest":
                    has_exit = True
                    break
                # 调 main()：只有**本文件的 main 自己带退出码**才放行（第一版无条件放行 ⇒
                # `if __name__ == "__main__": main()` 这种最该抓的形态反而漏了；实测本仓
                # 24 个 test 全是 sys.exit(main()) / raise SystemExit(main())/unittest.main()）。
                if isinstance(f, ast.Name) and f.id == "main" and _func_exits(tree, "main"):
                    has_exit = True
                    break
            if isinstance(sub, ast.Raise):
                has_exit = True
                break
        # 2026-12-09 实测（_tmp 探针：assert 反掉后真实 rc=1）：
        # `if __name__ == "__main__": test_a(); test_b()` 这种「直接调 test_*」的块，
        # 函数体内有未被 except 吞掉的 assert/raise 时失败会抛未捕获异常 ⇒ 子进程 rc≠0，
        # selftest 能判 ✗。原口径把这类也算红，属**判据过严**，订正为豁免。
        if not has_exit and _test_calls_exit(tree, main_block):
            has_exit = True
        if not has_exit:
            hits.append((_rel(here, p), main_block.lineno, "__main__ 块没有 sys.exit / raise SystemExit ⇒ 失败也退 0"))
    return sorted(hits)


def _test_calls_exit(tree, main_block) -> bool:
    """`__main__` 块直接调本文件 test_* 函数，且函数体有「不会被 except 吞」的 assert/raise。

    保守点：
    - `__main__` 块里只要有 try（不论 handler 写什么），一律不豁免——怕失败被吞成 0；
    - 函数体内的 assert/raise 若在某个 try 里，且该 try 的任一 handler 不含 raise，判为可被吞。
    """
    for sub in fastast.walk(main_block):
        if isinstance(sub, ast.Try):
            return False
    # 泛化：__main__ 里直接调用的**本文件函数**都算（不止 test_* —— test_shell_key.py 是 main()）。
    # 循环形态（`for k,v in fns: v()`，函数由 globals() 过滤 test_ 前缀得来）单独认：
    # 块里出现 globals() 且伴随 "test_" 字面量 ⇒ 等价于直接调用本文件 test_*。
    for sub in fastast.walk(main_block):
        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) and sub.func.id == "globals":
            if any(isinstance(x, ast.Constant) and isinstance(x.value, str) and "test_" in x.value
                   for x in fastast.walk(main_block)):
                return True
    called = {sub.func.id for sub in fastast.walk(main_block)
              if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name)}
    # 2026-12-20：`for c in CASES: c()` 的测试聚合写法（uv/texgen 的 test_*.py 实测 10 件）。
    # 循环变量本身不是函数名，旧口径只看 `called` 会漏掉 CASE 列表里的 test_*；
    # 只要列表字面量可静态解析（模块级 Assign 或内联 List/Tuple），元素函数有未吞 assert/raise
    # 即与直接调用等价 ⇒ 豁免。无法解析（运行时生成/被 try 包住）仍保守不放行。
    def _case_funcs(scope_nodes, assign_body):
        out = set()
        lists = {}
        for st in list(tree.body) + list(assign_body):
            if (isinstance(st, ast.Assign)
                    and isinstance(st.value, (ast.List, ast.Tuple))
                    and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name)):
                lists[st.targets[0].id] = st.value.elts
        for scope in scope_nodes:
            for sub in fastast.walk(scope):
                if not isinstance(sub, ast.For):
                    continue
                it = sub.iter
                elems = it.elts if isinstance(it, (ast.List, ast.Tuple)) else None
                if elems is None and isinstance(it, ast.Name):
                    elems = lists.get(it.id)
                if elems:
                    out.update(e.id for e in elems if isinstance(e, ast.Name))
        return out

    main_body = main_block.body if isinstance(main_block, ast.If) else []
    called.update(_case_funcs([main_block], main_body))
    # `if __name__ == "__main__": main()` 且 main() 内部再 `for fn in fns: fn()`（实测
    # test_uv_semantic_policy）：把 main 函数体也当作用例聚合作用域解析一层。
    # 2026-12-20：`main()` 里逐个调 `t_*()` 的常见写法（uv 新增 4 件）同样要把 main
    # 可达的本文件函数并进 called；否则只看到 main 本身没 assert 而误报。
    local_funcs = {st.name: st for st in tree.body if isinstance(st, ast.FunctionDef)}
    frontier = set(called)
    seen_calls = set()
    while frontier:
        fn_name = frontier.pop()
        if fn_name in seen_calls:
            continue
        seen_calls.add(fn_name)
        called.add(fn_name)
        st = local_funcs.get(fn_name)
        if st is None:
            continue
        called.update(_case_funcs([st], st.body))
        for sub in fastast.walk(st):
            if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name):
                if sub.func.id in local_funcs and sub.func.id not in called:
                    frontier.add(sub.func.id)
                else:
                    called.add(sub.func.id)
            # 保持循环变量形态已进 called
    if not called:
        return False
    parents = {id(c): n for n in fastast.walk(tree) for c in ast.iter_child_nodes(n)}

    def swallowed(node) -> bool:
        p = parents.get(id(node))
        while p is not None:
            if isinstance(p, ast.Try):
                for h in p.handlers:
                    if not any(isinstance(x, ast.Raise) for x in fastast.walk(h)):
                        return True
            p = parents.get(id(p))
        return False

    for node in tree.body:
        if not isinstance(node, ast.FunctionDef) or node.name not in called:
            continue
        for sub in fastast.walk(node):
            if isinstance(sub, (ast.Assert, ast.Raise)) and not swallowed(sub):
                return True
    return False


def _func_exits(tree, name: str) -> bool:
    """模块内 `def <name>(...)` 的函数体里是否有 sys.exit / raise SystemExit / unittest.main。

    （只做一层：main 里直接写退出；再深一层的转交按「没有退出码」处理，宁可报红——
    报红的代价是看一眼加个 sys.exit，漏报的代价是判据漂移永远绿。）"""
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef) or node.name != name:
            continue
        for sub in fastast.walk(node):
            if isinstance(sub, ast.Raise) and isinstance(sub.exc, ast.Call) \
                    and isinstance(sub.exc.func, ast.Name) and sub.exc.func.id == "SystemExit":
                return True
            if isinstance(sub, ast.Call):
                f = sub.func
                if isinstance(f, ast.Name) and f.id in ("exit", "main"):
                    return True
                if isinstance(f, ast.Attribute) and f.attr == "exit" \
                        and isinstance(f.value, ast.Name) and f.value.id == "sys":
                    return True
                if isinstance(f, ast.Attribute) and f.attr == "main" \
                        and isinstance(f.value, ast.Name) and f.value.id == "unittest":
                    return True
    return False


# ────────────────────────────────────────────────────────────────────
# 规则 20：死兜底（a[0] or b[0] / .get(k, {}) 后直接下标）
# ────────────────────────────────────────────────────────────────────
# 缺陷来源：R38-F71（`seamy[0] or cand[0]` —— seamy[0] 先抛 IndexError，兜底永不求值）
#          R38-F72（`.get(k, {})` 只保护键缺失，不保护键值为 None）
#
# 口径：只抓**确定会抛**的形态：
#   (a) `X[0] or Y[0]` —— 两侧都是「取首个」，X[0] 先抛 IndexError 时 Y[0] 的兜底形同虚设
#   (b) `X.get(k, {}).get(...)` —— 默认值是 dict，但实际值可能是 None ⇒ AttributeError
#
# 两类**假阳性**（第一版误伤，写在这里防下次又收宽）：
#   · `x[0] or 1.0` —— 数值零兜底（如 part_peek 的 `(axes_ext[up][0] or 1.0)` 防除零），
#     不是「列表取首个」，右边是数值常量 ⇒ 不抓；
#   · `qs.get(k, ["index"])[0] or "index"` —— `.get` 默认列表保证非空，`[0]` 不会 IndexError，
#     `"" or "index"` 是空串兜底（viewer_serve 的 `?view=` 解析）⇒ 不抓。
# 故 (a) 只在**两侧都是 0 下标**时成立。

def check_dead_fallback(here: Path, only=None):
    """规则 20：抓「兜底写法实际兜不住」的两种形态。

    (a) `seq[0] or fallback` —— seq 为空时 seq[0] 抛 IndexError，or 的右半永不求值。
        实测：viewer_a11y_check.py:93 `data = (seamy[0] or cand[0])["file"]` ⇒ IndexError 崩溃。
    (b) `d.get(k, {}).get(x)` —— 默认 {} 只在**键缺失**时生效；键存在但值为 None 时
        `.get` 返回 None → 再 `.get` 抛 AttributeError。
        实测：variant_redesign_check.py:105 `result.get("B_matrix", {}).get("matrixExists")`。
    """
    hits = []
    for p in _scan(here, "*.py", only):
        try:
            src = p.read_text(encoding="utf-8", errors="replace")   # 非 UTF-8 文件不许把闸门打死（rc=2=没判）
            tree = _tree_of(p)
            if tree is None:      # 语法错/读不了：本判据判不了这个文件，跳过而不是崩
                continue
        except (OSError, SyntaxError):
            continue
        for node in fastast.walk(tree):
            # (a) BoolOp(op=Or) 且**两侧都是** Subscript(常数 0)（「取首个 or 取首个」才叫死兜底）
            if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
                def _is_idx0(n):
                    return (isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Constant)
                            and n.slice.value == 0)
                for left, right in zip(node.values, node.values[1:]):
                    if _is_idx0(left) and _is_idx0(right):
                        hits.append((_rel(here, p), node.lineno,
                                     "死兜底：seq[0] or cand[0] —— 左空时先抛 IndexError，右半永不求值"))
                        break
            # (b) Call(func=Attribute(attr='get'), args=[..., Constant({})]) 的结果再接 .get
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get":
                if len(node.args) >= 2 and isinstance(node.args[1], ast.Dict) and not node.args[1].keys:
                    par = node
                    # 往上找一层：是不是 .get(...).get(...) 链
                    for parent in fastast.walk(tree):
                        if not isinstance(parent, ast.Attribute):
                            continue
                        if parent.value is not node and parent.value is not par:
                            continue
                        if parent.attr != "get":
                            continue
                        # 只在「这个 .get 的结果直接被另一个 .get 调用」时算
                        gparent = None
                        for gp in fastast.walk(tree):
                            # 链的形状：innerCall → Attribute(attr=get, value=innerCall) → Call(func=该 Attribute)
                            if isinstance(gp, ast.Call) and isinstance(gp.func, ast.Attribute) \
                                    and gp.func is parent:
                                gparent = gp
                                break
                        if gparent is not None:
                            hits.append((_rel(here, p), node.lineno,
                                         "空值不设防：d.get(k, {}).get(x) —— 默认 {} 只管键缺失，值为 None 时 AttributeError"))
                            break
    return sorted(hits)


# ────────────────────────────────────────────────────────────────────
# 规则 21：几何算式（多边形面积必须用三角扇）
# ────────────────────────────────────────────────────────────────────
# 缺陷来源：R38-F76。head_split_scan 的面积公式对**全部顶点对**求和
# ⇒ 含 n>3 顶点的面面积系统性虚高（quad 1.5×、五边形 2.17×）。
#
# 口径：抓「对顶点列表做双重循环 + 每对算一个叉积面积」的形态。
# 这是形状判据，不是数值判据 —— 只能抓明显的那一类。

def _numpy_cross_refs(tree):
    """本模块里**能证明**指向 numpy.cross 的引用。

    返回 `(attr_owners, bare_names)`：
      · `attr_owners` —— 可当 numpy 模块用的标识符（`import numpy` / `import numpy as np`）
      · `bare_names`  —— `from numpy import cross [as c]` 引进来的裸名

    为什么只认能证明来源的形态：本仓 `eyediag_core.py:126` 就有裸调
    `cross(lo[-2], lo[-1], p)`，那是**自定义的 3 参叉积判定**，不是 numpy。
    把「所有叫 cross 的函数」都当 NumPy cross 是误报机器——补漏不能靠放宽到误报。
    """
    attr_owners, bare = set(), set()
    for n in fastast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.name == "numpy":
                    attr_owners.add(a.asname or "numpy")
        elif isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0] == "numpy":
            for a in n.names:
                if a.name == "cross":
                    bare.add(a.asname or "cross")
    return attr_owners, bare


def check_polygon_area_fan(here: Path, only=None):
    """规则 21：多边形面积必须用三角扇（相邻顶点对），不许对全部顶点对求和。

    为什么当缺陷：面积 = Σ 相邻对的三角形面积。对全部 C(n-1,2) 个顶点对求和会把
    对角线项也计入 ⇒ 三角形正确、四边形 1.5×、五边形 2.17×（实测）。
    占比类读数（碎壳判据 frag_share）因此失真，且各壳虚高倍数不同 ⇒ 不是等比缩放。

    识别形态：**嵌套双 for**，外层 `range(len(<list>))`、内层 `range(i + 1, len(<list>))`，
    内层体里有 `cross(...)` ⇒ 这是「全部顶点对」的标准写法。
    三角扇写法内层是 `range(i + 1, len(pts) - 1)` 或体里用 `pts[i + 1]`。

    豁免：内层循环体里出现 `pts[i + 1]` 形（相邻对）⇒ 三角扇，不算。
    """
    hits = []
    for p in _scan(here, "*.py", only):
        try:
            src = p.read_text(encoding="utf-8", errors="replace")   # 非 UTF-8 文件不许把闸门打死（rc=2=没判）
            tree = _tree_of(p)
            if tree is None:      # 语法错/读不了：本判据判不了这个文件，跳过而不是崩
                continue
        except (OSError, SyntaxError):
            continue
        for node in fastast.walk(tree):
            if not isinstance(node, ast.For):
                continue
            body = node.body
            if len(body) != 1 or not isinstance(body[0], ast.For):
                continue
            inner = body[0]
            # 内层迭代形如 range(i + 1, len(x)) —— 「全部顶点对」的关键标志
            it = inner.iter
            if not (isinstance(it, ast.Call) and isinstance(it.func, ast.Name) and it.func.id == "range"):
                continue
            if len(it.args) != 2:
                continue
            lo = it.args[0]
            if not (isinstance(lo, ast.BinOp) and isinstance(lo.op, ast.Add)
                    and isinstance(lo.left, ast.Name) and lo.left.id == "i"
                    and isinstance(lo.right, ast.Constant) and lo.right.value == 1):
                continue
            # 外层迭代形如 range(len(x))
            outer_it = node.iter
            if not (isinstance(outer_it, ast.Call) and isinstance(outer_it.func, ast.Name)
                    and outer_it.func.id == "range" and len(outer_it.args) == 1):
                continue
            # 内层循环体里有 numpy 叉积（2026-12-13：补裸调用与别名；只认能证明是 numpy 的形态）
            np_owners, np_bare = _numpy_cross_refs(tree)

            def _is_np_cross(s):
                if not isinstance(s, ast.Call):
                    return False
                f = s.func
                if isinstance(f, ast.Attribute) and f.attr == "cross":
                    # `np.cross` / `numpy.cross`：属性宿主必须是本模块 import 过的 numpy 名
                    return isinstance(f.value, ast.Name) and f.value.id in np_owners
                if isinstance(f, ast.Name):
                    # `cross(...)`：只有在 `from numpy import cross` 成立的模块里才算
                    return f.id in np_bare
                return False

            has_cross = any(_is_np_cross(s) for s in fastast.walk(inner))
            if not has_cross:
                continue
            # 三角扇写法：内层体里用 pts[i + 1]（相邻对）
            has_adjacent = any(
                isinstance(s, ast.Subscript) and isinstance(s.slice, ast.BinOp)
                and isinstance(s.slice.op, ast.Add)
                and isinstance(s.slice.left, ast.Name) and s.slice.left.id == "i"
                and isinstance(s.slice.right, ast.Constant) and s.slice.right.value == 1
                for s in fastast.walk(inner))
            if has_adjacent:
                continue
            hits.append((_rel(here, p), node.lineno,
                         "多边形面积疑为「全部顶点对求和」——应只累加相邻对 (i, i+1)"))
    return sorted(hits)


# ────────────────────────────────────────────────────────────────────
# 规则 22：原子写的临时文件后缀（并发写盘撞车）
# ────────────────────────────────────────────────────────────────────
# 缺陷来源：R38-F1。rigcheck_util.write_json 的临时文件后缀是**固定** ".tmp"
# ⇒ 两个进程同时写同一路径时用同一个临时名 ⇒ 互踩（Windows 上还可能 PermissionError）。
#
# 口径：抓「临时名是定值字符串（拼接出来的字面量）」且**不含** pid/uuid/tempfile 的形态。

def check_atomic_tmp_unique(here: Path, only=None):
    """规则 22：原子写的临时文件名必须唯一（含 pid / uuid / tempfile）。

    为什么当缺陷：固定 ".tmp" 后缀 ⇒ 并发写同一目标时两个进程抢同一个临时文件
    ⇒ 一个写坏、另一个 rename 失败（Windows 上 PermissionError）。
    实测：并发跑同一路径写读数 → 397 次 PermissionError。

    识别形态（按原子写的**真实 idiom**，不按 open）：给变量赋一个含 ".tmp" 的定值路径，
    之后该变量被喂给 `os.replace(...)` / `Path.replace(...)` —— 这就是「先写临时再改名」。
    `rigcheck_util.write_json` 走的是 `tmp = p + ".tmp"` → `_dump(tmp)` → `os.replace(tmp, p)`，
    中间那层 `_dump` 是嵌套函数，所以只盯 `open()` 会漏（本条原来就是这么漏的）。
    """
    hits = []
    for p in _scan(here, "*.py", only):
        try:
            src = p.read_text(encoding="utf-8", errors="replace")   # 非 UTF-8 文件不许把闸门打死（rc=2=没判）
            tree = _tree_of(p)
            if tree is None:      # 语法错/读不了：本判据判不了这个文件，跳过而不是崩
                continue
        except (OSError, SyntaxError):
            continue
        for node in fastast.walk(tree):
            if not isinstance(node, ast.Assign) or len(node.targets) != 1:
                continue
            tgt = node.targets[0]
            if not isinstance(tgt, ast.Name):
                continue
            val = node.value
            has_tmp_lit = any(
                isinstance(s, ast.Constant) and isinstance(s.value, str) and s.value.endswith(".tmp")
                for s in fastast.walk(val))
            if not has_tmp_lit:
                continue
            uniq = any(
                # `os.getpid()` 是 Call(func=Attribute(attr="getpid"))——第一版只认 attr=="pid"，
                # 把 run.py:307 / genintake.py:188,388 的正确写法（`.tmp{os.getpid()}`）误报成缺陷。
                (isinstance(s, ast.Attribute) and s.attr in ("pid", "getpid", "uuid1", "uuid4", "mkstemp"))
                or (isinstance(s, ast.Name) and s.id in ("getpid", "uuid1", "uuid4", "mkstemp",
                                                         "NamedTemporaryFile", "time_ns", "monotonic_ns"))
                for s in fastast.walk(val))
            if uniq:
                continue
            # 该变量被喂给 os.replace / .replace(...) 吗？——「写临时再改名」的铁证
            used_by_replace = False
            for s in fastast.walk(tree):
                if not (isinstance(s, ast.Call) and s.args):
                    continue
                f = s.func
                is_replace = (
                    (isinstance(f, ast.Attribute) and f.attr == "replace"
                     and isinstance(f.value, ast.Name) and f.value.id == "os")
                    or (isinstance(f, ast.Attribute) and f.attr == "replace"
                        and not isinstance(f.value, ast.Name))
                )
                if not is_replace:
                    continue
                a0 = s.args[0]
                if isinstance(a0, ast.Name) and a0.id == tgt.id:
                    used_by_replace = True
                    break
            if used_by_replace:
                hits.append((_rel(here, p), node.lineno,
                             f"原子写临时名 '{tgt.id}' 是定值 —— 并发写同一目标会互踩（应含 pid/uuid）"))
    return sorted(hits)


# ────────────────────────────────────────────────────────────────────
# 规则 23：asset.json 的交付指针必须是「仓根相对」形态
# ────────────────────────────────────────────────────────────────────
# 缺陷来源：R38-F79（碧蓝航线-独角兽 的 files.blend/glb 被服装层化迁移剥掉了资产前缀，
# 写成资产目录相对 `幸福乐章/绑定成品/x.glb`）。
#
# 为什么当缺陷：全库写侧（manifest._norm / deliver_layout / normalize_asset_paths）
# 与其余 7/8 资产全是**仓根相对**（docs/714:128）；资产目录相对是第三种形态，
# 而 `status_scan._resolve_ptr` 的「绝对 / 树根相对 / 资产目录相对」三态容错
# 会把它照单全收 ⇒ status 全绿、无人知道。隐患：解析顺序先 root/raw 再 d/raw，
# 仓根哪天出现同名顶层目录（如 `幸福乐章/`）指针就静默指向别的文件。
#
# 口径：只抓「仓根解析不中、资产目录解析中」的相对指针（= 能解析但形态不对）。
# 两条绝对不碰：① 绝对路径（仓外件按语义仍存绝对，归 relocate_paths 管）；
#              ② 哪都不存在的（那是 DELIVERABLE_MISSING，status 已报红，别双报）。

def check_asset_ptr_canonical(root: Path):
    """规则 23：`files.*` 的相对路径必须能按**账本所在仓的仓根**解析（docs/714 路径口径）。

    2026-12-03 账本搬家：权威账本在成品区（rigcheck-dist），它的 `files.*` 是 **dist 根相对**
    （pack_stage 按 dist 根读）。所以判据基准 = 账本的上一级目录（`aj.parent.parent`），
    主仓账本仍按主仓根判，两种住法同一口径；跨仓根的枚举走 asset_dir_candidates。
    """
    keys = ("blend", "glb", "vrm", "gen_fbx", "gen_obj")
    hits = []
    seen = set()
    bases = [root] + [b for b in asset_dir_candidates(root) if b != root]
    for base in bases:
        for aj in sorted(base.glob("*/asset.json")):
            if str(aj.resolve()) in seen:
                continue
            seen.add(str(aj.resolve()))
            adir = aj.parent
            canon = aj.parent.parent   # 账本自己住的仓根：主仓 or dist
            try:
                data = read_json(aj)
            except (OSError, ValueError):
                continue
            blocks = [("files", data.get("files") or {})]
            for name, b in ((data.get("files") or {}).get("outfits") or {}).items():
                if isinstance(b, dict):
                    blocks.append((f"files.outfits.{name}", b))
            for label, block in blocks:
                for k in keys:
                    v = block.get(k)
                    if not isinstance(v, str) or not v or os.path.isabs(v):
                        continue
                    if (canon / v).is_file():
                        continue
                    if (adir / v).is_file():
                        rel = f"{adir.name}/asset.json" if base == root else \
                            f"{base.name}/{adir.name}/asset.json"
                        hits.append((rel, f"{label}.{k}", v))
    return sorted(hits)


def check_silent_broad_except(here: Path, only=None):
    """规则 24（R43-F5）：静默吞未知异常只罚增量。

    `except Exception/BaseException`（或裸 `except:`）后函数体**只有 pass/continue**
    （允许前置字符串文档）＝把未知异常降级成「看起来正常」，正是本项目「假读数 / 静默 skip」
    事故的温床（`REFUSED_EMPTY_DEFORM`、status 的 `SCAN_ERROR` 都是事后专门打补丁才暴露）。
    这里**不判「该不该 catch」**（没有类型信息），只把**新出现的静默吞**拦下来：存量按文件
    计数冻结在 `toollint_rules_baseline.STOCK["silent-broad-except"]`，同一文件变多即红；
    实际变少 ⇒ 提示下调名单（只减不增）。
    """
    import ast
    hits = []
    for p in _scan(here, "*.py", only):
        try:
            tree = fastast.parse(p.read_text(encoding="utf-8", errors="ignore"))
        except SyntaxError:
            continue
        for node in fastast.walk(tree):
            if not isinstance(node, ast.ExceptHandler):
                continue
            ty = node.type
            broad = (ty is None
                     or (isinstance(ty, ast.Name) and ty.id in ("Exception", "BaseException"))
                     or (isinstance(ty, ast.Tuple) and any(
                         isinstance(e, ast.Name) and e.id in ("Exception", "BaseException")
                         for e in ty.elts)))
            if not broad:
                continue
            # 去掉前置字符串文档后，剩余动作是否全是 pass/continue
            acts = [b for b in node.body
                    if not (isinstance(b, ast.Expr)
                            and isinstance(getattr(b, "value", None), ast.Constant)
                            and isinstance(b.value.value, str))]
            if acts and all(isinstance(b, (ast.Pass, ast.Continue)) for b in acts):
                hits.append((_rel(here, p), node.lineno, "except Exception 后仅 pass/continue（静默吞未知异常）"))
    return hits


# ---------------------------------------------------------------- 规则 25（P2）
# 「该派生的」与「该冻结的」分开（docs/773 轴 2：498 处硬编码里两类混在一起）
NAME_LINT_SKIP = {"readout_fp_baseline.py",    # 冻结基线：它就是「某时刻的名字快照」，本意如此
                  "reports_root_baseline.py",  # 同上（账仓根冻结名单）
                  "name_lint_baseline.py"}     # 规则 25 自己的冻结清单（按字面量，docs/1017 §七）
# 帮助/说明文案：这类字面量是写给人看的例子（`--outfit` 的 help 里举「私服/校服」），
# 不参与判定，也不算数据耦合——判它们只会逼人把说明改成空洞的话。
PROSE_KWARGS = {"help", "description", "epilog", "metavar", "usage", "title", "caption"}
ESC = "name-ok"                                # 行内豁免：# name-ok: 理由


WORKDIR_NAMES = {"work", ".work", "worktree", ".workbuddy"}


def asset_names(here: Path):
    """从 `status.json` 派生「不许写死」的名字表：资产目录 / 资产短名 / asset_id / 服装名。

    判据只许来自数据（docs/773 不变量 1「改名可跑」）：官方设定集推翻名字时只改数据，
    脚本里的字面量就该跟着失效——而不是靠人记得去搜一遍。
    `默认` 剔除（它由 `derived:default` 合成，不是真名）；短名取目录最后一段（`千恋万花-丛雨` → `丛雨`）。
    """
    import json
    sj = here / "reports" / "status.json"
    try:
        doc = read_json(sj)
    except (OSError, ValueError):
        return set()
    names = set()

    def _add(v):
        if isinstance(v, str) and len(v) >= 2 and v != "默认":
            names.add(v)

    for a in doc.get("assets") or []:
        if not isinstance(a, dict):
            continue
        d = a.get("dir")
        # 工作区不是资产：`work/` 里放了 .blend 就会被 _is_asset_dir 认成资产目录，
        # 于是「work」进了名字表，所有 `.work`/`.workbuddy`/`worktree` 字面量都被判成写死资产名
        # （实测 43 处假红，2026-12-06）。asset_id 为 "-" = 没有 asset.json，也一并不算。
        if isinstance(d, str) and d.strip().lower() in WORKDIR_NAMES:
            continue
        if (a.get("asset_id") or "-") in ("-", ""):
            continue
        _add(d)
        if isinstance(d, str) and "-" in d:
            _add(d.rsplit("-", 1)[-1])
        _add(a.get("asset_id"))
        _add(a.get("primary_outfit"))
        outs = a.get("outfits")
        if isinstance(outs, dict):
            for k in outs:
                _add(k)
        elif isinstance(outs, list):
            for o in outs:
                _add(o.get("name") if isinstance(o, dict) else o)
    return names


def _code_literals(tree):
    """(行号, 字面量) —— 去掉文档字符串与帮助文案。"""
    import ast
    skip = set()
    for n in fastast.walk(tree):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            b = getattr(n, "body", None) or []
            if b and isinstance(b[0], ast.Expr) and isinstance(getattr(b[0], "value", None), ast.Constant) \
                    and isinstance(b[0].value.value, str):
                skip.add(id(b[0].value))
        if isinstance(n, ast.Call):
            for kw in n.keywords:
                if kw.arg in PROSE_KWARGS and isinstance(kw.value, ast.Constant) \
                        and isinstance(kw.value.value, str):
                    skip.add(id(kw.value))
    return [(n.lineno, n.value) for n in fastast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in skip]


def check_hardcoded_asset_name(here: Path, only=None):
    """规则 25：工具脚本的**代码字面量**里不许出现资产名/服装名（该从 status 派生）。

    实测（2026-12-05）：77 处 / 26 文件，几乎全是「默认值/示例路径绑死某件资产」——
    `tripo_anim_apply` 里 11 行资产名、`joints_symcheck` 里 5 条写死的 `.work/.../joints.json`。
    这类东西的坏处不是丑：资产改名/加服装时它们**静默失效**（跑起来没报错，只是不再覆盖新资产），
    正是 docs/772 那次改名要人工搜一遍的根因。

    只罚增量：存量按文件计数冻结在 `toollint_rules_baseline.STOCK["hardcoded-asset-name"]`。
    豁免三类：`test_*.py`（夹具就得写真名）、`NAME_LINT_SKIP`（冻结基线）、行尾 `# name-ok: 理由`。
    """
    import ast
    names = asset_names(here)
    if not names:
        return []                        # 没有账仓快照：判据无从谈起，跳过（不误红）
    ordered = sorted(names, key=len, reverse=True)
    hits = []
    for p in _scan(here, "*.py", only):
        if p.name.startswith("test_") or p.name in NAME_LINT_SKIP or p.name == "toollint_rules.py":
            continue
        try:
            src = p.read_text(encoding="utf-8", errors="ignore")
            tree = _tree_of(p)
            if tree is None:      # 语法错/读不了：本判据判不了这个文件，跳过而不是崩
                continue
        except SyntaxError:
            continue
        lines = src.splitlines()
        for no, val in _code_literals(tree):
            hit = next((n for n in ordered if n in val), None)
            if hit is None:
                continue
            line = lines[no - 1] if 0 <= no - 1 < len(lines) else ""
            if ESC in line:
                continue
            hits.append((_rel(here, p), no, hit, val))
    return sorted(hits)


def name_lint_verdict(hits, frozen):
    """按**字面量计数**冻结，不按「每文件 N 处」（docs/1017 §七）。

    为什么不能按每文件总数：名字表从 `status.json` 派生，数据一改名/加服装，存量代码里
    的旧字面量会突然多匹配一个名字（实测：`obj_facing.py` 里那条「和服 指反」的历史注记，
    数据加了「和服」就让它从 1 处变 2 处）——按总数冻结就会对着一行没动过的代码报红。
    这是「判据随数据变」的假红，比漏报更伤信任：人会直接把规则加白。

    口径：`{文件: {字面量: 允许次数}}`。原样保留即不红；多出来的那处、改过的字面量、
    新写的一条都算新增；少了的进 `gone`（提示收紧名单）。
    返回 (新增[(file, line, literal)], 已消失[(file, literal)])。
    """
    allow = frozen or {}
    used = {}
    new = []
    for f, no, _name, lit in hits:
        cap_map = allow.get(f) or {}          # 显式兜底：allow 里存了 None 也不炸
        cap = cap_map.get(lit, 0)
        n = used.get((f, lit), 0)
        if n < cap:
            used[(f, lit)] = n + 1
            continue
        new.append((f, no, lit))
    got = {}
    for f, no, _name, lit in hits:
        got[(f, lit)] = got.get((f, lit), 0) + 1
    gone = [(f, lit) for f, lits in allow.items() for lit, cap in lits.items()
            if got.get((f, lit), 0) < cap]
    return new, sorted(gone)


# ---------------------------------------------------------------- 规则 26（P1）
# 本仓模块的 import 位置（第 31–32 批共 91 个文件踩过三种变体）
LOCAL_MODS = {"riglib", "rigcheck_util", "testkit", "core", "pose_sweep", "pose_util"}


def local_mods(here: Path) -> set:
    """仓内模块名 = 硬编码名单 ∪ 根目录实际的 *.py 文件名（不含下划线开头的内部件也能抓）。

    2026-12-12：硬编码名单漏了 `limits`（仓里真有 limits.py，十几个 Blender 脚本 `import limits`）——
    结果规则对它们完全失明，`mesh_health.py` / `part_join.py` 在 pre-commit 冒烟里
    `ModuleNotFoundError: No module named 'limits'` 才暴露。名单必须从盘上取，不能靠人记。
    """
    names = set(LOCAL_MODS)
    # 2026-12-20：族/分层后不只根级模块可 import；从规范脚本清单取 stem（temp 仓无布局时
    # registry.script_paths 仍包含根级 *.py，旧测试不破）。
    try:
        import registry
        cand = list(registry.script_paths(here)) if here.is_dir() else []
    except Exception:  # noqa: BLE001
        cand = sorted(here.glob("*.py")) if here.is_dir() else []
    for f in cand:
        if f.stem not in ("setup", "conftest"):
            names.add(f.stem)
    return names


def check_import_order(here: Path, only=None):
    """规则 26：仓内模块的 import 必须在路径自举之后，且模块 docstring 必须最前。

    三种变体都在这个仓里真实发生过，且 `testrun` 全是绿的（它 import 文件、不跑 CLI）：
      1. `import riglib` 写在 `sys.path.insert` 之前 → Blender 起不来（No module named）
      2. blender 脚本根本没有 `sys.path.insert` → 同上
      3. import 被插到模块 docstring 之前 → docstring 变普通表达式，`__doc__` 为空

    判据分两条，互不牵连：
      A. 首语句是 import、而紧接着是字符串表达式 → docstring 被挤后。（对所有文件都查）
      B. 含 `import bpy` 的文件里，仓内模块的 import 行号早于第一处路径自举 → 起不来。
         py runner 不查：「python3 xxx.py」时 sys.path[0] 就是脚本目录，本来就能 import。
    """
    hits = []
    locale_names = local_mods(here)      # 一次算好：硬编码名单 ∪ 盘上根级 *.py
    for p in _scan(here, "*.py", only):
        try:
            src = p.read_text(encoding="utf-8", errors="ignore")
            tree = _tree_of(p)
            if tree is None:      # 语法错/读不了：本判据判不了这个文件，跳过而不是崩
                continue
        except SyntaxError:
            continue
        body = tree.body
        if len(body) >= 2 and isinstance(body[0], (ast.Import, ast.ImportFrom)):
            nxt = body[1]
            if (isinstance(nxt, ast.Expr) and isinstance(nxt.value, ast.Constant)
                    and isinstance(nxt.value.value, str)):
                hits.append((_rel(here, p), body[0].lineno,
                             "import 排在模块 docstring 之前（docstring 会被当成普通表达式）"))
        # 是否真的 import 了 bpy —— 必须看 AST：`"import bpy"` 出现在**字符串/文档**里不算
        # （rigcheck_util.py 的 docstring 提到过这句，被旧逻辑当成 blender 脚本，连累 1458 行的自举当基准）
        # 只认**模块级** bpy import：函数内的 `import bpy`（rigcheck_util.py:1493 那种局部用）
        # 不把这个文件变成 Blender 入口脚本，旧逻辑按全文找，把库文件也判了。
        imports_bpy = any(
            (isinstance(n, ast.Import) and any(a.name.split(".")[0] == "bpy" for a in n.names))
            or (isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0] == "bpy")
            for n in body
        )
        if not imports_bpy:
            continue
        lines = src.split("\n")
        # 基准只认**模块级**自举——函数体里的 sys.path.insert 帮不到模块级 import，
        # 拿它当基准会把正确的文件判红（2026-12-12 实测：rig_stub.py 模块级第 31 行自举、
        # 函数内第 103 行又插一次，旧逻辑取 103 → 第 32 行的 import 被误判「早于自举」）。
        # 2026-12-19：改 AST 识别，兼容 `import sys as _rc_sys` / `from sys import path`
        # 这类别名写法（export_assert.py 顶部自举写成 `_rc_sys.path.insert`，旧全文
        # 字符串找 "sys.path.insert" 漏掉首处、误取第 119 行的脚本目录插入 → 假红）。
        sys_mods, path_mods = {"sys"}, set()
        for n in body:
            if isinstance(n, ast.Import):
                for a in n.names:
                    if a.name == "sys":
                        sys_mods.add(a.asname or "sys")
            elif isinstance(n, ast.ImportFrom) and (n.module or "") == "sys":
                for a in n.names:
                    if a.name == "path":
                        path_mods.add(a.asname or "path")

        def _module_stmts(stmts):
            for st in stmts:
                if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    continue
                yield st
                for field in ("body", "orelse", "finalbody"):
                    sub = getattr(st, field, None)
                    if isinstance(sub, list) and not isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                        yield from _module_stmts(sub)

        def _is_boot_call(node):
            if not isinstance(node, ast.Call):
                return False
            fn = node.func
            if not (isinstance(fn, ast.Attribute) and fn.attr in ("insert", "append")):
                return False
            obj = fn.value
            if isinstance(obj, ast.Attribute) and obj.attr == "path":
                root = obj.value
                return isinstance(root, ast.Name) and root.id in sys_mods
            return isinstance(obj, ast.Name) and obj.id in path_mods

        boot = None
        for st in _module_stmts(body):
            for node in ast.walk(st):
                if _is_boot_call(node) and (boot is None or node.lineno < boot):
                    boot = node.lineno
        if boot is None:
            # 退路：罕见的 getattr(sys, "path") 等写法仍按文本找（旧口径兜底）
            def _top(i_l):
                return (len(i_l[1]) - len(i_l[1].lstrip())) <= 4
            boot = next((i + 1 for i, l in enumerate(lines)
                         if _top((i, l)) and "sys.path.insert" in l), None)
            if boot is None:
                boot = next((i + 1 for i, l in enumerate(lines) if "sys.path.insert" in l), None)
        for node in body:
            mods = set()
            if isinstance(node, ast.Import):
                for a in node.names:
                    mods.add(a.name.split(".")[0])
                    mods.add(a.name.split(".")[-1])
            elif isinstance(node, ast.ImportFrom):
                mp = (node.module or "").split(".")
                if mp and mp[0]:
                    mods.add(mp[0])
                    mods.add(mp[-1])
            if not (mods & locale_names):
                continue
            if boot is None:
                hits.append((_rel(here, p), node.lineno,
                             "blender 脚本 import 仓内模块，但全文件没有 sys.path 自举"))
            elif node.lineno < boot:
                hits.append((_rel(here, p), node.lineno,
                             f"import 仓内模块({','.join(sorted(mods & locale_names))}) 早于路径自举（第 {boot} 行）"))
    return hits


# ─────────────────────────────────────────────────────────── 规则 26：open() 裸用
def open_without_with(here: Path, only=None):
    """`open(...)` 不在 `with` 里的调用点（2026-12-12，§二十四 第二轮实测）。

    本仓 407 处、参考仓 0 处。CPython 靠引用计数会关，但：
      · `-W error::ResourceWarning` 下直接失败；
      · PyPy / 未来解释器上真泄漏；
      · 写文件时异常路径可能留下半截内容（`open(p,"w").write(s)` 没 flush/close 保证）。
    判「不在 with 里」= Call 的父链上 6 层内没有 With/AsyncWith。`fp = open(...)` 也算
    （允许显式 close 的写法极少，本仓实测没有配套 close 的）。
    """
    import ast as _ast
    hits = []
    for p in _scan(here, "*.py", only):
        try:
            tree = _tree_of(p)
            if tree is None:      # 语法错/读不了：本判据判不了这个文件，跳过而不是崩
                continue
        except SyntaxError:
            continue
        # Only descendants of a with statement can be exempt. Keep walk order
        # for diagnostics and avoid a parent dictionary for every AST node.
        nodes = fastast.walk(tree)
        calls = [n for n in nodes if isinstance(n, _ast.Call)
                 and isinstance(n.func, _ast.Name) and n.func.id == "open"]
        if not calls:
            continue
        frontier = [n for n in nodes if isinstance(n, (_ast.With, _ast.AsyncWith))]
        exempt = set()
        for _ in range(6):
            if not frontier:
                break
            frontier = [child for node in frontier for child in _ast.iter_child_nodes(node)]
            exempt.update(n for n in frontier if isinstance(n, _ast.Call))
        for n in calls:
            if n not in exempt:
                try:
                    rel = p.relative_to(here).as_posix()
                except ValueError:
                    rel = p.name
                hits.append((rel, n.lineno, "open() 不在 with 里"))
    return hits


def check_open_without_with(here: Path, only=None, frozen=None, raw=False):
    """按文件计数对账：new（超基线的调用点）/ debt（冻结总数）/ shrunk（清单该收紧的文件）。

    只拦增量：407 处一次改不完，硬红会把整道闸变成「所有人都学会 SKIP_PRECOMMIT」。
    """
    if frozen is None:
        from infrastructure.ci import open_ww_baseline
        frozen = open_ww_baseline.FROZEN
    hits = open_without_with(here, only=only)
    per_file = {}
    for rel, ln, _why in hits:
        per_file.setdefault(rel, []).append(ln)
    new = []
    for rel, lines in sorted(per_file.items()):
        allow = int(frozen.get(rel, 0))
        picked = sorted(lines) if raw else sorted(lines)[allow:]
        for ln in picked:
            new.append((rel, ln, f"open() 不在 with 里（该文件冻结 {allow} 处，本处超出）"))
    debt = sum(len(v) for v in per_file.values())
    shrunk = sorted(rel for rel, n in frozen.items() if len(per_file.get(rel, [])) < n)
    return {"new": new, "debt": debt, "shrunk": shrunk,
            "files": len(per_file), "frozen": sum(int(v) for v in frozen.values())}


# ─────────────────────────────────────────────────── 规则 27：json.dump 内联裸 open
def inline_json_dump(here: Path, only=None):
    """`json.dump(obj, open(p, "w"))` —— 目标文件半截就算坏读数（2026-12-12，122 处）。

    仓里已有 `rigcheck_util.write_json(path, obj, atomic=True)`（tmp + fsync + rename），
    手搓 `open(p,"w")` 等于把"崩溃/断电留下半截 JSON"的风险留在账仓写到一半的时刻。
    规则 16 现在把解析失败判红——那只会让你**发现**坏读数，救不回数据。
    """
    import ast as _ast
    hits = []
    for p in _scan(here, "*.py", only):
        try:
            tree = _tree_of(p)
            if tree is None:      # 语法错/读不了：本判据判不了这个文件，跳过而不是崩
                continue
        except SyntaxError:
            continue
        for n in fastast.walk(tree):
            if not (isinstance(n, _ast.Call) and isinstance(n.func, _ast.Attribute)
                    and n.func.attr in ("dump", "dump_json")):
                continue
            for a in n.args:
                if (isinstance(a, _ast.Call) and isinstance(a.func, _ast.Name)
                        and a.func.id == "open"):
                    try:
                        rel = p.relative_to(here).as_posix()
                    except ValueError:
                        rel = p.name
                    hits.append((rel, n.lineno, "json.dump(..., open(p,'w')) 未走 atomic 写"))
                    break
    return hits


def check_inline_json_dump(here: Path, only=None, frozen=None, raw=False):
    """按文件计数冻结，只拦增量；降下来提示收紧（同规则 26）。"""
    if frozen is None:
        from infrastructure.lint import json_atomic_baseline
        frozen = json_atomic_baseline.FROZEN
    hits = inline_json_dump(here, only=only)
    per_file = {}
    for rel, ln, _why in hits:
        per_file.setdefault(rel, []).append(ln)
    new = []
    for rel, lines in sorted(per_file.items()):
        allow = int(frozen.get(rel, 0))
        picked = sorted(lines) if raw else sorted(lines)[allow:]
        for ln in picked:
            new.append((rel, ln, f"json.dump 内联裸 open（该文件冻结 {allow} 处，本处超出）"))
    debt = sum(len(v) for v in per_file.values())
    shrunk = sorted(rel for rel, n in frozen.items() if len(per_file.get(rel, [])) < n)
    return {"new": new, "debt": debt, "shrunk": shrunk,
            "files": len(per_file), "frozen": sum(int(v) for v in frozen.values())}


# ──────────────────────────────────────── 规则 28：`except …: pass`（2026-12-12，115 处）
def except_pass(here: Path, only=None):
    """任何 `except X: pass` —— 失败被吞成静默继续，读数照旧 PASS。

    与「silent-broad-except（宽 except 返回 None）」的区别：那条抓的是**宽泛+返回空**，
    这条抓**窄类型+完全不动**——`except (AttributeError, TypeError): pass` 同样把崩掉的
    分支变成"看起来跑完了"。存量 115 处按文件冻结，只拦增量。
    """
    hits = []
    for p in _scan(here, "*.py", only):
        try:
            tree = _tree_of(p)
            if tree is None:      # 语法错/读不了：本判据判不了这个文件，跳过而不是崩
                continue
        except SyntaxError:
            continue
        for h in [x for x in fastast.walk(tree) if isinstance(x, ast.ExceptHandler)]:
            if len(h.body) == 1 and isinstance(h.body[0], ast.Pass):
                try:
                    rel = p.relative_to(here).as_posix()
                except ValueError:
                    rel = p.name
                t = ast.unparse(h.type) if h.type is not None else "…"
                hits.append((rel, h.lineno, f"except {t}: pass（失败被吞）"))
    return hits


def check_except_pass(here: Path, only=None, frozen=None, raw=False):
    if frozen is None:
        from infrastructure.ci import except_pass_baseline
        frozen = except_pass_baseline.FROZEN
    hits = except_pass(here, only=only)
    per_file = {}
    for rel, ln, why in hits:
        per_file.setdefault(rel, []).append((ln, why))
    new = []
    for rel, lst in sorted(per_file.items()):
        allow = int(frozen.get(rel, 0))
        picked = sorted(lst) if raw else sorted(lst)[allow:]
        for ln, why in picked:
            new.append((rel, ln, why + f"（该文件冻结 {allow} 处）"))
    debt = sum(len(v) for v in per_file.values())
    shrunk = sorted(rel for rel, n in frozen.items() if len(per_file.get(rel, [])) < n)
    return {"new": new, "debt": debt, "shrunk": shrunk,
            "files": len(per_file), "frozen": sum(int(v) for v in frozen.values())}


# ─────────────────────────────────────── 规则 29：重复 def / 不可达代码（2026-12-12）
def dead_defs(here: Path, only=None):
    """两种"写了但不会按预期生效"的代码：

    dup-def  同作用域两次 `def find`：后者静默覆盖前者。实测 hair_bind.py 里两份
             union-find 各用 `parent` / `par`，第 35 行那份被第 229 行的覆盖，
             中间调用点到 229 行后仍叫 `find` 却换了套索引。
    unreach  同一块里 return/raise 之后的语句——通常是重构残留（`print("PASS")` 永远不执行）。
    """
    hits = []
    STOP = (ast.Return, ast.Raise, ast.Continue, ast.Break)
    for p in _scan(here, "*.py", only):
        try:
            tree = _tree_of(p)
            if tree is None:      # 语法错/读不了：本判据判不了这个文件，跳过而不是崩
                continue
        except SyntaxError:
            continue
        try:
            rel = p.relative_to(here).as_posix()
        except ValueError:
            rel = p.name
        for scope in [tree] + [x for x in fastast.walk(tree) if isinstance(x, ast.ClassDef)]:
            seen = {}
            for st in getattr(scope, "body", []):
                if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if st.name in seen:
                        hits.append((rel, st.lineno, f"dup-def：{st.name}() 覆盖第 {seen[st.name]} 行的同名 def"))
                    seen[st.name] = st.lineno
        for st, nxt in unreachable_after_stop(tree, fastast.walk):
            hits.append((rel, nxt.lineno, f"unreach：{type(st).__name__} 之后还有代码"))
    return hits


def check_dead_defs(here: Path, only=None):
    hits = dead_defs(here, only=only)
    return {"new": hits, "debt": len(hits), "files": len({h[0] for h in hits})}


# ───────────────────────────── 规则 30：文本 open 无 encoding（2026-12-12，130 处 / 91 文件）
def open_no_encoding(here: Path, only=None):
    """文本模式 open 不带 encoding —— locale 依赖：Linux 通常 UTF-8 侥幸能跑，
    Windows 默认 GBK 读 UTF-8 读数直接 UnicodeDecodeError。

    修法：读 json 用 `read_json`（规则 27 的姊妹），读文本用 `Path(p).read_text(encoding="utf-8")`，
    写 json 用 `write_json`，写文本用 `Path(p).write_text(s, encoding="utf-8")`。
    二进制模式（"rb"/"wb"）不在此列。
    """
    hits = []
    for p in _scan(here, "*.py", only):
        try:
            tree = _tree_of(p)
            if tree is None:      # 语法错/读不了：本判据判不了这个文件，跳过而不是崩
                continue
        except SyntaxError:
            continue
        try:
            rel = p.relative_to(here).as_posix()
        except ValueError:
            rel = p.name
        for n in fastast.walk(tree):
            if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "open"):
                continue
            mode = "r"
            if len(n.args) > 1 and isinstance(n.args[1], ast.Constant):
                mode = str(n.args[1].value)
            for k in n.keywords:
                if k.arg == "mode" and isinstance(k.value, ast.Constant):
                    mode = str(k.value.value)
            if "b" in mode:
                continue
            if any(k.arg == "encoding" for k in n.keywords):
                continue
            hits.append((rel, n.lineno, f'open(mode={mode!r}) 无 encoding（换 Windows/GBK 环境即炸）'))
    return hits


def check_open_no_encoding(here: Path, only=None, frozen=None, raw=False):
    if frozen is None:
        from infrastructure.lint import open_encoding_baseline
        frozen = open_encoding_baseline.FROZEN
    hits = open_no_encoding(here, only=only)
    per_file = {}
    for rel, ln, why in hits:
        per_file.setdefault(rel, []).append((ln, why))
    new = []
    for rel, lst in sorted(per_file.items()):
        allow = int(frozen.get(rel, 0))
        picked = sorted(lst) if raw else sorted(lst)[allow:]
        for ln, why in picked:
            new.append((rel, ln, why))
    debt = sum(len(v) for v in per_file.values())
    shrunk = sorted(rel for rel, n in frozen.items() if len(per_file.get(rel, [])) < n)
    return {"new": new, "debt": debt, "shrunk": shrunk,
            "files": len(per_file), "frozen": sum(int(v) for v in frozen.values())}


# ─────────────────────────── 规则 31：同函数裸 return 与返回值混用（2026-12-12，22 处）
def mixed_return(here: Path, only=None):
    """`def f(): ... return; ... return 3.0` —— 调用方拿到的可能是 None 也可能是数。

    实测样例：`anim_walkgen.press_foot()` 一个分支裸 `return`、另一个 `return degrees(...)`，
    调用点直接拿去做算术就是 `TypeError: unsupported operand type(s) for -: 'NoneType' and 'float'`。
    """
    hits = []
    for p in _scan(here, "*.py", only):
        if p.name.startswith("test_"):
            continue
        try:
            tree = _tree_of(p)
            if tree is None:      # 语法错/读不了：本判据判不了这个文件，跳过而不是崩
                continue
        except SyntaxError:
            continue
        try:
            rel = p.relative_to(here).as_posix()
        except ValueError:
            rel = p.name
        for fn in [x for x in fastast.walk(tree) if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef))]:
            # Preserve breadth-first diagnostics. Nested functions are checked
            # separately, and cannot contribute returns to this scope.
            bare, val = [], []
            pending = list(fn.body)
            for node in pending:
                if isinstance(node, ast.Return):
                    (bare if node.value is None else val).append(node)
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    continue
                elif isinstance(node, (ast.stmt, ast.ExceptHandler, ast.match_case)):
                    pending.extend(ast.iter_child_nodes(node))
            if bare and val:
                hits.append((rel, bare[0].lineno,
                             f"{fn.name}()：{len(val)} 处 return 值 / {len(bare)} 处裸 return"))
    return hits


def check_mixed_return(here: Path, only=None, frozen=None, raw=False):
    if frozen is None:
        from infrastructure.ci import mixed_return_baseline
        frozen = mixed_return_baseline.FROZEN
    hits = mixed_return(here, only=only)
    per_file = {}
    for rel, ln, why in hits:
        per_file.setdefault(rel, []).append((ln, why))
    new = []
    for rel, lst in sorted(per_file.items()):
        allow = int(frozen.get(rel, 0))
        picked = sorted(lst) if raw else sorted(lst)[allow:]
        for ln, why in picked:
            new.append((rel, ln, why))
    debt = sum(len(v) for v in per_file.values())
    shrunk = sorted(rel for rel, n in frozen.items() if len(per_file.get(rel, [])) < n)
    return {"new": new, "debt": debt, "shrunk": shrunk,
            "files": len(per_file), "frozen": sum(int(v) for v in frozen.values())}


# ─────────────── 规则 32：被 import 的模块里 sys.exit / input（2026-12-12，13 处 / 4 文件）
def exit_in_library(here: Path, only=None):
    """`sys.exit()` / `quit()` / `input()` 出现在**被别的文件 import 的模块**里，且不在 __main__ 块。

    脚本顶格 `sys.exit(2)` 报用法错误是正当的（退出码就是契约）；但同一个文件被 import 成库后，
    一次参数错误会把调用方的进程直接杀掉，或者 `input()` 把无人值守的管线挂住。
    首版不看「是否被 import」这一层，根级报 150 处 / 110 文件，绝大多数是脚本自己的 usage 退出。
    """
    files = sorted(set(_scan(here, "*.py", only)))
    trees = {}
    imported = set()
    for p in files:
        tree = _tree_of(p)
        if tree is None:      # 语法错/读不了：本判据判不了这个文件，跳过而不是崩
            continue
        if tree is None:
            continue
        trees[p] = tree
        for n in fastast.walk(trees[p]):
            if isinstance(n, ast.Import):
                for a in n.names:
                    imported.add(a.name.split(".")[0])
                    imported.add(a.name.split(".")[-1])
            elif isinstance(n, ast.ImportFrom) and n.module:
                imported.add(n.module.split(".")[0])
                imported.add(n.module.split(".")[-1])
    if only is not None:
        # fast/only 模式只扫了本次改动的少数文件；「是否被别的文件 import」不能只看这几个，
        # 否则改了库模块却没同时改 importer 时 sys.exit 会漏判。用轻量文本扫描补全全树 imported。
        imp_re = re.compile(r"^\s*(?:from\s+([A-Za-z_]\w*)[\w.]*\s+import|import\s+([A-Za-z_]\w*))", re.M)
        for q in sorted(here.rglob("*.py")):
            if q in trees:
                continue
            try:
                t = q.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for m in imp_re.finditer(t):
                imported.add(m.group(1) or m.group(2))
    hits = []
    for p, tree in trees.items():
        if p.stem not in imported:
            continue
        mains = main_guard_ids(tree, fastast.walk)
        try:
            rel = p.relative_to(here).as_posix()
        except ValueError:
            rel = p.name
        for n in fastast.walk(tree):
            name = exit_call_name(n)
            if name and id(n) not in mains:
                hits.append((rel, n.lineno, f"{name}() 在库模块里（调用方进程会被杀/挂住）"))
    return hits


def check_exit_in_library(here: Path, only=None, frozen=None, raw=False):
    if frozen is None:
        from infrastructure.ci import exit_library_baseline
        frozen = exit_library_baseline.FROZEN
    hits = exit_in_library(here, only=only)
    per_file = {}
    for rel, ln, why in hits:
        per_file.setdefault(rel, []).append((ln, why))
    new = []
    for rel, lst in sorted(per_file.items()):
        allow = int(frozen.get(rel, 0))
        picked = sorted(lst) if raw else sorted(lst)[allow:]
        for ln, why in picked:
            new.append((rel, ln, why))
    debt = sum(len(v) for v in per_file.values())
    shrunk = sorted(rel for rel, n in frozen.items() if len(per_file.get(rel, [])) < n)
    return {"new": new, "debt": debt, "shrunk": shrunk,
            "files": len(per_file), "frozen": sum(int(v) for v in frozen.values())}
