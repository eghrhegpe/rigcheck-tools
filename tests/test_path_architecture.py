# -*- coding: utf-8 -*-
"""path_architecture 测绘/体检/基线回归测试（临时假仓，不绑定真身规模）。"""
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from infrastructure.inventory import path_architecture as pa  # noqa: E402


def write(root: Path, rel: str, text: str):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def build_repo(root: Path):
    write(root, "paths_hash.py", "x = root / '_rigcheck'\n")
    write(root, "alpha.py", (
        "import beta\n"
        "from paths_hash import reports_root, get_roots\n"
        "import os\n"
        "p = os.environ.get('RIGCHECK_DIST')\n"
        "logo = 'reports/visual_proof/'\n"
        "join = get_roots().reports_root / '_rigcheck' / 'reports'\n"
    ))
    write(root, "beta.py", (
        "from paths_hash import reports_root\n"
        "import os\n"
        "logo = 'reports/visual_proof/'\n"
        "join = root / '_rigcheck' / 'reports'\n"
        "flag = os.getenv('RIGCHECK_ASSETS')\n"
    ))
    write(root, "gamma.py", (
        "import re\n"
        "msg = f'error in _rigcheck/reports/{x} happened'\n"
        "pat = re.sub(r'_rigcheck/(?!x)' + y, z, text)\n"
    ))


def test_map_dependencies():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        build_repo(root)
        mp = pa.build_map(root)
        mods = mp["modules"]
        alpha = mods["_rigcheck/alpha.py"]
        assert "_rigcheck/paths_hash.py" in mods
        assert any(i["target"] == "_rigcheck/beta.py" for i in alpha["imports"])
        assert {a["symbol"] for a in alpha["path_apis"]} >= {"reports_root", "get_roots"}
        assert all(a["owner"] == "paths_hash" for a in alpha["path_apis"])
        assert any(e["name"] == "RIGCHECK_DIST" and e["root_contract"] for e in alpha["env_vars"])
        assert any(j["kind"] == "path_join_div" and "reports" in j["literals"]
                   for j in alpha["raw_joins"])
        assert any(l["value"] == "reports/visual_proof/" for l in alpha["path_literals"])
        edges = {(e["from"], e["to"], e["kind"]) for e in mp["edges"]}
        assert ("_rigcheck/alpha.py", "_rigcheck/paths_hash.py", "path_api") in edges
        assert ("_rigcheck/alpha.py", "_rigcheck/beta.py", "import") in edges
        assert ("_rigcheck/alpha.py", "env:RIGCHECK_DIST", "env") in edges
        assert mp["summary"]["parsed"] == 4 and mp["summary"]["parse_errors"] == 0
        # 输出不泄露本机绝对路径
        dumped = json.dumps(mp, ensure_ascii=False)
        assert str(root) not in dumped
    return True


def test_audit_duplicates_and_env():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        build_repo(root)
        mp = pa.build_map(root)
        aud = pa.audit_map(mp)
        dup = {g["value"]: g for g in aud["duplicate_paths"]}
        assert "reports/visual_proof/" in dup
        assert dup["reports/visual_proof/"]["files"] == ["_rigcheck/alpha.py", "_rigcheck/beta.py"]
        sigs = {g["signature"]: g for g in aud["concatenated_paths"]["by_signature"]}
        assert "<expr> / '_rigcheck' / 'reports'" in sigs
        assert sigs["<expr> / '_rigcheck' / 'reports'"]["files"] == [
            "_rigcheck/alpha.py", "_rigcheck/beta.py"]
        env = {e["name"]: e for e in aud["concatenated_paths"]["direct_root_env"]}
        assert "RIGCHECK_DIST" in env and not env["RIGCHECK_DIST"]["approved"]
        assert "RIGCHECK_ASSETS" in env
        # 批准解析层实现不计入 actionable
        assert all(not f["rule"] == "raw-path-concat" or f["file"] != "_rigcheck/paths_hash.py"
                   for f in aud["findings"] if not f["approved"])
        assert aud["summary"]["by_rule"]["raw-path-concat"] >= 3
    return True


