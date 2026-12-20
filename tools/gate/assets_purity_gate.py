#!/usr/bin/env python
"""assets_purity_gate.py — 资源区纯度闸（防「绑定产物混进 rigcheck-assets」）

背景：资源区原先只靠 .gitignore 的目录黑名单 `**/绑定成品/` 拦绑定产物，
v17/v19/v20 用一个不在黑名单里的目录名 `绑定基线/` 就绕过去了（顺带让 ADR 把错落点写成了事实）。
本闸不看目录名，直接看字节内容。

规则（只读，不依赖 Blender / 第三方库）：
    F1  `.blend` 出现在资源区            → FAIL（工程源只属成品区 rigcheck-dist）
    F2  `.glb` 里 `skins[].joints` 非空   → FAIL（带骨骼 = 绑定产物）
        **例外**：路径含 `生成源（` 的件是 Tripo 出厂直出（自带骨架+动作），属不可变输入，记 INFO
    F3  `.glb` 里 JOINTS_0 无 skin        → FAIL（结构坏件，同 glb_gate 口径）
    I1  `.obj` / 无骨 `.glb` / `.fbx`      → 只统计（生成源，允许）

用法：
    python3 _rigcheck/tools/gate/assets_purity_gate.py [root] [--json out.json] [--quiet]
退码：有 FAIL → 1，无法读取暂存区 → 2，否则 0。
"""
import os as _boot_os, sys as _boot_sys  # noqa: E402  path bootstrap
_boot_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _boot_ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _boot_ROOT)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
import argparse, os, subprocess, sys
from pathlib import Path
_ROOT = str(TOOL_REPO_ROOT)
for _p in (os.path.dirname(os.path.abspath(__file__)),):
    if _p not in sys.path:
        sys.path.insert(0, _p)
from rigcheck_util import run_capture, write_json, git_argv, default_asset_root, REPO_ROOT  # noqa: E402  （读数落盘唯一写法：tmp+fsync+replace）
from core import glbchunk  # noqa: E402

SKIP_DIRS = {".git", "node_modules", "upstream", "__pycache__"}


def _read_glb_header(f):
    try:
        return glbchunk.read_stream_json(f)[0]
    except glbchunk.GlbStreamError as e:
        if e.code in ("bad_magic", "first_chunk_not_json"):
            return None
        raise


def read_glb_json(path):
    with open(path, "rb") as f:
        return _read_glb_header(f)


def _read_staged_glb(root, rel):
    # Inspect the blob being committed; stop reading after the JSON chunk,
    # rather than buffering the geometry/textures for every GLB.
    with subprocess.Popen(git_argv(root, "cat-file", "blob", ":" + rel),
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as p:
        try:
            return _read_glb_header(p.stdout)
        finally:
            if p.poll() is None:
                p.terminate()


def check_one(p, rel, *, glb_reader=read_glb_json):
    """单文件判定 → (统计键, fail 或 None)。目录扫描与 --staged 共用同一份判据。"""
    low = p.lower()
    if low.endswith(".blend"):
        return "blend", {"rule": "F1", "file": rel, "why": ".blend 不得进资源区"}
    if low.endswith(".obj"):
        return "obj", None
    if low.endswith(".fbx"):
        return "fbx", None
    if not low.endswith(".glb"):
        return None, None
    try:
        g = glb_reader(p)
    except Exception as e:                                  # 坏容器本身就是问题
        return "glb", {"rule": "F3", "file": rel, "why": f"GLB 解析失败: {e}"}
    if g is None:
        return "glb", {"rule": "F3", "file": rel, "why": "非 GLB 容器"}
    joints = sum(len(s.get("joints", [])) for s in g.get("skins", []))
    if joints and "生成源（" in rel:
        return "source_with_rig", None                      # Tripo 出厂直出：不可变输入
    if joints:
        return "glb", {"rule": "F2", "file": rel,
                       "why": f"带骨骼（skins={len(g.get('skins', []))}, joints={joints}）"}
    for m in g.get("meshes", []):
        for pr in m.get("primitives", []):
            if "JOINTS_0" in pr.get("attributes", {}):
                return "glb", {"rule": "F3", "file": rel, "why": "有 JOINTS_0 却无 skin"}
    return "glb_no_skin", None


def scan(root):
    fails, stats = [], {"obj": 0, "glb": 0, "glb_no_skin": 0, "fbx": 0, "blend": 0,
                        "source_with_rig": 0}
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if d not in SKIP_DIRS]
        for fn in fns:
            p = os.path.join(dp, fn)
            key, fail = check_one(p, os.path.relpath(p, root))
            if key:
                stats[key] = stats.get(key, 0) + 1
                if key in ("glb_no_skin", "source_with_rig"):
                    stats["glb"] += 1
            if fail:
                fails.append(fail)
    return fails, stats


def staged_files(root):
    """git 暂存区新增/修改（含改名后的新名）文件，NUL 分隔避免空格/中文路径踩坑。"""
    top = run_capture(git_argv(root, "rev-parse", "--show-toplevel"),
                      text=False, stderr=subprocess.DEVNULL, check=True).stdout
    if os.path.realpath(os.fsdecode(top.rstrip(b"\n"))) != os.path.realpath(root):
        raise ValueError("必须从资源仓根目录读取暂存区")
    raw = run_capture(git_argv(root, "diff", "--cached", "--name-only", "-z", "--diff-filter=ACMR", "--"), text=False,
                      stderr=subprocess.DEVNULL, check=True).stdout
    return [os.fsdecode(f) for f in raw.split(b"\0") if f]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root", nargs="?", default=str(
        default_asset_root(Path(REPO_ROOT))))
    ap.add_argument("--json")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--staged", action="store_true",
                    help="只判 git 暂存区里新增/修改的文件（pre-commit hook 用）")
    a = ap.parse_args()
    if a.staged:
        try:
            files = staged_files(a.root)
        except (OSError, ValueError, subprocess.CalledProcessError) as e:
            print(f"资源区纯度闸拒判：无法读取暂存区（{e}）", file=sys.stderr)
            return 2
        fails, stats = [], {"obj": 0, "glb": 0, "glb_no_skin": 0, "fbx": 0, "blend": 0,
                            "source_with_rig": 0, "staged": len(files)}
        for rel in files:
            key, fail = check_one(rel, rel, glb_reader=lambda path: _read_staged_glb(a.root, path))
            if key:
                stats[key] = stats.get(key, 0) + 1
                if key in ("glb_no_skin", "source_with_rig"):
                    stats["glb"] += 1
            if fail:
                fails.append(fail)
    else:
        fails, stats = scan(a.root)
    out = {"root": a.root, "stats": stats, "fails": fails, "ok": not fails}
    if a.json:
        write_json(a.json, out, indent=1)
    if not a.quiet:
        print(f"资源区纯度闸 {a.root}")
        print(f"  obj {stats['obj']} | glb {stats['glb']}（无骨 {stats['glb_no_skin']}）| "
              f"fbx {stats['fbx']} | blend {stats['blend']}")
        for f in fails[:20]:
            print(f"  FAIL [{f['rule']}] {f['file']} — {f['why']}")
        if len(fails) > 20:
            print(f"  … 另有 {len(fails)-20} 条")
        print("  结论:", "FAIL" if fails else "OK")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
