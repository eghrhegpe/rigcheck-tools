# -*- coding: utf-8 -*-
"""test_path_portability.py — 治理层两条「可移植性闸门」不许再绑死一台机器（R38-F10 / R38-F25）

**这两条的共同形状**：一条**为可移植性而设**的闸门，自己却把仓根写死成字面量；
或者扫描范围跟着 `--root` 走、**相对化基准不跟**。结果是换机/换盘后
「仓内绝对路径」全体漏检（或静默改错）——闸门在最需要它的时候不工作。

回归覆盖（都用**临时目录造一台假机器**，不碰真树）：

1. `toollint._repo_prefixes(root)` 从传入的 root 运行时算前缀，不是写死字面量；
2. `toollint.check_readout_abs_paths(root)` 在假仓根下抓得住「该仓的绝对路径」，
   且**不抓**另一个仓的绝对路径（仓外路径本就该保留绝对）；
3. `relocate_paths._in_repo(val, root)` / `_rel(val, root)` 按 root 判、按 root 相对化；
4. `relocate_paths.walk_transform(node, stats, root)` 在假仓根下把该仓路径改成相对路径。

跑法：`python _rigcheck/test_path_portability.py`（`run.py selftest` 会一起收）。
"""
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from tools.rig import relocate_paths  # noqa: E402
import toollint  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

FAILS = []


def ck(cond, msg):
    if cond:
        print(f"  ✓ {msg}")
    else:
        print(f"  ✗ {msg}")
        FAILS.append(msg)


def _mk_fake_repo(base: Path, name: str) -> Path:
    """造一台假机器：<base>/<name>/{_rigcheck/reports, 某资产/asset.json}。"""
    root = base / name
    (root / "_rigcheck" / "reports").mkdir(parents=True, exist_ok=True)
    (root / "某资产").mkdir(parents=True, exist_ok=True)
    return root


def test_repo_prefixes_runtime():
    print("· toollint._repo_prefixes 从 root 运行时算（不写死字面量）")
    with tempfile.TemporaryDirectory() as td:
        root = _mk_fake_repo(Path(td), "somewhere-else")
        slash, roots = toollint._repo_prefixes(root)
        ck(any("somewhere-else" in s for s in slash), f"前缀含仓名：{slash}")
        ck(all(s.endswith("/") for s in slash), "前缀带尾斜杠")
        ck(set(roots) <= set(s.rstrip("/") for s in slash), "整值 = 前缀去尾斜杠")
        # 换一台机器（不同目录名）必须给出不同前缀 —— 写死字面量时这条会红
        root2 = _mk_fake_repo(Path(td), "another-clone")
        slash2, _ = toollint._repo_prefixes(root2)
        ck(slash2 != slash, "换仓路径 ⇒ 前缀跟着变（原来写死 ⇒ 恒等）")


def test_abs_path_gate():
    print("· toollint.check_readout_abs_paths 按传入仓根判")
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        rootA = _mk_fake_repo(base, "repo-a")
        rootB = _mk_fake_repo(base, "repo-b")
        # A 仓的读数里写着一条 A 仓的绝对路径 + 一条别的仓的绝对路径
        absA = (rootA / "某资产" / "model.glb").as_posix()
        absB = (rootB / "某资产" / "model.glb").as_posix()
        (rootA / "_rigcheck" / "reports" / "r.json").write_text(
            json.dumps({"glb": absA, "other": absB}, ensure_ascii=False),
            encoding="utf-8")
        bad = toollint.check_readout_abs_paths(rootA)
        ck(any(absA.lower() in seg.lower() or "model.glb" in seg for _, _, seg in bad),
           f"抓到本仓绝对路径：{bad}")
        ck(not any("other" == "" for _ in bad) and len(bad) >= 1, "报出条数 ≥1")
        # 换到 B 仓视角：A 仓的路径就是仓外路径 ⇒ 不该报
        (rootB / "_rigcheck" / "reports" / "r.json").write_text(
            json.dumps({"glb": absA}, ensure_ascii=False), encoding="utf-8")
        badB = toollint.check_readout_abs_paths(rootB)
        ck(not badB, f"别仓路径在本仓视角下不算违规：{badB}")