def test_prose_and_regex_not_flagged():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        build_repo(root)
        mp = pa.build_map(root)
        gamma = mp["modules"]["_rigcheck/gamma.py"]
        assert gamma["raw_joins"] == []
        assert gamma["path_literals"] == []
        aud = pa.audit_map(mp)
        assert not any(f["file"] == "_rigcheck/gamma.py" for f in aud["findings"])
    return True


def test_baseline_incremental_gate():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        build_repo(root)
        aud1 = pa.audit_map(pa.build_map(root))
        base = pa.make_baseline(aud1)
        res = pa.check_audit(aud1, base)
        assert res["ok"] and not res["violations"]

        # 新增一个原始拼接 -> check 必须拦住
        write(root, "beta.py", (root / "beta.py").read_text(encoding="utf-8")
              + "extra = root / 'reports' / 'new_file.json'\n")
        aud2 = pa.audit_map(pa.build_map(root))
        res2 = pa.check_audit(aud2, base)
        assert not res2["ok"]
        assert any(v["key"] == "_rigcheck/beta.py::raw-path-concat::<expr> / 'reports' / 'new_file.json'"
                   for v in res2["violations"])

        # 显式重建基线后才通过；这里只写临时路径
        base_path = root / "baseline.json"
        pa.write_baseline(base_path, aud2)
        loaded = json.loads(base_path.read_text(encoding="utf-8"))
        assert pa.check_audit(aud2, loaded)["ok"]

        # 债务减少时 stale 提示，但仍通过
        write(root, "beta.py", (root / "beta.py").read_text(encoding="utf-8")
              .replace("extra = root / 'reports' / 'new_file.json'\n", ""))
        aud3 = pa.audit_map(pa.build_map(root))
        res3 = pa.check_audit(aud3, loaded)
        assert res3["ok"] and res3["stale"]
    return True


def test_cli_roundtrip():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        build_repo(root)
        out = root / "out"
        base = root / "base.json"
        assert pa.main(["map", "--root", str(root), "--out", str(out / "map.json")]) == 0
        assert pa.main(["audit", "--root", str(root), "--map", str(out / "map.json"),
                        "--out", str(out / "audit.json"), "--md", str(out / "audit.md")]) == 0
        assert (out / "audit.md").read_text(encoding="utf-8").startswith("# 路径架构体检")
        assert pa.main(["baseline", "--root", str(root), "--map", str(out / "map.json"),
                        "--out", str(base)]) == 0
        assert pa.main(["check", "--root", str(root), "--map", str(out / "map.json"),
                        "--baseline", str(base), "--quiet"]) == 0
    return True


def test_incomplete_path_scan_refuses_check_and_baseline():
    """解析不到的文件既不能算合格，也不能从基线悄悄消失。"""
    import contextlib
    import io

    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        build_repo(root)
        base = root / "baseline.json"
        saved_map = root / "map.json"
        root_args = ["--root", str(root)]
        assert pa.main(["baseline", *root_args, "--out", str(base)]) == 0
        original = base.read_bytes()
        # 同一条新路径先是正常违规；原句不变，再加一个导致该模块无法解析的语句。
        demo = "extra = root / 'reports' / 'new_file.json'\n"
        write(root, "fixtures/excluded.py", "broken = (\n")
        assert pa.main(["check", *root_args, "--baseline", str(base), "--quiet"]) == 0
        write(root, "suspect.py", demo)
        with contextlib.redirect_stdout(io.StringIO()):
            assert pa.main(["check", *root_args, "--baseline", str(base)]) == 1
        write(root, "suspect.py", demo + "broken = (\n")
        assert pa.main(["map", *root_args, "--out", str(saved_map)]) == 0
        errors = json.loads(saved_map.read_text(encoding="utf-8"))["parse_errors"]
        assert [err["file"] for err in errors] == ["_rigcheck/suspect.py"]
        with contextlib.redirect_stderr(io.StringIO()) as err:
            for map_input in ([], ["--map", str(saved_map)]):
                assert pa.main(["check", *root_args, *map_input, "--baseline",
                                str(base), "--quiet"]) == 2
                assert pa.main(["baseline", *root_args, *map_input, "--out", str(base)]) == 2
        assert "suspect.py" in err.getvalue()
        assert base.read_bytes() == original
    return True


