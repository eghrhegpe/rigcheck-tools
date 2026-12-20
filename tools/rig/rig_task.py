# -*- coding: utf-8 -*-
"""rig_task.py — 给一个资产出「任务卡」：现在在哪个阶段、卡在哪、下一步跑什么

    python3 _rigcheck/run.py task rigcheck-dist/千恋万花-丛雨
    python3 _rigcheck/run.py task --all

为什么要有（docs/792）：60+ 子命令、20+ 判据散在各处，人每次都要自己拼「现在该干什么」。
任务卡把「阶段 → 阻塞 → 下一步命令 → 验收命令 → 识图要求」固化成一张纸，
不再靠记忆决定先跑 splitgate 还是先跑 cover。
"""
import json
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from paths_hash import REPO_ROOT, dist_path, reports_root, get_roots  # noqa: E402  仓库根/成品区/报告根唯一事实源
from rigcheck_util import ensure_utf8_stdio, probe_failed_poses
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from proc_io import read_json  # noqa: E402

from rigcheck_util import (BIND_STAGE_NAMES, motion_smoke_ok, rule_rev,
                           same_asset_file, sha256_of)
STAGES = list(BIND_STAGE_NAMES)   # 阶段名唯一来源（docs/817）


def _load(p):
    try:
        return read_json(p)
    except Exception:
        return None


def _scan(asset_dir: Path):
    """一次遍历同时收 blend/glb（原实现 rglob 两遍；`task --all` 实测 5.7s 全在扫盘）。"""
    blends, glbs = [], []
    for cur, dirs, files in os.walk(asset_dir):
        dirs[:] = [d for d in dirs if d != ".git"]
        for f in files:
            p = Path(cur) / f
            if f.endswith(".blend"):
                blends.append(p)
            elif f.endswith(".glb"):
                glbs.append(p)
    return sorted(blends), sorted(glbs)


def _abs_primary(primary, root):
    """账主件 → 盘上实际存在的绝对路径（兼容 `rigcheck-dist` 相对与仓根相对两种写法）。"""
    if not primary:
        return None
    p = Path(str(primary))
    if p.is_absolute():
        return p if p.exists() else None
    for base in (Path(root), get_roots(main_root=Path(root)).dist_root):
        c = base / p
        if c.exists():
            return c
    return None


def _reading_applies(rep, primary, root, rev_key="gate_rev", cur_rev=None):
    """读数是否「测的就是当前主件、跑的也是当前判据」。返回 (ok, why)。

    为什么要有：读数按**资产名**索引，一件资产多套服装、多份 blend（茉子 9 份）；
    旧读数会被当成现在这份的判词——实测 4 件已交付资产被 REV 1 的整模读数
    钉在 U1。三档不可采信：判据版本不同 / 没记被测件 / 被测件不是主件。
    """
    if not rep:
        return True, ""
    rev = rep.get(rev_key)
    if cur_rev is not None:
        if rev is None:
            return False, "读数没记 %s（旧格式），证不出按哪版判据跑的" % rev_key
        try:
            if int(rev) != int(cur_rev):
                return False, "读数 %s=%s 与当前 %s 不同（旧尺子的判词）" % (
                    rev_key, rev, cur_rev)
        except (TypeError, ValueError):
            return False, "读数 %s 不可读（%r）" % (rev_key, rev)
    p = _abs_primary(primary, root)
    src = rep.get("src_sha")
    if src:
        if not p:
            return False, "账主件不在盘上（%s），读数无从归属" % (primary,)
        cur = sha256_of(p, short=16)
        if cur != str(src):
            return False, "读数测的是另一版主件（src_sha %s ≠ 当前 %s）" % (
                str(src)[:12], str(cur)[:12])
        return True, ""
    if rep.get("file") and primary:
        if same_asset_file(rep["file"], primary, root):
            return True, ""
        return False, "读数记的件 %s 不是当前主件 %s" % (rep["file"], primary)
    if rep.get("blend") and primary:
        # 探针读数的字段名是 `blend`（probe_deform 一直就写，只是 manifest 固化时丢了）
        if same_asset_file(rep["blend"], primary, root):
            return True, ""
        return False, "读数记的件 %s 不是当前主件 %s" % (rep["blend"], primary)
    return False, "读数没记被测件（file/blend/src_sha），无法归属到当前主件"


