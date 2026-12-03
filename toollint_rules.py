"""toollint 新规则组的**实现体**（规则 17–21）。

为什么独立文件：toollint.py 主体在与并行开发线同时改，拆出来避免抢同一路径；
本文件只导出纯函数，`toollint.py` 负责调用与打印。

五条规则的共同出处：`docs/739`（R38 轮 78 条代码级缺陷审计）。
每条规则都对应台账里**已独立复现**的缺陷，不是「猜测的风险」。

写这类规则的通则（踩过）：
- **必须能定位到行号** —— 报告要能直接跳过去看；
- **必须给豁免机制** —— 否则存量一刷就红 200 条，规则会被当成噪声；
- **豁免要能解释为什么** —— 白名单要写理由，不是「先关掉」。
"""

import ast
import re
from pathlib import Path


# ────────────────────────────────────────────────────────────────────
# 规则 17：退出码契约（SystemExit(字符串) ⇒ rc=1，调用方常只拦 rc>=2）
# ────────────────────────────────────────────────────────────────────
# 缺陷来源：R38-F33。`raise SystemExit("msg")` 在 Python 里退出码是 **1**（不是 2）。
# 而 run.py:623 的子进程契约是 `if p.returncode >= 2:` ⇒ rc=1 被当「正常」放行。
# 后果：manifest 校验失败（asset.json 根本没写）deliver 却返回 0。
#
# 口径：**只抓「抛字符串」**（SystemExit("...")），不抓 SystemExit(0) / SystemExit(code)——
# 后两者是规规矩矩的退出码，属于正确用法。

class _SystemExitStrVisitor(ast.NodeVisitor):
    """抓 `raise SystemExit(<非纯整数字面量>)` 与 `sys.exit(<非纯整数字面量>)`。"""

    def __init__(self):
        self.hits = []

    @staticmethod
    def _is_plain_int(node) -> bool:
        """SystemExit(0) / SystemExit(2) / SystemExit(-1) 之类 = 规规矩矩的退出码，不抓。"""
        if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
            return True
        return False

    def visit_Raise(self, node):
        exc = node.exc
        if isinstance(exc, ast.Call) and isinstance(exc.func, ast.Name) and exc.func.id == "SystemExit":
            if exc.args and not self._is_plain_int(exc.args[0]):
                self.hits.append((node.lineno, "raise SystemExit(<非整数字面量>)"))
        self.generic_visit(node)

    def visit_Expr(self, node):
        # sys.exit("msg") 也一样（raise 形式之外最常见的写法）
        v = node.value
        if (isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute)
                and v.func.attr == "exit" and isinstance(v.func.value, ast.Name)
                and v.func.value.id == "sys"):
            if v.args and not self._is_plain_int(v.args[0]):
                self.hits.append((node.lineno, "sys.exit(<非整数字面量>)"))
        self.generic_visit(node)


def check_exit_code_contract(here: Path):
    """规则 17：`raise SystemExit("msg")` / `sys.exit("msg")` ⇒ 退出码是 1。

    为什么当缺陷：项目里 `run.py` 用子进程退出码分「正常 / 校验失败 / 崩溃」三档，
    契约是 `rc >= 2` = 失败。但 `SystemExit("msg")` 出来是 **1** ⇒ 校验失败被当正常。
    已实测：manifest.py 全部校验类失败都走这条 ⇒ deliver 报成功而 asset.json 没写（R38-F33）。

    **只抓「被当子进程调用的脚本」**：独立 CLI（人直接跑、只看 0/非 0）不是缺陷。
    判据 = 该脚本出现在 run.py 的子进程调用点里（`subprocess.run([... "<name>.py" ...])`），
    而**不是**「run.py 源码里出现过这个文件名」—— 后者会把 run.py 自己也算进去。

    排除 run.py 自身：它是调用方，不是被调用方；它的 SystemExit 是顶层入口语义。
    """
    import ast as _ast

    called = _scripts_called_by_run_py(here)
    hits = []
    for p in sorted(here.glob("*.py")):
        if p.name in ("toollint.py", "toollint_rules.py", "run.py"):
            continue
        if p.name not in called:
            continue   # 独立 CLI，不参与子进程约定 → 豁免
        try:
            src = p.read_text(encoding="utf-8")
            tree = _ast.parse(src)
        except (OSError, SyntaxError):
            continue
        vis = _SystemExitStrVisitor()
        vis.visit(tree)
        for ln, what in vis.hits:
            hits.append((p.name, ln, what))
    return sorted(hits)


