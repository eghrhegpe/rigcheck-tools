"""spring_probe.py — VRM SpringBone 探针：纯 Python 解析层 + node 无头运行时测量（docs/1114）。

两层分工（与 T5 可行性验证同口径，docs/1114）：

* **解析层（不开 node，纯 Python 读 GLB JSON chunk）**：humanoid 命中骨数；spring
  链数 / 每链 joint 数 / 逐 joint 参数（stiffness、dragForce、gravityPower、
  gravityDir、hitRadius）；collider 数与分组。
* **运行时层（调无头 node + three/@pixiv/three-vrm，不引 GPU/渲染）**：固定步长
  N 帧（默认 180 = 静止 60 + 阶跃 120），驱动骨绕 Z 阶跃指定角度，逐帧记录 tip
  世界坐标；输出垂落 mm（3D 与 Y 向）、阶跃后最大位移 mm、峰值帧、相对 rigid
  参考轨的超调 mm、稳定帧 / 收敛帧。

node 依赖解析顺序：`--node-modules` 参数 → 环境变量 `RIGCHECK_SPRING_NODE_MODULES`
→ 默认 `<repo>/.work/spring_node_deps/node_modules`。找不到时给明确报错与安装命令，
不静默失败；**node_modules 不入库**（`.work/` 已被 gitignore）。

跑法：
    # 只解析（不开 node）
    python _rigcheck/spring_probe.py <x.vrm.glb>
    # 跑运行时测量（需先装好 three + @pixiv/three-vrm）
    python _rigcheck/spring_probe.py <x.vrm.glb> --run --json spring.json
    python _rigcheck/run.py spring <x.vrm.glb> [--run] [--tip hair_3] [--out r.json]

依赖安装（node_modules 装在仓内 .work，不入库）：
    mkdir -p .work/spring_node_deps && npm --prefix .work/spring_node_deps \
        install three@0.187.0 @pixiv/three-vrm@3.6.1

退出码：0 读数正常；1 node 运行时失败；2 用法错误 / 依赖缺失 / 文件坏了。
"""
from __future__ import annotations
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import write_json, run_capture  # noqa: E402
from paths_hash import REPO_ROOT, TOOL_REPO_ROOT  # noqa: E402  主仓/工具仓根唯一来源
from core import glbchunk  # noqa: E402

import argparse
import json
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

REV = 1

HERE = TOOL_REPO_ROOT
DEFAULT_MODULES = REPO_ROOT / ".work" / "spring_node_deps" / "node_modules"
NODE_SCRIPT = HERE / "spring_node" / "measure.mjs"

# 与 measure.mjs 同口径的 humanoid 必需骨（VRM 1.0 最小集）。
REQUIRED_BONES = [
    "hips", "spine", "head",
    "leftUpperLeg", "leftLowerLeg", "leftFoot",
    "rightUpperLeg", "rightLowerLeg", "rightFoot",
    "leftUpperArm", "leftLowerArm", "leftHand",
    "rightUpperArm", "rightLowerArm", "rightHand",
]

DEFAULT_STATIC_FRAMES = 60
DEFAULT_STEP_FRAMES = 120
DEFAULT_STEP_DEG = 20.0
DEFAULT_DT = 1.0 / 60.0

INSTALL_CMD = (
    "mkdir -p .work/spring_node_deps && npm --prefix .work/spring_node_deps "
    "install three@0.187.0 @pixiv/three-vrm@3.6.1"
)


class SpringProbeError(Exception):
    """用法错误 / 依赖缺失 / node 运行时失败（退出码 2 或 1，按调用方分）。"""


# ─────────────────────────────────────────────────────────────────────────────
# 纯 Python 解析层
# ─────────────────────────────────────────────────────────────────────────────

def read_glb_doc(glb: str | Path) -> dict:
    """读 GLB JSON chunk（容器解析统一走 glbchunk.load_bytes）。"""
    p = Path(glb)
    data = p.read_bytes()
    if len(data) < 20 or data[:4] != b"glTF":
        raise SpringProbeError(f"不是 GLB：{p}")
    version = struct.unpack_from("<I", data, 4)[0]
    if version != 2:
        raise SpringProbeError(f"只认 GLB v2，收到 version={version}：{p}")
    try:
        return glbchunk.load_bytes(data, p)[0]
    except (ValueError, UnicodeDecodeError) as e:
        raise SpringProbeError(f"GLB JSON chunk 解析失败：{p}（{e}）") from e