def test_path_sanitizer_reuses_scan_local_roots():
    """替换顺序保留，同时证明同一进程切换快照不会串用替换表。"""
    from pathlib import PurePosixPath, PureWindowsPath
    from types import SimpleNamespace
    from unittest import mock

    # 用合成路径钉顺序，不要求 CI 跑在 Windows。
    alias = PurePosixPath("/a/b")
    roots = SimpleNamespace(tool_root=alias, main_root=PurePosixPath("/b/cd"),
                            reports_root=alias, dist_root=None,
                            assets_root=PureWindowsPath(r"C:\scan\asset"))
    sanitize = pa._make_sanitizer(roots)
    assert sanitize("/a/b/resource") == "<REPORTS>/resource"
    assert sanitize("/a/b/cd") == "/a<MAIN>"  # 不能改成先到先替换的正则
    assert sanitize(r"C:\scan\asset\one.obj") == r"<ASSETS>\one.obj"
    assert sanitize("C:/scan/asset/one.obj") == "<ASSETS>/one.obj"
    assert sanitize("relative/one.obj") == "relative/one.obj"

    with tempfile.TemporaryDirectory() as d:
        root = Path(d) / "tool"
        nested = root / "private-location"
        for name in ("a", "b"):
            write(root, f"{name}.py", f"p = Path({nested.as_posix()!r}) / 'reports'\n")
        base = dict(tool_root=root, main_root=root.parent, reports_root=nested)
        as_dist = pa.Roots(**base, dist_root=nested)
        as_reports = pa.Roots(**base, dist_root=root / "another-location")
        with mock.patch.object(pa, "_make_sanitizer", wraps=pa._make_sanitizer) as make:
            for snapshot, label in ((as_dist, "<DIST>"), (as_reports, "<REPORTS>"),
                                    (as_dist, "<DIST>")):
                mp = pa.build_map(root, snapshot)
                assert not mp["parse_errors"]
                for name in ("a", "b"):
                    joins = mp["modules"][f"_rigcheck/{name}.py"]["raw_joins"]
                    assert len(joins) == 1 and label in joins[0]["expr"]
                    assert nested.as_posix() not in joins[0]["expr"]
            assert make.call_count == 3  # 每次真实扫描一次，而非每个文件或每个字面量一次
    return True


def test_raw_join_display_redacts_configured_root_spellings():
    """隐藏展示字段中的已知根，不改变规则、基线签名或去重口径。"""
    import ast
    from pathlib import PureWindowsPath
    from types import SimpleNamespace

    drive = PureWindowsPath(r"C:\people\O'Neil\reports")
    unc = PureWindowsPath(r"\\server\share\reports")
    braced = PureWindowsPath(r"C:\braced{root}\reports")
    drive_raw = str(drive) + "/mesh.json"
    drive_slash = drive.as_posix() + "/mesh.json"
    drive_with_both_quotes = str(drive) + '/quote"suffix'
    unc_raw = str(unc) + "/cache.json"
    unknown = "Z:/unconfigured/reports/public.json"
    formatted = braced.as_posix().replace("{", "{{").replace("}", "}}") + "/{item}"
    roots = SimpleNamespace(tool_root=braced, main_root=None, reports_root=drive,
                            dist_root=None, assets_root=unc, rel=lambda _: ".")
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        write(root, "demo.py",
              f"Path({drive_raw!r}); Path({drive_slash!r})\n"
              f"os.path.join({unc_raw!r}, 'index')\n"
              f"Path({drive_with_both_quotes!r})\n"
              f"Path({unknown!r})\n"
              f"p = f{formatted!r}\n")
        mp = pa.build_map(root, roots)
        assert not mp["parse_errors"], mp["parse_errors"]
        raw = mp["modules"]["_rigcheck/demo.py"]["raw_joins"]
        assert len(raw) == 6
        twins = [r for r in raw if r["line"] == 1]
        signature = "<Path>(" + repr("<REPORTS>/mesh.json") + ")"
        assert [r["signature"] for r in twins] == [signature, signature]
        assert all(ast.parse(r["expr"], mode="eval").body.args[0].value == "<REPORTS>/mesh.json"
                   for r in twins)
        assert all(r["literals"] == ["<REPORTS>/mesh.json"] for r in twins)
        assert "<ASSETS>" in raw[2]["expr"]
        assert raw[2]["literals"] == ["<ASSETS>/cache.json"]
        assert "<REPORTS>" in raw[3]["expr"] and "O'Neil" not in raw[3]["expr"]
        assert raw[4]["expr"] == f"Path({unknown!r})" and raw[4]["literals"] == [unknown]
        assert raw[5]["kind"] == "path_join_fstring"
        assert "<TOOL>/{item}" in raw[5]["expr"]
        assert raw[5]["literals"] == ["<TOOL>/"]
        aud = pa.audit_map(mp)
        assert pa.baseline_counts(aud)[f"_rigcheck/demo.py::raw-path-concat::{signature}"] == 2
        payload = json.dumps([mp, aud], ensure_ascii=False)
        assert all(piece not in payload for piece in ("people", "server", "braced"))
    return True


