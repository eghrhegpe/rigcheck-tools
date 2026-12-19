# -*- coding: utf-8 -*-
"""workflows/binding/bindchain.py — `run.py bindchain` 领域实现（无骨架绑定链编排）。"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from proc_io import read_json, py_argv, run_capture  # noqa: E402
from infrastructure.registry import blender_path  # noqa: E402
from infrastructure.registry import run_runtime as rt  # noqa: E402


def cmd_bindchain(a) -> int:
    """无骨架绑定链：一次跑完 重绑权重 → 裙骨 → torso 空间平滑 → 双闸。

    为什么要有（ADR-009 §十二）：这条链的每一步都有「顺序不能反」的理由——
    `weight_rebind --rebuild` 必须在拆件+间隙之后（它按件白名单重算距离权重）；
    裙骨必须在权重重绑之后（否则会被 rebuild 覆盖掉）；`weight_spatial` 必须在裙骨之后
    （裙骨会新加大腿/裙链权重，先平滑会把它们抹平）；双闸放最后，任何一步改了权重都重判。
    手工三步容易漏掉第三步（card1 实测漏掉时 G6t 5.65× 判 FAIL）。
    """
    src = Path(getattr(a, "src", "."))
    if not src.is_file() or src.suffix.lower() != ".blend":
        print(f"用法错误：bindchain 只接受存在的单个 .blend，收到 {src}", file=sys.stderr)
        return 2
    dst = Path(a.out) if getattr(a, "out", None) else src.with_name(src.stem + "_chain.blend")
    w1 = dst.with_name(dst.stem + "_w.blend")
    w2 = dst.with_name(dst.stem + "_skirt.blend")
    import subprocess
    from infrastructure.registry import blender_path
    exe = blender_path.try_find()
    if not exe:
        print("× 找不到 Blender（设 RIGCHECK_BLENDER 后再试）", file=sys.stderr)
        return 2

    def step(script, src_blend, out_blend, args, tag):
        r = run_capture(blender_path.blender_argv(str(exe), str(rt._resolve_script(script)), *args, blend=str(src_blend), exit_code="2", python_flag='--python'))
        if r.returncode != 0 or not Path(out_blend).exists():
            print(f"× {tag} 失败：{(r.stdout + r.stderr)[-500:]}", file=sys.stderr)
            return False
        print(f"CHAIN {tag} OK → {Path(out_blend).name}")
        return True

    kw = str(getattr(a, "keep_weights", "auto") or "auto").lower()
    keep = kw in ("on", "1", "true", "yes")
    if kw == "auto":
        # 先探源：覆盖率（有权重口径）+ 是否绑骨。只探不落盘。
        try:
            pr = run_capture(blender_path.blender_argv(str(exe), str(rt._resolve_script("weight_rebind.py")), "--probe", blend=str(src), exit_code=None, python_flag='--python'))
            line = [ln for ln in (pr.stdout or "").splitlines() if ln.startswith("PROBE ")]
            cov = 0.0
            armg = 0
            if line:
                kv = dict(tok.split("=") for tok in line[-1].split()[1:] if "=" in tok)
                cov = float(kv.get("cov", 0) or 0)
                armg = int(kv.get("arm_groups", 0) or 0)
            keep = (cov >= 0.99 and armg > 0)
            print("CHAIN probe 覆盖 %.1f%% 臂组 %d → %s"
                  % (100 * cov, armg, "KEEP 源权重" if keep else "REBUILD"))
        except Exception as _e:
            print("CHAIN probe 失败（%s）→ 按 rebuild 走" % str(_e)[:80], file=sys.stderr)
            keep = False
    if keep:
        # ADR §二十.29：源资产自带完整 DEF 权重时，rebuild 是从零投影，会把美术的
        # 平滑过渡换成硬分配（matsuri 实测 G6 1.76→3.18、臂骨被摘）。这里只盖章不重算。
        wr_args = ["--keep", "--out", str(w1)]
    else:
        wr_args = ["--rebuild", "--k", "4", "--power", "4", "--out", str(w1)]
    sm = int(getattr(a, "smooth", 0) or 0)
    if sm:
        wr_args += ["--smooth", str(sm)]   # 件内 Laplacian：抹 top-k 截断翻面（ADR §二十.12）
    fb = str(getattr(a, "fold_bbones", "") or "")
    if fb:
        wr_args += ["--fold-bbones", fb]   # 件级/资产级折段声明（ADR §二十.13/§二十.14）
    # 默认链（R8 切换）：角色驱动 + 清单覆盖层自动生效。
    # --no-roles 关角色，--no-manifest 关清单；两者都给 = 回到旧件名表。
    if not getattr(a, "no_roles", False):
        wr_args.insert(1, "--roles")      # 角色驱动白名单（ADR §十八）
    man = str(getattr(a, "manifest", "") or "")
    if not man and not getattr(a, "no_manifest", False):
        cand = sorted(Path(w1).parent.glob("breadth_*.json"))
        man = str(Path(w1).parent) if cand else ""
    semantic = getattr(a, "semantic_rig", False)
    if semantic and (keep or man or getattr(a, "no_roles", False)):
        print("--semantic-rig 需要重绑与角色推断，且不能与旧宽窄清单混用", file=sys.stderr)
        return 2
    if man:
        wr_args += ["--manifest", man]   # 件级宽窄清单（覆盖层，缺省回退窄基底）
    if semantic:
        wr_args += ["--semantic-rig"]
    trace = getattr(a, "weight_trace", False) or semantic
    if trace and not keep:
        wr_args += ["--trace", str(dst.with_suffix(".weights.json"))]
    if not step("weight_rebind.py", src, w1, wr_args, "weights"):
        return 1
    skirt_args = ["--out", str(w2), "--lock", "0.12", "--follow", str(a.follow),
                  "--spatial", "0.035", "--smooth", "2"]
    if semantic:
        skirt_args += ["--strict-weight-budget"]
    if not step("skirt_rig.py", w1, w2, skirt_args, "skirt"):
        return 1
    torso = ("DEF-spine.001,DEF-spine.002,DEF-spine.003,DEF-spine.004,"
             "DEF-spine.005,DEF-breast.L,DEF-pelvis.L")
    if not step("weight_spatial.py", w2, dst,
                ["--part", "cloth_top", "--bones", torso,
                 "--radius", str(a.torso_radius), "--iters", str(a.torso_iters), "--out", str(dst)], "torso"):
        return 1

    # 拆件步骤（ADR §二十.33/34）：单壳资产 partsplit 只会出 1 件 → G1 恒 100% FAIL。
    # auto = 先试 zonesplit（自带「最大壳 ≥50%」守卫），被守卫挡回再走 partsplit --merge-zones。
    split_mode = str(getattr(a, "split", "none") or "none").lower()
    gate_target = dst
    if split_mode in ("auto", "zones", "shells"):
        # 决策只在 split_dispatch 一处（与 bind_flow 的 split 段同源）：zone_split 先，
        # 被单壳守卫挡回（rc=2）再 part_split --merge-zones。
        from split import split_dispatch
        sp_out = dst.with_name(dst.stem + "_split.blend")
        sp_json = dst.with_name(dst.stem + "_parts.json")
        ok, _rc, log, tool = split_dispatch.run_via_blender(
            exe, rt._resolve_script, dst, sp_out, sp_json, mode=split_mode)
        if not ok:
            print("× split(%s) 失败：%s" % (tool, log[-400:]), file=sys.stderr)
            return 1
        print(f"CHAIN split {tool} → {sp_out.name}")
        gate_target = sp_out
    static_rc = 0
    if trace:
        for label, blend in (("weights", w1), ("skirt", w2), ("final", gate_target)):
            evidence = dst.with_suffix(f".{label}.contract.json")
            r = run_capture(blender_path.blender_argv(str(exe), str(rt._resolve_script("weight_rebind.py")), "--audit-contract", str(evidence), blend=str(blend), exit_code="2", python_flag='--python'))
            if r.returncode or not evidence.is_file():
                print(f"× {label} 权重审计失败：{(r.stdout + r.stderr)[-500:]}", file=sys.stderr)
                return 1
            if semantic and label == "final":
                import json
                parts = read_json(evidence)["parts"]
                bad = [name for name, row in parts.items()
                       if any(row[key] for key in ("zero", "off_sum", "over_limit", "illegal", "invalid_values"))]
                if not parts or bad:
                    static_rc = 1
                    print(f"CHAIN CONTRACT_FAIL parts={len(parts)} failed={len(bad)} {bad[:8]}")
    if static_rc:
        print(f"CHAIN candidate {gate_target}")
    else:
        print(f"CHAIN OK {gate_target}")
    if str(a.gate) not in ("0", "false", "no"):
        gate_args = py_argv(Path(__file__).resolve().parent / "run.py",
                            "bindgate", "--blend", gate_target)
        if getattr(a, "union", None) is not None:
            gate_args += ["--union", str(a.union)]
        if getattr(a, "torso_classes", None):
            gate_args += ["--torso-classes", str(a.torso_classes)]
        sm = str(getattr(a, "section_matrix", "auto") or "auto")
        # 关闭矩阵只影响附图，判词与 JSON 证据仍须保留。
        if sm != "auto":
            gate_args += ["--section-matrix", sm]
        gate_args += ["--json", str(gate_target.with_name(gate_target.stem + ".gate.json"))]
        return run_capture(gate_args, inherit=True).returncode or static_rc
    return static_rc