def _node_name(nodes: list[dict], idx) -> str | None:
    if isinstance(idx, int) and 0 <= idx < len(nodes):
        return nodes[idx].get("name")
    return None


def parse_vrm(glb: str | Path) -> dict:
    """解析层读数：humanoid 命中 / spring 链与逐节参数 / collider 与分组。"""
    doc = read_glb_doc(glb)
    nodes = doc.get("nodes") or []
    ext = doc.get("extensions") or {}

    vrm_ext = ext.get("VRMC_vrm") or ext.get("VRM") or {}
    human_bones = (vrm_ext.get("humanoid") or {}).get("humanBones") or {}
    bone_hits = [
        {"bone": name, "hit": name in human_bones}
        for name in REQUIRED_BONES
    ]
    hit_count = sum(b["hit"] for b in bone_hits)

    sb = ext.get("VRMC_springBone") or {}
    chains = []
    for sp in sb.get("springs") or []:
        joints = []
        for j in sp.get("joints") or []:
            joints.append({
                "node": j.get("node"),
                "name": _node_name(nodes, j.get("node")),
                "stiffness": j.get("stiffness"),
                "dragForce": j.get("dragForce"),
                "gravityPower": j.get("gravityPower"),
                "gravityDir": j.get("gravityDir", [0, -1, 0]),
                "hitRadius": j.get("hitRadius"),
            })
        chains.append({
            "name": sp.get("name"),
            "jointCount": len(joints),
            "joints": joints,
            "colliderGroups": sp.get("colliderGroups") or [],
        })

    colliders = []
    for c in sb.get("colliders") or []:
        colliders.append({
            "node": c.get("node"),
            "name": _node_name(nodes, c.get("node")),
            "shape": c.get("shape"),
        })
    collider_groups = []
    for g in sb.get("colliderGroups") or []:
        collider_groups.append({
            "name": g.get("name"),
            # VRM 1.0 规范里 colliders 是**索引数组**（int），旧导出器写过 {"collider": i}
            # 的字典形态；两种都要认，否则带 collider 的件一解析就 AttributeError（2026-12-11）。
            "colliders": [
                colliders[_ci]["name"]
                if isinstance(_ci, int) and 0 <= _ci < len(colliders)
                else None
                for _ci in (
                    (ref if isinstance(ref, int) else ref.get("collider"))
                    for ref in (g.get("colliders") or [])
                )
            ],
        })

    return {
        "file": str(Path(glb).name),
        "humanoid": {
            "requiredTotal": len(REQUIRED_BONES),
            "hitCount": hit_count,
            "bones": bone_hits,
        },
        "spring": {
            "chainCount": len(chains),
            "jointCount": sum(c["jointCount"] for c in chains),
            "chains": chains,
            "colliderCount": len(colliders),
            "colliders": colliders,
            "colliderGroups": collider_groups,
        },
    }


# ─────────────────────────────────────────────────────────────────────────────
# node 运行时层
# ─────────────────────────────────────────────────────────────────────────────

def resolve_node_modules(cli_arg: str | Path | None = None) -> Path:
    """三级回退找 node_modules：参数 → 环境变量 → 仓内默认 .work 路径。"""
    if cli_arg:
        candidate = Path(cli_arg)
    elif os.environ.get("RIGCHECK_SPRING_NODE_MODULES"):
        candidate = Path(os.environ["RIGCHECK_SPRING_NODE_MODULES"])
    else:
        candidate = DEFAULT_MODULES
    three = candidate / "three"
    vrm = candidate / "@pixiv" / "three-vrm"
    if not (three.is_dir() and vrm.is_dir()):
        raise SpringProbeError(
            f"找不到 spring node 依赖（three / @pixiv/three-vrm）：{candidate}\n"
            f"  解析顺序：--node-modules 参数 → RIGCHECK_SPRING_NODE_MODULES 环境变量 → "
            f"默认 {DEFAULT_MODULES}\n"
            f"  安装：{INSTALL_CMD}"
        )
    return candidate


def _resolve_node() -> str:
    env_bin = os.environ.get("RIGCHECK_SPRING_NODE") or os.environ.get("NODE_BIN")
    if env_bin and os.path.exists(env_bin):
        return env_bin
    found = shutil.which("node")
    if found:
        return found
    raise SpringProbeError("PATH 上找不到 node（可用 RIGCHECK_SPRING_NODE/NODE_BIN 指定可执行文件）")