def test_unregistered_scripts_scanned():
    """registry 未收编的盘上脚本仍须进入路径体检，跳过目录仍排除。"""
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        build_repo(root)
        write(root, "legacy/deep/extra.py", "x = 1\n")
        write(root, "tests/test_hidden.py", "x = 1\n")
        old = sys.modules.get("registry")
        class _FakeRegistry:
            @staticmethod
            def script_paths(_root):
                return [Path(_root) / "alpha.py"]
        sys.modules["registry"] = _FakeRegistry
        try:
            mp = pa.build_map(root)
        finally:
            if old is None:
                sys.modules.pop("registry", None)
            else:
                sys.modules["registry"] = old
        assert "_rigcheck/legacy/deep/extra.py" in mp["modules"]
        assert "_rigcheck/tests/test_hidden.py" not in mp["modules"]
    return True


def test_manual_root_derivation_flagged():
    """模块级根变量被业务消费 / 运行语句内联推导必须被 audit 拦住；纯 sys.path 引导放行。"""
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        write(root, "paths_hash.py", "TOOL_REPO_ROOT = None\n")
        write(root, "pkg/bad.py", (
            "import os, sys\n"
            "_BOOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))\n"
            "sys.path.insert(0, _BOOT)\n"
            "ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))\n"
            "P = os.path.join(ROOT, 'configs', 'x.json')\n"
            "def runtime():\n"
            "    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))\n"
        ))
        write(root, "pkg/ok.py", (
            "import os, sys\n"
            "_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))\n"
            "sys.path.insert(0, _ROOT)\n"
            "from paths_hash import TOOL_REPO_ROOT\n"
            "P = TOOL_REPO_ROOT / 'configs' / 'x.json'\n"
        ))
        mp = pa.build_map(root)
        bad = mp["modules"]["_rigcheck/pkg/bad.py"]["manual_root_derivations"]
        ok = mp["modules"]["_rigcheck/pkg/ok.py"]["manual_root_derivations"]
        assert {r["kind"] for r in bad} == {"manual-root-assignment", "manual-root-inline"}
        assert ok == []
        aud = pa.audit_map(mp)
        flagged = [f["file"] for f in aud["findings"]
                   if f["rule"] == "manual-root-derivation"]
        assert "_rigcheck/pkg/bad.py" in flagged
        assert "_rigcheck/pkg/ok.py" not in flagged
    return True


def test_repo_root_not_derived_from_tool_parent():
    """主仓根必须来自 paths_hash，不允许业务脚本按 `ROOT = HERE.parent` 猜嵌套布局。"""
    import re
    pat = re.compile(r"^\s*(?:ROOT|ROOT_DEFAULT|REPO_ROOT|_RIG)\s*=\s*(?:HERE|REPO|AGENT_DIR)\.parent\b", re.M)
    bad = []
    for p in pa._iter_scripts(pa.HERE):
        text = p.read_text(encoding="utf-8", errors="ignore")
        if pat.search(text):
            bad.append(p.relative_to(pa.HERE).as_posix())
    assert not bad, f"仍有脚本用父目录推导主仓根：{bad[:10]}"
    return True