def card(asset_dir: Path, reports: Path | None = None, root: Path | None = None) -> dict:
    reports = reports or reports_root()
    root = root or REPO_ROOT   # 证据里相对路径的解析根（主仓根）
    a = _load(asset_dir / "asset.json")
    split = _load(reports / "split" / f"{asset_dir.name}.json")
    gate = _load(reports / "split_gate" / f"{asset_dir.name}.json")
    blends, glbs = _scan(asset_dir)
    limits = (a or {}).get("known_limits") or []
    checks = (a or {}).get("checks") or {}
    primary = ((a or {}).get("files") or {}).get("blend")

    stage, blocker, todo, verify = "G0 参考图（生成侧）", [], [], []
    notes = []
    if not a:
        blocker.append("无 asset.json（还是素材，没进流水线）")
        todo.append("python3 _rigcheck/run.py where <path>   # 先看盘上有什么")
    else:
        stage = "S6 交付"
        joints = (a.get("rig") or {}).get("joints")
        sg = (gate or {}).get("verdict")
        sp = (split or {}).get("verdict")
        sv = sg or sp
        rep = gate if sg else split
        split_block = False
        if sv in ("SPLIT_FAIL", "SPLIT_FAIL_REGEN", "MONOLITH"):
            applies, why = _reading_applies(rep, primary, root, "gate_rev",
                                            rule_rev("split_gate"))
            if joints:
                # 已绑件：U1 是**绑定前**准入，拆件读数只作追溯（成品 blend 已按语义合并，
                # 再跑 splitgate 必然 MONOLITH；拿它把交付件钉在 U1 是阶段口径错位）。
                notes.append("主件拆件读数 %s%s（已绑 joints=%s，U1 已过，仅追溯）"
                             % (sv, "" if applies else "／不作数：" + why, joints))
            else:
                split_block = True
        stage = "U1 绑定前检查" if split_block else "S6 交付"
        if split_block:
            codes = [c.get("msg", "") for c in (gate or {}).get("codes", [])[:3]]
            detail = "；".join(codes) if codes else "只读了 split 读数（未跑 splitgate）"
            if applies:
                blocker.append(f"拆件门禁 {sv}：{detail}")
                if sv == "SPLIT_FAIL_REGEN":
                    blocker.append("这形态拆不开/有拓扑洞：回生成端改设定图重出，别硬拆（docs/1003）")
            else:
                blocker.append(f"拆件读数 {sv} 不作数（{why}），需重跑 splitgate 才能进 U2")
            todo.append("python3 _rigcheck/run.py splitgate <blend>   # 六条判据 G1–G6")
            if not isinstance(checks.get("g1gate"), dict):
                blocker.append("白模体检证据缺失（checks.g1gate 未登记）")
                todo.insert(0, "python3 _rigcheck/run.py g1gate <obj|glb> --bind-intent bind --json reports/g1gate/<件名>.json")
            verify.append("splitgate → SPLIT_PASS 后再进 U2 绑骨")
        elif not blends:
            stage = "U2 绑骨"
            blocker.append("没有 .blend 工程源")
        else:
            dp = (checks.get("deform_probe") or {})
            failed = probe_failed_poses(dp)
            # 单骨姿态读数同样要问「测的是不是当前主件」：老账只有数字、没有 file/src_sha，
            # 直接拿 37–72% 当 U2 门槛会把交付件打回绑权（12 件里 5 件就是这么显形的）。
            dp_ok, dp_why = (_reading_applies(dp, primary, root, "tool_rev", None)
                             if dp else (True, ""))
            if failed and not dp_ok:
                notes.append("单骨姿态读数不可归属（%s），不作 U2 准入门槛；建议重跑 probe" % dp_why)
                failed = 0
            # 烟测证据在 U2 通过后的公共位置核，不再只服务「还没动作」的资产：
            # 有动作的老账重刷权重后 stage 会直接跳 S6，旧 ran 仍被当成准入（docs/1108）。
            smoke_ok, smoke_why = motion_smoke_ok(checks, root, primary)
            smoke_ran = bool(((checks.get("bindgate") or {}).get("motion_smoke") or {}).get("ran"))
            regate = ("python3 _rigcheck/run.py bindgate --blend <blend> --clip-check 1 "
                      "--json reports/bindgate/%s.json --register %s"
                      % (asset_dir.name, asset_dir / "asset.json"))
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
            elif smoke_ran and not smoke_ok:
                # 证据在、但过期/换了件：降级即短路，不许再落到下面的 S6/U3
                stage = "U2 绑权"
                blocker.append(smoke_why + "；旧 ran 不得给 U3/S6 准入（重刷/换件后须重登记）")
                todo.append(regate)
                verify.append("重跑 --register 后 blend_sha 与账主件一致、G6/G8 不 FAIL")
            elif not (a.get("rig") or {}).get("animations"):
                if not smoke_ok:
                    stage = "U2 绑权"
                    blocker.append(smoke_why + "；U3/U4 准入前必须补跑")
                    todo.append(regate)
                    verify.append("motion_smoke.ran=true 且 G6/G8 不 FAIL 后再生成动作")
                else:
                    stage = "U3/U4 动作"
                    blocker.append("没有动作")
                    todo.append("python3 _rigcheck/run.py walkgen --blend <blend>")
            elif not glbs:
                stage = "S6 交付"
                blocker.append("glb 缺失（派生件）")
                todo.append("python3 _rigcheck/run.py deliver --poses <asset>")
            if stage == "S6 交付" and glbs:
                # 交付态也要看最后一道：glb_gate FAIL 的件「有 glb」不等于「能出库」
                gv = str(((checks.get("glb_gate") or {}).get("verdict")) or "")
                if gv.upper().startswith("FAIL"):
                    blocker.append(f"glb 门禁 {gv}：交付件没过 GLB 闸，先修再出库")
                    todo.append("python3 _rigcheck/run.py glbgate <glb>")
    return dict(asset=asset_dir.name, stage=stage, blockers=blocker, todo=todo,
                verify=verify, limits=limits, blends=len(blends), glbs=len(glbs),
                notes=notes,
                split=(gate or {}).get("verdict") or (split or {}).get("verdict"),
                joints=((a or {}).get("rig") or {}).get("joints"),
                materials=(((a or {}).get("geometry") or {}).get("materials")))


def render(c: dict) -> str:
    out = [f"■ {c['asset']}  →  {c['stage']}"]
    if c["blockers"]:
        out.append("  卡在：" + "；".join(c["blockers"]))
    for n in c.get("notes") or []:
        out.append("  注意：" + n)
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
    root = REPO_ROOT
    dist = dist_path("")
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