def run_runtime(
    glb: str | Path,
    *,
    tip: str = "",
    all_tips: bool = False,
    drive_bone: str = "hips",
    static_frames: int = DEFAULT_STATIC_FRAMES,
    step_frames: int = DEFAULT_STEP_FRAMES,
    step_deg: float = DEFAULT_STEP_DEG,
    dt: float = DEFAULT_DT,
    node_modules: str | Path | None = None,
    verbose: bool = False,
) -> dict:
    """调无头 node 跑固定步长扫描，返回 measure.mjs 的整份 JSON 读数。"""
    if not NODE_SCRIPT.is_file():
        raise SpringProbeError(f"找不到 node 测量脚本：{NODE_SCRIPT}")
    modules = resolve_node_modules(node_modules)
    cmd = [
        _resolve_node(), str(NODE_SCRIPT),
        "--glb", str(Path(glb).resolve()),
        "--modules", str(modules),
        "--drive-bone", drive_bone,
        "--static-frames", str(int(static_frames)),
        "--step-frames", str(int(step_frames)),
        "--step-deg", str(float(step_deg)),
        "--dt", str(float(dt)),
    ]
    if tip:
        cmd += ["--tip", tip]
    if all_tips:
        cmd += ["--all-tips"]
    if verbose:
        print("  $ " + " ".join(cmd), file=sys.stderr)
    proc = run_capture(cmd)
    if proc.returncode != 0:
        tail = (proc.stderr or "").strip().splitlines()[-12:]
        raise SpringProbeError(
            f"node 测量失败（rc={proc.returncode}）：\n" + "\n".join("    " + x for x in tail)
        )
    try:
        return json.loads(proc.stdout)
    except ValueError as e:
        raise SpringProbeError(f"node 输出不是合法 JSON：{e}") from e


# ─────────────────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────────────────

def _print_parse(report: dict) -> None:
    p = report["parse"]
    h = p["humanoid"]
    print(f"  humanoid 命中 {h['hitCount']}/{h['requiredTotal']}")
    s = p["spring"]
    print(f"  spring 链 {s['chainCount']}（joints {s['jointCount']}）；"
          f"collider {s['colliderCount']}（组 {len(s['colliderGroups'])}）")
    for c in s["chains"]:
        names = [j["name"] for j in c["joints"]]
        j0 = c["joints"][0] if c["joints"] else {}
        print(f"    链 {c['name'] or '—'}：{names}")
        print(f"      stiffness={j0.get('stiffness')} dragForce={j0.get('dragForce')} "
              f"gravityPower={j0.get('gravityPower')} gravityDir={j0.get('gravityDir')} "
              f"hitRadius={j0.get('hitRadius')}")


def _print_per_tip(report: dict) -> None:
    rows = (report.get("runtime") or {}).get("perTip") or []
    if not rows:
        return
    rows = sorted(rows, key=lambda r: -abs(r.get("overshootVsRigidMm") or 0))
    print("    逐链（按超 rigid 降序）：链 / 节 / 垂落mm / 阶跃mm / 超rigid mm / "
          "稳定帧 / 残余mm")
    for r in rows:
        print("      %-14s %d  %7.2f  %8.2f  %8.2f  %6s  %7.2f"
              % (r.get("chain") or r.get("tip"), r.get("jointCount") or 0,
                 r.get("droopMm") or 0, r.get("stepMaxDispMm") or 0,
                 r.get("overshootVsRigidMm") or 0, r.get("settleFrame"),
                 r.get("finalResidualVsRigidMm") or 0))


def _print_runtime(report: dict) -> None:
    rt = report.get("runtime") or {}
    m = rt.get("metrics") or {}
    cfg = report.get("config") or {}
    print(f"  运行时：{cfg.get('totalFrames')} 帧（静止 {cfg.get('staticFrames')} + "
          f"阶跃 {cfg.get('stepFrames')}），dt={cfg.get('dt'):.5f}s，"
          f"{cfg.get('driveBone')} 阶跃 {cfg.get('stepDeg')}°，tip={cfg.get('tip')}")
    print(f"    垂落 3D {m.get('droopMm', 0):.2f} mm；Y 向 {m.get('droopYMm', 0):.2f} mm")
    print(f"    阶跃最大位移 {m.get('stepMaxDispMm', 0):.2f} mm @ 帧 {m.get('stepPeakFrame')}")
    print(f"    超 rigid 参考 {m.get('overshootVsRigidMm', 0):.2f} mm；"
          f"稳定帧 {m.get('settleFrame')}；收敛帧 {m.get('lagSettleFrame')}")