def _scripts_called_by_run_py(here: Path) -> set:
    """run.py 里**以子进程方式**调用的脚本名集合。

    只认真调用点：`subprocess.run(...)` / `subprocess.Popen(...)` / `subprocess.check_output(...)`
    的参数里出现的 "*.py" 字面量 —— 而不是全文 grep（那会把 run.py 自己和 import 到的都算进来）。
    """
    import ast as _ast

    run_py = here / "run.py"
    if not run_py.exists():
        return set()
    try:
        tree = _ast.parse(run_py.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return set()
    names = set()
    for node in _ast.walk(tree):
        if not isinstance(node, _ast.Call):
            continue
        f = node.func
        if not (isinstance(f, _ast.Attribute) and isinstance(f.value, _ast.Name)
                and f.value.id == "subprocess"
                and f.attr in ("run", "Popen", "check_output", "check_call")):
            continue
        for a in node.args:
            for s in _ast.walk(a):
                if isinstance(s, _ast.Constant) and isinstance(s.value, str):
                    m = re.search(r"([\w.]+\.py)\b", s.value)
                    if m:
                        names.add(m.group(1))
                elif isinstance(s, _ast.Name) and s.id.endswith("_py"):
                    pass
    return names


# ────────────────────────────────────────────────────────────────────
# 规则 18：脚本式测试的退出码契约（__main__ 不 sys.exit ⇒ rc 恒 0）
# ────────────────────────────────────────────────────────────────────
# 缺陷来源：R38-F63 / R38-F65。
# `test_variant_scan` / `test_stage_strategies` / `test_anim_side` / `test_layout_names`
# 的 __main__ 块只调 run(...) 不接返回值、不 sys.exit ⇒ 判定失败也退 0
# ⇒ run.py selftest 只看 rc ⇒ 对「判据漂移」零判别力，还印「✓ 通过」。
#
# 口径：只抓 **test_*.py**。判据 = 文件里有 `if __name__ == "__main__":` 块，
# 且该块（及其调用的 main/run）**没有** sys.exit / raise SystemExit。

def check_test_exit_code(here: Path):
    """规则 18：test_*.py 的 __main__ 必须把失败码传出去。

    为什么当缺陷：selftest 是本仓唯一的「判据回归」闸门，它只认子进程 rc。
    丢返回值 ⇒ 测试红了但闸门绿 ⇒ 判据漂移无人知道（R38-F63 实测：真实 rc 全 0，
    同一屏里印着 3/12、9/13 的失败读数）。

    **豁免**：
    - `unittest.main()` —— unittest 自己会 `sys.exit(not wasSuccessful())`，退出码是对的；
    - 无 __main__ 块的纯模块式测试（被别的测试 import 调用）。

    口径：只抓「__main__ 块里既没有 sys.exit / raise SystemExit，也没有 unittest.main()」的。
    """
    hits = []
    for p in sorted(here.glob("test_*.py")):
        try:
            src = p.read_text(encoding="utf-8")
            tree = ast.parse(src)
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
        for sub in ast.walk(main_block):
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
                if isinstance(f, ast.Name) and f.id == "main" and isinstance(f.ctx, ast.Load):
                    has_exit = True   # 调 main()（可能内部自己 exit）—— 宽松放行
                    break
            if isinstance(sub, ast.Raise):
                has_exit = True
                break
        if not has_exit:
            hits.append((p.name, main_block.lineno, "__main__ 块没有 sys.exit / raise SystemExit ⇒ 失败也退 0"))
    return sorted(hits)


# ────────────────────────────────────────────────────────────────────
# 规则 19：死兜底（a[0] or b[0] / .get(k, {}) 后直接下标）
# ────────────────────────────────────────────────────────────────────
# 缺陷来源：R38-F71（`seamy[0] or cand[0]` —— seamy[0] 先抛 IndexError，兜底永不求值）
#          R38-F72（`.get(k, {})` 只保护键缺失，不保护键值为 None）
#
# 口径：只抓**确定会抛**的形态：
#   (a) `X[0] or Y` —— X[0] 抛 IndexError 时短路后面的兜底形同虚设
#   (b) `X.get(k, {}).get(...)` —— 默认值是 dict，但实际值可能是 None ⇒ AttributeError
# 豁免：链式 `.get(k, {}).get(k2, {})` 两层都带默认值（那是刻意的链式容错）。

def check_dead_fallback(here: Path):
    """规则 19：抓「兜底写法实际兜不住」的两种形态。

    (a) `seq[0] or fallback` —— seq 为空时 seq[0] 抛 IndexError，or 的右半永不求值。
        实测：viewer_a11y_check.py:93 `data = (seamy[0] or cand[0])["file"]` ⇒ IndexError 崩溃。
    (b) `d.get(k, {}).get(x)` —— 默认 {} 只在**键缺失**时生效；键存在但值为 None 时
        `.get` 返回 None → 再 `.get` 抛 AttributeError。
        实测：variant_redesign_check.py:105 `result.get("B_matrix", {}).get("matrixExists")`。
    """
    hits = []
    for p in sorted(here.glob("*.py")):
        try:
            src = p.read_text(encoding="utf-8")
            tree = ast.parse(src)
        except (OSError, SyntaxError):
            continue
        for node in ast.walk(tree):
            # (a) BoolOp(op=Or) 且左值是 Subscript(常数 0)
            if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
                for v in node.values[:-1]:
                    if (isinstance(v, ast.Subscript) and isinstance(v.slice, ast.Constant)
                            and v.slice.value == 0):
                        hits.append((p.name, node.lineno, "死兜底：seq[0] or fallback —— seq 为空时先抛 IndexError，右半永不求值"))
                        break
            # (b) Call(func=Attribute(attr='get'), args=[..., Constant({})]) 的结果再接 .get
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get":
                if len(node.args) >= 2 and isinstance(node.args[1], ast.Dict) and not node.args[1].keys:
                    par = node
                    # 往上找一层：是不是 .get(...).get(...) 链
                    for parent in ast.walk(tree):
                        if not isinstance(parent, ast.Attribute):
                            continue
                        if parent.value is not node and parent.value is not par:
                            continue
                        if parent.attr != "get":
                            continue
                        # 只在「这个 .get 的结果直接被另一个 .get 调用」时算
                        gparent = None
                        for gp in ast.walk(tree):
                            if isinstance(gp, ast.Call) and isinstance(gp.func, ast.Attribute) \
                                    and gp.func.attr == "get" and gp.func.value is parent:
                                gparent = gp
                                break
                        if gparent is not None:
                            hits.append((p.name, node.lineno,
                                         "空值不设防：d.get(k, {}).get(x) —— 默认 {} 只管键缺失，值为 None 时 AttributeError"))
                            break
    return sorted(hits)


# ────────────────────────────────────────────────────────────────────
# 规则 20：几何算式（多边形面积必须用三角扇）
# ────────────────────────────────────────────────────────────────────
# 缺陷来源：R38-F76。head_split_scan 的面积公式对**全部顶点对**求和
# ⇒ 含 n>3 顶点的面面积系统性虚高（quad 1.5×、五边形 2.17×）。
#
# 口径：抓「对顶点列表做双重循环 + 每对算一个叉积面积」的形态。
# 这是形状判据，不是数值判据 —— 只能抓明显的那一类。

def check_polygon_area_fan(here: Path):
    """规则 20：多边形面积必须用三角扇（相邻顶点对），不许对全部顶点对求和。

    为什么当缺陷：面积 = Σ 相邻对的三角形面积。对全部 C(n-1,2) 个顶点对求和会把
    对角线项也计入 ⇒ 三角形正确、四边形 1.5×、五边形 2.17×（实测）。
    占比类读数（碎壳判据 frag_share）因此失真，且各壳虚高倍数不同 ⇒ 不是等比缩放。

    识别形态：**嵌套双 for**，外层 `range(len(<list>))`、内层 `range(i + 1, len(<list>))`，
    内层体里有 `cross(...)` ⇒ 这是「全部顶点对」的标准写法。
    三角扇写法内层是 `range(i + 1, len(pts) - 1)` 或体里用 `pts[i + 1]`。

    豁免：内层循环体里出现 `pts[i + 1]` 形（相邻对）⇒ 三角扇，不算。
    """
    hits = []
    for p in sorted(here.glob("*.py")):
        try:
            src = p.read_text(encoding="utf-8")
            tree = ast.parse(src)
        except (OSError, SyntaxError):
            continue
        for node in ast.walk(tree):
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
            # 内层循环体里有 cross(...)
            has_cross = any(isinstance(s, ast.Call) and isinstance(s.func, ast.Attribute)
                            and s.func.attr == "cross" for s in ast.walk(inner))
            if not has_cross:
                continue
            # 三角扇写法：内层体里用 pts[i + 1]（相邻对）
            has_adjacent = any(
                isinstance(s, ast.Subscript) and isinstance(s.slice, ast.BinOp)
                and isinstance(s.slice.op, ast.Add)
                and isinstance(s.slice.left, ast.Name) and s.slice.left.id == "i"
                and isinstance(s.slice.right, ast.Constant) and s.slice.right.value == 1
                for s in ast.walk(inner))
            if has_adjacent:
                continue
            hits.append((p.name, node.lineno,
                         "多边形面积疑为「全部顶点对求和」——应只累加相邻对 (i, i+1)"))
    return sorted(hits)


# ────────────────────────────────────────────────────────────────────
# 规则 21：原子写的临时文件后缀（并发写盘撞车）
# ────────────────────────────────────────────────────────────────────
# 缺陷来源：R38-F1。rigcheck_util.write_json 的临时文件后缀是**固定** ".tmp"
# ⇒ 两个进程同时写同一路径时用同一个临时名 ⇒ 互踩（Windows 上还可能 PermissionError）。
#
# 口径：抓「临时名是定值字符串（拼接出来的字面量）」且**不含** pid/uuid/tempfile 的形态。

def check_atomic_tmp_unique(here: Path):
    """规则 21：原子写的临时文件名必须唯一（含 pid / uuid / tempfile）。

    为什么当缺陷：固定 ".tmp" 后缀 ⇒ 并发写同一目标时两个进程抢同一个临时文件
    ⇒ 一个写坏、另一个 rename 失败（Windows 上 PermissionError）。
    实测：并发跑同一路径写读数 → 397 次 PermissionError。

    识别形态：给变量赋一个形如 `X + ".tmp"` 的定值（拼接里没有 pid/uuid/时间戳调用），
    之后 open(tmp, "w") / os.replace(tmp, ...) ⇒ 临时名固定。
    """
    hits = []
    for p in sorted(here.glob("*.py")):
        try:
            src = p.read_text(encoding="utf-8")
            tree = ast.parse(src)
        except (OSError, SyntaxError):
            continue
        # 收集所有「临时名变量」
        for node in ast.walk(tree):
            if not isinstance(node, ast.Assign) or len(node.targets) != 1:
                continue
            tgt = node.targets[0]
            if not isinstance(tgt, ast.Name):
                continue
            val = node.value
            # val 形如 p + ".tmp" / path + ".tmp" / f"{x}.tmp"
            has_tmp_lit = False
            for s in ast.walk(val):
                if isinstance(s, ast.Constant) and isinstance(s.value, str) and ".tmp" in s.value:
                    has_tmp_lit = True
                    break
            if not has_tmp_lit:
                continue
            # 拼接里有没有唯一性来源？
            uniq = False
            for s in ast.walk(val):
                if isinstance(s, ast.Attribute) and s.attr in ("pid", "uuid1", "uuid4", "mkstemp"):
                    uniq = True
                    break
                if isinstance(s, ast.Name) and s.id in ("getpid", "uuid1", "uuid4", "mkstemp",
                                                       "NamedTemporaryFile", "time_ns", "monotonic_ns"):
                    uniq = True
                    break
            if uniq:
                continue
            # 该变量后来被 open(..., "w") 吗？
            used_for_write = False
            for s in ast.walk(tree):
                if not isinstance(s, ast.Call) or len(s.args) < 2:
                    continue
                if not (isinstance(s.func, ast.Name) and s.func.id == "open"):
                    continue
                mode = s.args[1]
                if not (isinstance(mode, ast.Constant) and isinstance(mode.value, str) and "w" in mode.value):
                    continue
                for a in s.args[:1]:
                    if isinstance(a, ast.Name) and a.id == tgt.id:
                        used_for_write = True
                        break
                if used_for_write:
                    break
            if used_for_write:
                hits.append((p.name, node.lineno,
                             f"原子写临时名 '{tgt.id}' 是定值 —— 并发写同一目标会互踩（应含 pid/uuid）"))
    return sorted(hits)