def test_relocate_root_aware():
    print("· relocate_paths 的相对化基准跟着 --root 走")
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        rootA = _mk_fake_repo(base, "repo-a")
        rootB = _mk_fake_repo(base, "repo-b")
        absA = (rootA / "某资产" / "model.glb").as_posix()
        absB = (rootB / "某资产" / "model.glb").as_posix()

        ck(relocate_paths._in_repo(absA, rootA), "本仓路径判为仓内（root=repo-a）")
        ck(not relocate_paths._in_repo(absA, rootB), "别仓路径在 root=repo-b 视角下判为仓外")
        ck(relocate_paths._rel(absA, rootA) == "某资产/model.glb",
           f"按 root 相对化：{relocate_paths._rel(absA, rootA)}")
        ck(relocate_paths._rel(absB, rootA) == absB,
           "仓外路径保留绝对（不能相对化成悬空串）")

        node = {"a": absA, "b": absB, "c": [absA]}
        stats = {"hits": 0, "keys": {}}
        relocate_paths.walk_transform(node, stats, rootA)
        ck(stats["hits"] == 2, f"命中 2 处（只改本仓那两条）：{stats}")
        ck(node["a"] == "某资产/model.glb" and node["c"][0] == "某资产/model.glb",
           "改写结果正确")
        ck(node["b"] == absB, "仓外那条原样保留")

        # --root 端到端：拿 rootB 跑，rootB 仓内的绝对路径必须被改写（原先基准写死 ⇒ 0 处）
        # 用读数真实的紧凑形态写（relocate_paths 只改「往返一致」的文件，别的进 SKIP）
        tgt = rootB / "_rigcheck" / "reports" / "x.json"
        tgt.write_text(json.dumps({"glb": absB}, ensure_ascii=False, separators=(",", ":")),
                       encoding="utf-8")
        rc = relocate_paths.main(["--root", str(rootB), "--write",
                                  "--glob", "_rigcheck/reports/*.json"])
        ck(rc == 0, "relocate_paths 干跑返回 0")
        after = json.loads(tgt.read_text(encoding="utf-8"))
        ck(after["glb"] == "某资产/model.glb",
           f"--root 指向的仓内绝对路径被相对化：{after['glb']}")


def test_no_machine_bound_literals():
    """全量扫 `_rigcheck/*.py`：不许有「写死某台机器的绝对路径」的**代码字面量**。

    只看**代码里的字符串常量**（AST 取真字面量，注释与 docstring 里的路径示例不算），
    且只抓「指向本仓根」的形态（仓外绝对路径如 `C:/Windows/Fonts/…` 是系统事实，不算）。

    这条是 R38-F10 的复发防线：`bend_probe.py` 曾写死 `D:\\GameDev\\assets-3d-model\\_rigcheck`
    ⇒ 换机后脚本直接崩（比「闸门漏检」更硬的一种断链）。
    """
    print("· 全量扫工具脚本：不许写死本仓的绝对路径字面量")
    import ast

    here_root = Path(__file__).resolve().parent.parent
    root_marks = {here_root.name.lower()}
    bad = []
    for p in sorted(HERE.glob("*.py")):
        if p.name == "test_path_portability.py":
            continue
        try:
            tree = ast.parse(p.read_text(encoding="utf-8", errors="ignore"))
        except SyntaxError:
            continue
        for n in ast.walk(tree):
            if not (isinstance(n, ast.Constant) and isinstance(n.value, str)):
                continue
            s = n.value.replace("\\", "/")
            if not re.match(r"^[A-Za-z]:/", s):
                continue
            low = s.lower()
            if any(m in low for m in root_marks):
                bad.append(f"{p.name}:{n.lineno} {s[:60]}")
    ck(not bad, f"无写死本仓绝对路径的代码字面量（发现 {len(bad)}）"
                + ("：" + "；".join(bad[:5]) if bad else ""))


def main() -> int:
    ensure_utf8_stdio()   # 打印 ✓/✗ 撞 GBK 控制台会崩（docs/143 修复 #6）
    print("test_path_portability：治理层可移植性闸门回归")
    for fn in (test_repo_prefixes_runtime, test_abs_path_gate, test_relocate_root_aware,
               test_no_machine_bound_literals):
        fn()
    if FAILS:
        print(f"FAIL（{len(FAILS)} 项）")
        return 1
    print("PASS（治理层可移植性：仓根不写死 + --root 驱动相对化）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
