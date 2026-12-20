"""shared_check.py — 绑定阶段「共享脚本」体检（2026-12-10 医学生物阶段开工前）

为什么有它：绑定区（`.work/`）随时会被清空，而共享仓 `_rigcheck` 里的脚本有一批把
"输入/输出"默认指到 `.work/...` 或 `/tmp/...`。清空后这些脚本不是"报错"，而是
**静默写到新目录/读到空集**——和"筛到 0 个还静默通过"是同一类病。

三态（每项脚本一条）：
  · OK      —— 参数化：没有把 `.work/` 当默认值/必需输入
  · WARN    —— 只有 `/tmp` 默认（可用但不持久，建议 --out）
  · FAIL    —— 代码里把 `.work/...` 写成默认值或必需输入（清空即废）

用法: python _rigcheck/shared_check.py [--json out.json] [--strict]
退出码：0 无 FAIL；2 有 FAIL（便于接 CI/闸门）
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import write_json, run_capture, git_argv, py_argv  # noqa: E402
import registry  # noqa: E402  （族目录搬迁后统一走 find_script 解析：根→legacy→各族）
import argparse
import ast
import json
import subprocess
import sys
from pathlib import Path

HERE = TOOL_REPO_ROOT

# 绑定阶段核心：换资产（人形/鱼/鸟/四足/医学生物）都要用的那一套
CORE = [
    ("asset_precheck", "asset_precheck.py", "blender", "资产前置体检：骨/根/件/顶点/影响数（只数骨）"),
    ("source_scan", "tools/asset/source_scan.py", "py", "未绑定源网格全扫：连通块/边界/UV/skin 逐件登记"),
    ("rig_stub", "rig_stub.py", "blender", "无骨架时凭空生成基线骨架（biped/chain）+ 距离权重兜底"),
    ("tree_join", "tools/rig/rig_tree_join.py", "blender", "多根骨架并一棵：只动非承重根骨"),
    ("glb_export", "glb_export.py", "blender", "blend→glb（--all/--keep-all-bones）"),
    ("vrm_inject", "vrm_inject.py", "py", "VRM 注入：humanoid 子树承重 + 名字表 + spring 标签"),
    ("vrm_node_audit", "vrm_node_audit.py", "py", "导出件复判：节点/链/件数/humanoid 空骨"),
    ("skin_follow_check", "skin_follow_check.mjs", "node", "顶点世界位移：骨转了≠网格动了"),
    ("pose_pair_delta", "pose_pair_delta.py", "blender", "两份 blend 同姿态逐顶点差（裁权重代价）"),
    ("weight_prune4", "weight_prune4.py", "blender", "裁到 ≤4 骨影响（非骨组不动）"),
    ("rig_snapshot", "rig_snapshot.py", "blender", "骨架快照 dump/diff（--allow-add/--part/--bone）"),
    ("bind_gate", "bind_gate.py", "blender", "八闸判词（--tags 做豁免）"),
    ("chain_bones", "chain_bones.py", "blender", "建挂件链（--parent-auto/--expect-seg）"),
    ("chain_parent_audit", "chain_parent_audit.py", "blender", "父表断言 + 分叉脉冲（--tags 派生）"),
    ("runtime_swing", "runtime_swing.mjs", "node", "spring 逐帧甩测（轴×链×帧）"),
    ("runtime_accept", "tools/gate/runtime_accept.py", "py", "甩测判词派生（run/table）"),
    ("ref_static_check", "ref/ref_static_check.py", "blender", "参照静止位对齐"),
    ("pose_transfer", "pose_transfer.py", "blender", "参照姿态增量传递（dump/apply）"),
    ("weight_influence_audit", "weight_influence_audit.py", "blender", "影响数分布（只数骨）"),
    ("bone_tags", "bone_tags.py", "py", "标签表读写/过滤"),
    ("tex_relink", "tex_relink.py", "blender", "贴图按文件名补链 + pack + 缺图逐条报"),
    ("shared_check", "shared_check.py", "py", "共享体检：清空 .work 后这些脚本还能不能跑"),
]


def _doc_lines(tree):
    """docstring 覆盖的行：判"代码里的路径"时要把散文排掉。"""
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.body and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant) \
                    and isinstance(node.body[0].value.value, str):
                for i in range(node.body[0].lineno, (node.body[0].end_lineno or node.body[0].lineno) + 1):
                    out.add(i)
    return out


def _path_hits(path: Path):
    """代码里（非 docstring/注释）出现的 `.work/` 与 `/tmp/` 字面量。"""
    src = path.read_text(encoding="utf-8", errors="replace")
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return [], []
    doc = _doc_lines(tree)
    lines = src.splitlines()
    work, tmp = [], []
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.lineno not in doc:
            v = n.value
            if lines[n.lineno - 1].strip().startswith("#"):
                continue
            line_has_self_ok = "# self-ok:" in lines[n.lineno - 1]   # 检测器自身的匹配串
            if line_has_self_ok:
                continue
            if ".work/" in v:      # self-ok: 检测器自身的匹配串
                work.append((n.lineno, lines[n.lineno - 1].strip()[:100]))
            elif "/tmp/" in v or v.startswith("/tmp"):   # self-ok: 同上
                tmp.append((n.lineno, lines[n.lineno - 1].strip()[:100]))
    return work, tmp


def _resolve(fname):
    """CORE 表只写裸文件名；2026-12-12 分层后成员住在族目录里，统一由 registry 解析。"""
    return registry.find_script(HERE, fname)


def _rel(p):
    try:
        return p.relative_to(HERE).as_posix()
    except ValueError:
        return str(p)


def _tracked(fname):
    try:
        r = run_capture(git_argv(None, "ls-files", "--error-unmatch", fname), cwd=str(HERE), timeout=20)
        return r.returncode == 0
    except Exception:
        return None


def _help_ok(path, runner):
    """纯 py 的 CLI 冒烟：`-h` 必须 rc=0（bpy/node 脚本交给各自的 --help 约定，不在这里起）。"""
    if runner != "py":
        return None
    try:
        r = run_capture(py_argv(path, "-h"), timeout=60)
        return r.returncode == 0
    except Exception:
        return False


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default="")
    ap.add_argument("--strict", action="store_true", help="WARN 也算失败")
    a = ap.parse_args(argv)
    rows, fails, warns = [], 0, 0
    for name, fname, runner, purpose in CORE:
        p = _resolve(fname)
        if not p.exists():
            rows.append({"name": name, "file": fname, "verdict": "FAIL", "why": "文件不存在"})
            fails += 1
            continue
        rel = _rel(p)
        work, tmp = _path_hits(p)
        tracked = _tracked(rel)
        hv = _help_ok(p, runner)
        verdict, why = "OK", ""
        if work:
            verdict, why = "FAIL", "代码里 %d 处 `%s` 路径（清空即废）：%s" % (len(work), ".work/", work[0][1])  # self-ok: 提示文案
            fails += 1
        elif tmp:
            verdict, why = "WARN", "代码里 %d 处 `/tmp` 默认（不持久）：%s" % (len(tmp), tmp[0][1])
            warns += 1
        if tracked is False:
            verdict, why = "FAIL", "未入 git（共享仓里查不到，等于没抽）"
            fails += 1
        if hv is False:
            verdict, why = "FAIL", "`-h` 冒烟失败（CLI 已坏）"
            fails += 1
        rows.append({"name": name, "file": rel, "runner": runner, "purpose": purpose,
                     "verdict": verdict, "why": why, "tracked": tracked, "help_ok": hv,
                     "work_hits": len(work), "tmp_hits": len(tmp)})
    w = max(len(r["name"]) for r in rows)
    for r in rows:
        print("SHARED %-6s %-*s %-18s %s" % (r["verdict"], w, r["name"], r["file"], r["why"]))
    print("SHARED total=%d ok=%d warn=%d fail=%d" % (len(rows), sum(1 for r in rows if r["verdict"] == "OK"),
                                                     warns, fails))
    if a.json:
        write_json(Path(a.json), rows, indent=1)
    bad = fails + (warns if a.strict else 0)
    return 0 if bad == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