def build_report(glb: Path, *, run: bool, tip: str, drive_bone: str, all_tips: bool = False,
                 static_frames: int, step_frames: int, step_deg: float, dt: float,
                 node_modules: str | None, verbose: bool) -> dict:
    report: dict = {"rev": REV, "file": str(glb), "parse": parse_vrm(glb)}
    if run:
        runtime = run_runtime(
            glb, tip=tip, all_tips=all_tips, drive_bone=drive_bone,
            static_frames=static_frames, step_frames=step_frames,
            step_deg=step_deg, dt=dt, node_modules=node_modules, verbose=verbose,
        )
        report["node"] = runtime.get("version")
        report["config"] = runtime.get("config")
        report["runtime"] = runtime.get("runtime")
        report["nodeParse"] = runtime.get("parse")
    return report


def main(argv: list[str] | None = None) -> int:
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()  # GBK 控制台/管道下 print ✓⚠→/× 不抛 UnicodeEncodeError（docs/143 #6）
    ap = argparse.ArgumentParser(
        prog="spring_probe.py",
        description="VRM SpringBone 探针：纯 Python 解析 humanoid/spring/collider；"
                    "--run 调无头 node 测垂落/阶跃位移/超调/收敛（docs/1114）",
        epilog="依赖安装（node_modules 不入库）：" + INSTALL_CMD,
    )
    ap.add_argument("glb", help="输入 .vrm.glb / .glb 文件")
    ap.add_argument("--run", action="store_true",
                    help="跑 node 运行时测量（默认只做纯 Python 解析，不开 node）")
    ap.add_argument("--tip", default="", help="tip 节点名（默认取首链末节 joint）")
    ap.add_argument("--drive-bone", default="hips", help="阶跃驱动骨（默认 hips）")
    ap.add_argument("--static-frames", type=int, default=DEFAULT_STATIC_FRAMES,
                    help=f"静止帧数（默认 {DEFAULT_STATIC_FRAMES}）")
    ap.add_argument("--step-frames", type=int, default=DEFAULT_STEP_FRAMES,
                    help=f"阶跃后帧数（默认 {DEFAULT_STEP_FRAMES}）")
    ap.add_argument("--step-deg", type=float, default=DEFAULT_STEP_DEG,
                    help=f"驱动骨绕 Z 阶跃角（默认 {DEFAULT_STEP_DEG}°）")
    ap.add_argument("--dt", type=float, default=DEFAULT_DT,
                    help=f"固定步长秒（默认 1/60）")
    ap.add_argument("--node-modules", default="",
                    help="node_modules 目录（优先级高于环境变量与默认 .work 路径）")
    ap.add_argument("--all-tips", action="store_true",
                    help="同时测所有 spring 链梢（逐链读数，输出 perTip）")
    ap.add_argument("--json", dest="json_out", default="", help="结构化读数落盘 JSON 路径")
    ap.add_argument("--out", dest="out", default="", help="同 --json（机读读数落盘路径）")
    ap.add_argument("-v", "--verbose", action="store_true", help="打印 node 调用命令")
    a = ap.parse_args(argv)

    glb = Path(a.glb)
    if not glb.is_file():
        print(f"用法错误：找不到 {glb}", file=sys.stderr)
        return 2
    if glb.suffix.lower() not in (".glb", ".vrm"):
        print(f"用法错误：只认 .glb/.vrm，收到 {glb.name}", file=sys.stderr)
        return 2

    try:
        report = build_report(
            glb, run=a.run, tip=a.tip, all_tips=a.all_tips, drive_bone=a.drive_bone,
            static_frames=a.static_frames, step_frames=a.step_frames,
            step_deg=a.step_deg, dt=a.dt,
            node_modules=a.node_modules or None, verbose=a.verbose,
        )
    except SpringProbeError as e:
        print(f"× {e}", file=sys.stderr)
        return 1 if a.run else 2

    out_path = a.json_out or a.out
    if out_path:
        write_json(Path(out_path), report, indent=1)

    print(f"== SpringBone 探针 {glb.name} (rev {REV}) ==")
    _print_parse(report)
    if a.run:
        _print_runtime(report)
        _print_per_tip(report)
        if out_path:
            print(f"  读数 → {out_path}")
    elif out_path:
        print(f"  解析读数 → {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
