# -*- coding: utf-8 -*-
"""rig_task.py — 给一个资产出「任务卡」：现在在哪个阶段、卡在哪、下一步跑什么

    python3 _rigcheck/run.py task rigcheck-dist/千恋万花-丛雨
    python3 _rigcheck/run.py task --all

为什么要有（docs/792）：60+ 子命令、20+ 判据散在各处，人每次都要自己拼「现在该干什么」。
任务卡把「阶段 → 阻塞 → 下一步命令 → 验收命令 → 识图要求」固化成一张纸，
不再靠记忆决定先跑 splitgate 还是先跑 cover。
"""
import json
import sys

from rigcheck_util import ensure_utf8_stdio, probe_failed_poses
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from rigcheck_util import BIND_STAGE_NAMES, motion_smoke_ok
STAGES = list(BIND_STAGE_NAMES)   # 阶段名唯一来源（docs/817）


def _load(p):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def card(asset_dir: Path, reports: Path | None = None, root: Path | None = None) -> dict:
    reports = reports or (Path(__file__).resolve().parent / "reports")
    root = root or Path(__file__).resolve().parent.parent   # 证据里相对路径的解析根（仓根）
    a = _load(asset_dir / "asset.json")
    split = _load(reports / "split" / f"{asset_dir.name}.json")
    gate = _load(reports / "split_gate" / f"{asset_dir.name}.json")
    blends = sorted(asset_dir.rglob("*.blend"))
    glbs = sorted(asset_dir.rglob("*.glb"))
    limits = (a or {}).get("known_limits") or []
    checks = (a or {}).get("checks") or {}

    stage, blocker, todo, verify = "S1 素材（生成侧）", [], [], []
    if not a:
        blocker.append("无 asset.json（还是素材，没进流水线）")
        todo.append("python3 _rigcheck/run.py where <path>   # 先看盘上有什么")
    else:
        stage = "S6 交付"
        sg = (gate or {}).get("verdict")
        sp = (split or {}).get("verdict")
        if sg in ("SPLIT_FAIL", "SPLIT_FAIL_REGEN", "MONOLITH") or sp in (
                "SPLIT_FAIL", "SPLIT_FAIL_REGEN", "MONOLITH"):
            stage = "U1 绑定前检查"
            codes = [c.get("msg", "") for c in (gate or {}).get("codes", [])[:3]]
            detail = "；".join(codes) if codes else "只读了 split 读数（未跑 splitgate）"
            blocker.append(f"拆件门禁 {sg or sp}：{detail}")
            if (sg or sp) == "SPLIT_FAIL_REGEN":
                blocker.append("这形态拆不开/有拓扑洞：回生成端改设定图重出，别硬拆（docs/1003）")
            todo.append("python3 _rigcheck/run.py splitgate <blend>   # 六条判据 G1–G6")
            if not isinstance(checks.get("s3gate"), dict):
                blocker.append("白模体检证据缺失（checks.s3gate 未登记）")
                todo.insert(0, "python3 _rigcheck/run.py s3gate <obj|glb> --bind-intent bind --json reports/s3gate/<件名>.json")
            verify.append("splitgate → SPLIT_PASS 后再进 U2 绑骨")
        elif not blends:
            stage = "U2 绑骨"
            blocker.append("没有 .blend 工程源")
        else:
            dp = (checks.get("deform_probe") or {})
            failed = probe_failed_poses(dp)
            if not (a.get("rig") or {}).get("joints"):
                stage = "U2 绑骨"
                blocker.append("asset.json 里没有 rig.joints：还没绑或没登记")
            elif failed:
                stage = "U2 绑权"
                blocker.append(f"单骨姿态判坏 {failed}/{dp.get('poses_run')} "
                               f"（{failed / max(1, dp.get('poses_run')):.0%}）")
                todo.append("python3 _rigcheck/run.py cover --blend <blend> --radius 40 --isolate leg.L")
                todo.append("python3 _rigcheck/run.py weights --blend <blend>")
                verify.append("deform_probe verdict 坏姿态归零")
            elif not (a.get("rig") or {}).get("animations"):
                smoke_ok, smoke_why = motion_smoke_ok(checks, root)
                if not smoke_ok:
                    stage = "U2 绑权"
                    blocker.append(smoke_why + "；U3/U4 准入前必须补跑")
                    todo.append("python3 _rigcheck/run.py bindgate --blend <blend> --clip-check 1 "
                                "--json reports/bindgate/%s.json --register %s"
                                % (asset_dir.name, asset_dir / "asset.json"))
                    verify.append("motion_smoke.ran=true 且 G6/G8 不 FAIL 后再生成动作")
                else:
                    stage = "U3/U4 动作"
                    blocker.append("没有动作")
                    todo.append("python3 _rigcheck/run.py walkgen --blend <blend>")
            elif not glbs:
                stage = "S6 交付"
                blocker.append("glb 缺失（派生件）")
                todo.append("python3 _rigcheck/run.py deliver --poses <asset>")
    return dict(asset=asset_dir.name, stage=stage, blockers=blocker, todo=todo,
                verify=verify, limits=limits, blends=len(blends), glbs=len(glbs),
                split=(gate or {}).get("verdict") or (split or {}).get("verdict"),
                joints=((a or {}).get("rig") or {}).get("joints"),
                materials=(((a or {}).get("geometry") or {}).get("materials")))


def render(c: dict) -> str:
    out = [f"■ {c['asset']}  →  {c['stage']}"]
    if c["blockers"]:
        out.append("  卡在：" + "；".join(c["blockers"]))
    for t in c["todo"]:
        out.append("  下一步：" + t)
    for v in c["verify"]:
        out.append("  验收：" + v)
    out.append(f"  现状：blend {c['blends']} / glb {c['glbs']} / joints {c['joints']} / "
               f"材质 {c['materials']} / 拆件 {c['split'] or '未测'}")
    if c["limits"]:
        out.append("  已知限制：" + "；".join(str(x) for x in c["limits"][:4]))
    out.append("  识图：正面/侧面/45°/背面 rest 四视 + walk 12 帧侧面连拍（docs/791）")
    return "\n".join(out)


def main(argv=None):
    ensure_utf8_stdio()
    argv = list(sys.argv[1:] if argv is None else argv)
    root = Path(__file__).resolve().parent.parent
    dist = root / "rigcheck-dist"
    if "--all" in argv:
        dirs = sorted(d for d in dist.iterdir() if d.is_dir() and not d.name.startswith("."))
    elif argv:
        p = Path(argv[0])
        dirs = [p if p.is_absolute() else (root / p)]
    else:
        print(__doc__)
        return 2
    for d in dirs:
        print(render(card(d)))
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
