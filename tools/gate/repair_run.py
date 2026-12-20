# -*- coding: utf-8 -*-
"""tools/gate/repair_run.py — 修复执行器：真的跑一轮、重新判、写教训。

路由器（repair_router）只回答「下一步试哪条」，本层回答「试完到底有没有变好」。
两条判词、一个执行器都从外面注入，所以这层不依赖 Blender、可纯函数测：

    repair(asset, judge, execute, lessons_path=...)
        judge()      → skirt_eval 形状的判词 {"cards":[{name,state}...]}
        execute()    → 跑这条 route（子进程/bpy/任何东西），返回 {"rc": int, ...}

三条底线（tests/test_repair_run.py 钉住）：
    1) 只有判词全绿才叫 repaired：rc=0、工具说自己成功，都不算。
    2) 轮数到顶即停（默认取路由表的 max_rounds=4），失败资产不许留作交付。
    3) 执行 rc≠0 如实记 fail——吞掉就等于把「没跑起来」记成「修过了」。
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/gate)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.abspath(__file__)))  # noqa: E402
from proc_io import read_json, run_capture, py_argv  # noqa: E402


from pathlib import Path

from tools.weight import repair_router as router
CARD_SIG = dict(router.CARD_SIG)


def _sigs(ev, mapping) -> list:
    out = []
    for c in (ev or {}).get("cards") or []:
        if c.get("state") == "FAIL":
            sig = mapping.get(c.get("name"))
            if sig and sig not in out:      # G6/G6t 同签名只排一次队
                out.append(sig)
    return out


def repair(asset: str, judge, execute, lessons_path=None, signatures=None,
           max_rounds=None, routes_path=None) -> dict:
    mapping = dict(CARD_SIG, **(signatures or {}))
    limit = int(max_rounds if max_rounds is not None
                else router.table(routes_path).get("max_rounds", 4))
    hist = []
    lp = Path(lessons_path) if lessons_path else None
    learned = router.lessons(lp) if lp else []
    rounds = 0

    while True:
        ev = judge()
        sigs = _sigs(ev, mapping)
        if not sigs:
            status = "clean" if rounds == 0 else "repaired"
            return {"status": status, "reason": None, "asset": asset, "rounds": rounds,
                    "history": hist, "banned": router.banned_families(hist)}
        if rounds >= limit:
            return {"status": "refused", "reason": "rounds_exhausted", "asset": asset,
                    "rounds": rounds, "history": hist,
                    "banned": router.banned_families(hist)}

        sig = sigs[0]
        p = router.plan(sig, history=hist, lessons=learned, path=routes_path)
        if p["status"] == "refuse":
            return {"status": "refused", "reason": p["reason"], "asset": asset,
                    "rounds": rounds, "history": hist, "banned": p["banned"]}
        route = p["route"]
        if route.get("needs_human"):
            return {"status": "needs_human", "reason": "manual_route", "asset": asset,
                    "rounds": rounds, "history": hist,
                    "route": route["id"], "signature": sig}

        res = execute(route, asset) or {}
        rc = int(res.get("rc", 0) or 0)
        # 跑完立刻重判：这条签名还红不红，才是"有没有修好"的唯一依据
        after = judge()
        still = sig in _sigs(after, mapping)
        entry = {"asset": asset, "signature": sig, "route": route["id"],
                 "round": rounds, "result": "fail" if (still or rc != 0) else "pass",
                 "rc": rc, "note": (res.get("stdout") or res.get("note") or "").strip()[-120:],
                 "tier": after.get("tier")}
        hist.append(entry)
        if lp:
            router.record(lp, entry)
        learned = router.lessons(lp) if lp else learned
        rounds += 1


def from_json(path, key="cards"):
    """真判词适配器：每轮重读判词 JSON（工具跑完会改写它）。

    形状与 skirt_eval.judge() 输出一致：{"cards":[{name,state}...]}；
    也接受 {"verdict":{"cards":...}}。文件不在 → 直接炸，不返回空判词
    （空判词会被当成「全绿」，等于把没判过的资产放行）。
    """
    def judge():
        import json
        raw = Path(path).read_text(encoding="utf-8")
        d = json.loads(raw)
        if key and key in d:
            cards = d[key]
        elif isinstance(d.get("verdict"), dict) and "cards" in d["verdict"]:
            cards = d["verdict"]["cards"]
        else:
            cards = d.get("cards") or []
        return {"level": d.get("level") or (d.get("verdict") or {}).get("level"),
                "cards": cards}
    return judge


def _expand(argv, route, asset):
    out = []
    for a in argv or []:
        out.append(str(a).replace("{blend}", str(asset)).replace("{asset}", str(asset)))
    return out


# bpy 模块没有 blender -b，所以先开档再跑脚本；脚本仍按 sys.argv 收自己的参数
_BPY_WRAP = ("import bpy, sys, runpy;"
             "sp = sys.argv[1]; tool = sys.argv[2];"
             "bpy.ops.wm.open_mainfile(filepath=sp);"
             "sys.path.insert(0, __import__('os').path.dirname(tool));"
             "sys.argv = [tool] + sys.argv[3:];"
             "runpy.run_path(tool, run_name='__main__')")


def bpy_executor(tool_root=None, python=None, timeout=1800,
                 default_argv=("--blend", "{blend}"), open_blend=True):
    """Blender 执行器：按本仓约定跑 bpy 脚本（不是 blender -b，是 bpy python）。

    各工具 CLI 不统一（有的 parse_kv_argv 收 key=value，有的 argparse 收 --flag），
    所以 argv 由 route.action.argv 提供，执行器只做 {blend}/{asset} 替换。
    """
    import subprocess
    root = Path(tool_root or Path(__file__).resolve().parents[2])
    python = python or _rc_os.environ.get("BPY_PYTHON") or _rc_sys.executable

    def execute(route, asset):
        act = route.get("action") or {}
        tool = act.get("tool")
        if not tool:
            return {"rc": 3, "note": "该 route 没有可执行动作（manual？）"}
        path = root / tool
        if not path.is_file():
            return {"rc": 3, "note": "工具不存在：%s" % path}
        argv = _expand(act.get("argv") or default_argv, route, asset)
        if open_blend:
            cmd = [python, "-c", _BPY_WRAP, str(asset), str(path), *argv]
        else:
            cmd = [python, str(path), *argv]      # 纯 Python 工具/测试替身
        p = run_capture(cmd, timeout=timeout)
        return {"rc": p.returncode, "stdout": (p.stdout or "")[-400:],
                "stderr": (p.stderr or "")[-400:]}
    return execute


def subprocess_executor(tool_root=None, extra_args=None, timeout=600):
    """真实执行器：把 route 的 tool 当子进程跑，rc 原样带回。

    刻意不吞输出：stdout/stderr 末 400 字回传给调用方写进 lessons——
    「工具说它成功了但 rc≠0」这种矛盾必须在账上留痕。
    工具不存在 → rc=3（不是 0），否则等于把「没跑」记成「修过」。
    """
    import subprocess, sys
    root = Path(tool_root or Path(__file__).resolve().parents[2])
    extra = list(extra_args or [])

    def execute(route, asset):
        tool = (route.get("action") or {}).get("tool")
        if not tool:
            return {"rc": 3, "note": "该 route 没有可执行动作（manual？）"}
        path = root / tool
        if not path.is_file():
            return {"rc": 3, "note": "工具不存在：%s" % path}
        p = run_capture(py_argv(path, asset, *extra), timeout=timeout)
        return {"rc": p.returncode, "stdout": (p.stdout or "")[-400:],
                "stderr": (p.stderr or "")[-400:]}
    return execute


def island_candidate(route, asset, output_dir, *, timeout=300):
    """生成待复核的 .blend 和报告；不替换源件，也不产生 repaired 判词。"""
    from tempfile import TemporaryDirectory
    from infrastructure.registry import blender_path

    tool = "mesh/mesh_fix_tiny_islands.py"
    if (route.get("id"), (route.get("action") or {}).get("tool")) != ("skirt.tear.islands", tool):
        raise ValueError("目前只有裙片碎面清理支持单独生成候选")
    src = Path(asset).resolve()
    dst = Path(output_dir).absolute()
    if src.suffix.lower() != ".blend" or not src.is_file():
        raise ValueError("需要存在的 .blend 源件")
    if dst.exists() or dst.is_symlink() or not dst.parent.is_dir():
        raise ValueError("候选目录必须不存在，且其上级目录必须存在")
    blender = blender_path.try_find()
    if not blender:
        raise ValueError("找不到 Blender；请设置 RIGCHECK_BLENDER")
    root = Path(__file__).resolve().parents[2]

    # 暂存目录与最终目录同级，保留 Blender 另存时对相对资源路径的重映射。
    with TemporaryDirectory(prefix=".repair-", dir=dst.parent) as temp:
        candidate = Path(temp) / "candidate.blend"
        report = Path(temp) / "report.json"
        cmd = blender_path.blender_argv(
            blender, root / tool, "--out", candidate, "--json", report,
            blend=src, factory_startup=True, exit_code=2,
        )
        p = run_capture(cmd, timeout=timeout)
        if p.returncode != 0:
            raise ValueError(f"Blender 执行失败 (rc={p.returncode})：{(p.stderr or p.stdout or '')[-600:]}")
        if not candidate.is_file() or not report.is_file():
            raise ValueError("Blender 未同时生成候选和报告")
        stats = read_json(report)
        if not isinstance(stats, dict) or stats.get("guard_rejected"):
            raise ValueError(f"清理闸未通过：{stats.get('guard_rejected') if isinstance(stats, dict) else '报告无效'}")
        faces_removed = stats.get("faces_removed")
        if type(faces_removed) is not int or faces_removed < 0:
            raise ValueError("报告缺少有效的实际删除面数")
        if faces_removed == 0:
            return {"status": "no_change", "route": route["id"]}
        dst.mkdir(exist_ok=False)
        candidate.rename(dst / candidate.name)
        report.rename(dst / report.name)
    return {"status": "candidate", "route": route["id"], "faces_removed": faces_removed,
            "blend": str(dst / candidate.name), "report": str(dst / report.name)}


def main(argv=None) -> int:
    """默认只看路由；显式指定输入和新目录才生成待复核的碎面清理候选。"""
    import argparse, json, sys
    from subprocess import TimeoutExpired

    ap = argparse.ArgumentParser(prog="tools/gate/repair_run.py", description="修复路由及候选")
    ap.add_argument("signature", nargs="?")
    ap.add_argument("--lessons", default="")
    ap.add_argument("--blend", help="生成候选时使用的 .blend 源件")
    ap.add_argument("--candidate-dir", help="不存在的输出目录；不会覆盖源件")
    a = ap.parse_args(argv)
    if not a.signature:
        print("用法：python3 tools/gate/repair_run.py skirt.drag")
        return 2
    if bool(a.blend) != bool(a.candidate_dir):
        ap.error("--blend 与 --candidate-dir 必须同时给出")
    les = router.lessons(a.lessons) if a.lessons else []
    plan = router.plan(a.signature, lessons=les)
    if a.candidate_dir:
        try:
            plan = island_candidate(plan.get("route") or {}, a.blend, a.candidate_dir)
        except (OSError, TimeoutExpired, ValueError) as exc:
            print(str(exc), file=sys.stderr)
            return 2
    print(json.dumps(plan, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    raise SystemExit(main())