def test_repo_baseline_clean():
    """真身对照基线：新增路径债务会让测试直接红（不只靠手工跑 check）。"""
    assert pa.DEFAULT_BASELINE.is_file(), "missing path architecture baseline"
    mp = pa.build_map(pa.HERE)
    assert not mp["parse_errors"], mp["parse_errors"][:5]
    aud = pa.audit_map(mp)
    base = json.loads(pa.DEFAULT_BASELINE.read_text(encoding="utf-8"))
    res = pa.check_audit(aud, base)
    assert res["ok"], res["violations"][:5]
    return True


def test_root_entry_layout_refs_resolve():
    """根级入口 run.py 里的脚本路径必须指向当前分层布局，不能残留旧 glb/ 目录。"""
    from infrastructure.registry.run_runtime import HERE, _script
    src = (HERE / "run.py").read_text(encoding="utf-8")
    assert '"glb" / "glb_unpack.py"' not in src
    assert 'HERE / "glb" / "glb_tex_dump.py"' not in src
    assert (HERE / _script("glb_unpack")).is_file()
    assert (HERE / "tools" / "glb" / "glb_tex_dump.py").is_file()
    return True


def test_local_script_refs_resolve():
    """分层搬迁后，模块内 `HERE / "x.py"` / `os.path.join(HERE, "x.py")` 必须还能落到真文件。"""
    import ast
    import re
    skip = {"tests", "archive", "reports", ".git", "__pycache__", ".work"}
    bad = []
    for f in pa.HERE.rglob("*.py"):
        if any(part in skip for part in f.relative_to(pa.HERE).parts):
            continue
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
    return True


def test_guard_invokes_current_tool_repo():
    """guard 必须跑当前工具仓的 run.py，不能落到主仓里那份旧 _rigcheck 副本。"""
    from types import SimpleNamespace
    from infrastructure.lint import guard
    seen = []
    orig = guard.run_capture

    def fake(cmd, **kw):
        seen.append((cmd, kw.get("cwd")))
        return SimpleNamespace(returncode=0, stdout="OK", stderr="")

    guard.run_capture = fake
    try:
        guard.run(only={"entry"}, fast=True)
    finally:
        guard.run_capture = orig
    assert seen, "guard 没调用任何子命令"
    cmd, cwd = seen[0]
    assert str(pa.HERE / "run.py") in [str(x) for x in cmd], cmd
    assert cwd == guard.ROOT
    return True


def main():
    checks = [
        ("map_dependencies", test_map_dependencies),
        ("audit_duplicates_and_env", test_audit_duplicates_and_env),
        ("prose_and_regex_not_flagged", test_prose_and_regex_not_flagged),
        ("baseline_incremental_gate", test_baseline_incremental_gate),
        ("cli_roundtrip", test_cli_roundtrip),
        ("incomplete_path_scan", test_incomplete_path_scan_refuses_check_and_baseline),
        ("scan_local_sanitizer", test_path_sanitizer_reuses_scan_local_roots),
        ("raw_join_redaction", test_raw_join_display_redacts_configured_root_spellings),
        ("unregistered_scripts_scanned", test_unregistered_scripts_scanned),
        ("manual_root_derivation_flagged", test_manual_root_derivation_flagged),
        ("repo_root_not_derived_from_tool_parent", test_repo_root_not_derived_from_tool_parent),
        ("repo_baseline_clean", test_repo_baseline_clean),
        ("root_entry_layout_refs_resolve", test_root_entry_layout_refs_resolve),
        ("local_script_refs_resolve", test_local_script_refs_resolve),
        ("guard_invokes_current_tool_repo", test_guard_invokes_current_tool_repo),
    ]
    failed = 0
    for name, fn in checks:
        try:
            fn()
            print(f"PASS|{name}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"FAIL|{name}|{type(exc).__name__}: {exc}")
    print(f"{'PASS' if not failed else 'FAIL'}|{len(checks) - failed}/{len(checks)}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())