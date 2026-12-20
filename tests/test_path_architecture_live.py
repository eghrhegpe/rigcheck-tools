"""真实仓路径架构验收；默认回归与 CI 必跑，--quick 明确不执行此慢测。"""
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from infrastructure.inventory import path_architecture as pa  # noqa: E402


class LivePathArchitecture(unittest.TestCase):
    def test_repo_root_not_derived_from_tool_parent(self):
        """主仓根必须来自 paths_hash，不允许业务脚本按 `ROOT = HERE.parent` 猜嵌套布局。"""
        import re
        pat = re.compile(r"^\s*(?:ROOT|ROOT_DEFAULT|REPO_ROOT|_RIG)\s*=\s*(?:HERE|REPO|AGENT_DIR)\.parent\b", re.M)
        bad = []
        for p in pa._iter_scripts(pa.HERE):
            text = p.read_text(encoding="utf-8", errors="ignore")
            if pat.search(text):
                bad.append(p.relative_to(pa.HERE).as_posix())
        assert not bad, f"仍有脚本用父目录推导主仓根：{bad[:10]}"


    def test_repo_baseline_clean(self):
        """真身对照基线：新增路径债务会让测试直接红（不只靠手工跑 check）。"""
        assert pa.DEFAULT_BASELINE.is_file(), "missing path architecture baseline"
        mp = pa.build_map(pa.HERE)
        assert not mp["parse_errors"], mp["parse_errors"][:5]
        aud = pa.audit_map(mp)
        base = json.loads(pa.DEFAULT_BASELINE.read_text(encoding="utf-8"))
        res = pa.check_audit(aud, base)
        assert res["ok"], res["violations"][:5]


    def test_root_entry_layout_refs_resolve(self):
        """根级入口 run.py 里的脚本路径必须指向当前分层布局，不能残留旧 glb/ 目录。"""
        from infrastructure.registry.run_runtime import HERE, _script
        src = (HERE / "run.py").read_text(encoding="utf-8")
        assert '"glb" / "glb_unpack.py"' not in src
        assert 'HERE / "glb" / "glb_tex_dump.py"' not in src
        assert (HERE / _script("glb_unpack")).is_file()
        assert (HERE / "tools" / "glb" / "glb_tex_dump.py").is_file()


    def test_local_script_refs_resolve(self):
        """分层搬迁后，模块内 `HERE / "x.py"` / `os.path.join(HERE, "x.py")` 必须还能落到真文件。"""
        import ast
        import re
        skip = {"tests", "archive", "reports", ".git", "__pycache__", ".work"}
        bad = []
        for f in pa._walk_py_files(pa.HERE):
            src = f.read_text(encoding="utf-8", errors="ignore")
            try:
                tree = ast.parse(src)
            except SyntaxError:
                continue
            # 少数模块的 HERE 显式指向工具仓子目录（如 ref/），按源码里的字面段一并作为候选根
            extra_roots = []
            for line in src.splitlines():
                if line.strip().startswith("HERE =") and "TOOL_REPO_ROOT" in line:
                    segs = re.findall(r'"([^"]+)"', line)
                    if segs:
                        extra_roots.append(pa.HERE.joinpath(*segs))
            refs = []
            for n in ast.walk(tree):
                if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div):
                    seq, cur = [], n
                    while isinstance(cur, ast.BinOp) and isinstance(cur.op, ast.Div):
                        seq.append(cur.right)
                        cur = cur.left
                    if (isinstance(cur, ast.Name) and cur.id == "HERE"
                            and all(isinstance(x, ast.Constant) and isinstance(x.value, str) for x in seq)):
                        refs.append([x.value for x in reversed(seq)])
                elif (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                      and n.func.attr == "join" and n.args
                      and all(isinstance(a, ast.Constant) and isinstance(a.value, str) for a in n.args[1:])):
                    first = n.args[0]
                    # 临时目录生成的脚本不是"搬家后的静态引用"；其余 join(<base>, ... .py) 一律核对
                    first_txt = ast.unparse(first) if hasattr(ast, "unparse") else ""
                    if any(k in first_txt.lower() for k in ("tmp", "temp", "td")):
                        continue
                    refs.append([a.value for a in n.args[1:]])
            for parts in refs:
                rel = " / ".join(parts)
                if ".py" not in rel or any(ch in rel for ch in "*?"):
                    continue
                if f.name in ("probe_batch7_equiv.py", "probe_batch8_equiv.py"):
                    continue  # 自测夹具：glob 模板 / 运行时写临时文件
                if not any(base.joinpath(*parts).exists() for base in [f.parent, pa.HERE, *extra_roots]):
                    bad.append(f"{f.relative_to(pa.HERE).as_posix()}:{' / '.join(parts)}")
        assert not bad, f"脚本内引用指向已搬家/不存在的文件：{bad[:10]}"


if __name__ == "__main__":
    unittest.main()
