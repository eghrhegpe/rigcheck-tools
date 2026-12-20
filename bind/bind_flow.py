# -*- coding: utf-8 -*-
"""bind_flow.py — 一条命令跑完整条绑定链，并留下可追溯的清单（docs/1003 §十四）

    blender -b --factory-startup -P _rigcheck/bind/bind_flow.py -- \
        --src <整模.blend> --work <工作目录> [--hair-chain DEF-spine.006] \
        [--head-follow 1.0] [--shots] [--skip-split] [--reheat-hair]

串的三段（同一进程，不再各自起 Blender）：
    1. `part_split.py`   整模 → 部件件（48 件那一步），输出 `01_parts.blend`
    2. `weight_rebind.py --reheat`  按件重跑 heat，输出 `02_reheat.blend`
    3. `bind_audit.py`   判词 + `03_audit.json`
清单 `manifest.json` 记：源文件 sha256、每段工具 rev、参数、产物 sha256、判词。
没有清单时出过两次事故：拿一个已不在盘上的中间文件读「7.1×」、把一个不存在的 `.rebind.blend`
当成基线——都是「读数不知道是谁产的」。

三条硬约束（宁可拒跑，不产错件）：
  - 输入必须像「整模」：最大件占总顶点 > 60%，否则判定已拆过，拒绝再拆（拆拆件会把 48 件再切碎）；
  - `--head-follow` 默认 **1.0**：生成侧默认 0 会让颈被吃（`NECK_EATEN`），流水线必须显式写死；
  - 每段产物立刻落盘并算 sha256；下游只认刚产出的那个文件路径，不认人给的旧文件。
"""

import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json, run_capture  # noqa: E402
from paths_hash import sha256_file as _sha256  # noqa: E402  文件摘要唯一实现（完整 64 位 SHA-256）
import json
import os
import sys

try:
    import bpy
except ModuleNotFoundError:      # pragma: no cover
    bpy = None

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import rigcheck_util as _ru  # noqa: E402  （原子写：崩溃/断电不留半截 JSON）
from core.blender_path import blender_argv  # noqa: E402
import bind_audit  # noqa: E402
from bind import bind_flow_support as fs  # noqa: E402  （阶段生命周期纯逻辑：陈旧报告/版本化产物/rc 聚合）
from bind import bind_scope as bs  # noqa: E402  骨架/网格/辅助件作用域唯一实现
import bind_gate  # noqa: E402
import bind_views  # noqa: E402
from bind import bind_flow_args as flow_args  # noqa: E402  纯参数拼装
from tools.part import part_split    # noqa: E402  （PART_SPLIT_REV；拆件决策统一走 split_dispatch）
from split import split_dispatch  # noqa: E402  整模拆件策略唯一决策点
from tools.gate import verdict_map as vm  # noqa: E402  六档影子日志（docs/1157）


_PENDING_MANIFEST = None     # (manifest_path, manifest)：中途退出也要把已产阶段落盘


def _flush_manifest():
    """把当前 manifest 写盘；中途拒跑也保留已完成的 stage 与 sha，便于追溯。"""
    global _PENDING_MANIFEST
    if _PENDING_MANIFEST is None:
        return None
    mp, mf = _PENDING_MANIFEST
    write_json(mp, mf, indent=1)
    return mp


def _flow_exit(old_rc, qa, stage):
    """所有 main() 出口统一走这里：先落盘 manifest（标记中止阶段），打印影子行并按开关返回。"""
    global _PENDING_MANIFEST
    if _PENDING_MANIFEST is not None:
        fs.mark_abort(_PENDING_MANIFEST[1], stage, old_rc, qa)
        try:
            mp = _flush_manifest()
            print(f"FLOW manifest(中止) -> {mp}")
        except Exception as e:
            print(f"FLOW manifest 中止写盘失败：{type(e).__name__}: {e}", file=sys.stderr)
    print(vm.shadow_line("bind_flow:" + stage, old_rc, qa))
    return _flow_rc(old_rc, qa)


def _flow_rc(old_rc, qa):
    """阶段二：只有显式 RIGCHECK_STRICT_VERDICT=1 才切；默认返回旧 rc。"""
    return vm.projected_rc(qa, old_rc) if vm.strict_verdict_enabled() else old_rc


def _shadow_qa(manifest, rc, grc, vrc, views_enabled):
    """只给影子日志算六档，不参与返回值。"""
    if grc != 0:
        return "input_error" if grc == 2 else "fail"
    if rc == 2:
        return "input_error"
    if rc != 0:
        return "fail"
    if "FAIL" in str(manifest.get("gate") or ""):
        return "fail"
    audit = manifest.get("verdict")
    if isinstance(audit, list):
        audit = "OK" if audit == ["OK"] else "FAIL"
    if str(audit or "").upper() not in ("OK", "PASS", "PASS_WITH_LIMITS"):
        return "fail"
    if views_enabled and vrc != 0:
        return "input_error" if vrc == 2 else "fail"
    if not views_enabled:
        return "untested"  # 合法跳过：这轮没图，不能当已验证
    return "pass"


def _read_gate_json(path, fallback_crit):
    """读 split_contract 的 json：坏文件 / 空文件 / 顶层不是对象都落空表 + 原 crit，
    绝不让 KeyError / JSONDecodeError 穿出流水线；每次失败留一行 [WARN][PARSER]。"""
    if not os.path.isfile(path):
        return {}, fallback_crit
    try:
        d = read_json(path)
        if not isinstance(d, dict):
            raise ValueError(f"顶层不是对象：{type(d).__name__}")
        return d, d.get("critical", fallback_crit)
    except Exception as e:      # 空文件 / 截断 / 顶层是 list
        print(f"[WARN][PARSER] {os.path.basename(path)} 读取失败：{type(e).__name__}: {e}", file=sys.stderr)
        return {}, fallback_crit


def _parse_d2(line):
    """`  D2 孤岛基线 …新增 3 件` → (3, 0)，带「回落」→ (3, 1)。坏行打 PARSE_WARN 再返回 None：
    计数显示 0 时必须能区分「资产真没岛」和「这行没解析出来」。"""
    try:
        new = int(line.split("新增", 1)[1].split("件")[0])
        lost = int(line.split("回落", 1)[1].split("件")[0]) if "回落" in line else 0
        return new, lost
    except Exception as e:      # 只有格式漂移会走到这
        print(f"[WARN][PARSER] D2 基线行解析失败：{line.strip()[:60]}（{type(e).__name__}）", file=sys.stderr)
        return None


def _split_contract_script():
    """split_contract.py 的实际路径。分层后它在 split/，不再与 bind_flow 同目录；
    2026-12-17 事故：同目录拼接解析到 bind/split_contract.py（不存在）→ 子进程直接起不来，
    新会话只能写临时启动脚本绕过（并静默丢掉拆件出口契约这一段）。口径统一走 registry.find_script。"""
    import registry
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return registry.find_script(root, "split_contract.py")


def _run_split_contract(blend_path, out_json, src=""):
    """拆件出口契约：只报告模式跑 split_contract.py，返回 rc/verdict/critical。
    注意：Blender 后台对未捕获异常默认返回 0。标准写法（flag 必须在 -P 之前）：
        blender -b x.blend --python-exit-code 2 -P s.py -- args   # 崩溃 → rc=2
        blender -b x.blend -P s.py --python-exit-code 2 -- args   # 错！flag 被忽略 → rc=0
        blender -b x.blend -P s.py -- args                        # 无兜底 → rc=0
    契约脚本自身另有 os._exit(97) 兜底，于是 rc 三分：0 通过 / 1 资产不达标 / 97 脚本崩溃。"""
    import sys as _sys
    script = str(_split_contract_script())
    # exit_code 由 blender_argv 统一保证排在 -P 之前（写在 -P 后会被忽略，实测 rc=0）
    args = ["--block", "zero_area,transforms,material", "--json", out_json]   # 三项 critical（负向用例已验）
    if src and os.path.isfile(src):
        args += ["--src", src]
    base = os.path.join(os.path.dirname(out_json), "01_parts_islands_baseline.json")
    args += ["--baseline", base]
    p = run_capture(blender_argv(bpy.app.binary_path, script, *args, blend=blend_path, exit_code="1"))
    crit, verdict, new_isl, lost_isl, rc_class, gate_doc = [], "SKIP", 0, 0, None, {}
    for ln in p.stdout.splitlines():
        if ln.startswith("  D2 孤岛基线"):
            parsed = _parse_d2(ln)
            if parsed:
                new_isl, lost_isl = parsed
        if ln.startswith("CONTRACT"):
            verdict = ln.split("→", 1)[-1].strip()
            m = ln.split("FAIL", 1)
            if len(m) > 1:
                crit = [x.strip().rstrip("（只报告）") for x in m[1].replace("（只报告）", "").split(",")]
    gate_doc, crit = _read_gate_json(out_json, crit)
    from tools.gate import gate_rc
    # 字段优先；缺失才回退（带日志）；字段值非法直接 ValueError，不透传
    rc_class = gate_rc.resolve(gate_doc, p.returncode, p.stdout + p.stderr)
    return {"rc": p.returncode, "verdict": verdict, "critical": crit,
            "new_islands": new_isl, "lost_islands": lost_isl, "rc_class": rc_class}
from core import rig_profile as rp    # noqa: E402
from tools.weight import weight_rebind as wr    # noqa: E402
from rigcheck_util import ensure_utf8_stdio, parse_kv_argv  # noqa: E402
from proc_io import write_json  # noqa: E402
from core.scene_boot import pick_largest_armature  # noqa: E402

BIND_FLOW_REV = 1


def parse_defrig(spec):
    """`"L=cloth_top_03,R=cloth_top_04"` → {"L":..,"R":..}；缺一侧或空返回 None。

    为什么要显式给袖件名：袖件是「跟着手臂走的那件布」的唯一稳定物理锚点，
    靠包围盒去猜会在荷叶边/披肩上翻车（docs/1003 §十六之二）。
    """
    if not spec:
        return None
    out = {}
    for kv in str(spec).split(","):
        if "=" not in kv:
            return None
        k, v = kv.split("=", 1)
        k, v = k.strip().upper(), v.strip()
        if k not in ("L", "R") or not v:
            return None
        out[k] = v
    return out if set(out) == {"L", "R"} else None


def _looks_split(meshes, total) -> bool:
    """最大件占不到 60% 顶点 → 已经不是整模（整模那件通常 90%+）。"""
    if not meshes:
        return False
    biggest = max(len(o.data.vertices) for o in meshes)
    return len(meshes) > 1 and biggest < 0.60 * max(1, total)


def choose_weight_stage(bones, part_names, mode="auto") -> str:
    """段 2 权重后端：`rebuild`（云端软截断 cutoff 距离权重）还是 `reheat`（bone heat）。

    auto 走 rebuild 的两类：
      1. 最小骨架（无 DEF-spine.001，有 DEF-hips）+ 所有件名都能被 zone_bones 识别：
         真实蕾娜实测 heat 在腕/肩过渡带权重陡坎（audit 5.45×、G6 4.25×），
         rebuild+cutoff 后 audit 1.47× OK、G6 1.51× OK、最大影响数 4；
      2. Tripo 原生分件（件名 tripo_part_*，zone_bones 无档）：莲 103 件实测 reheat 按件热力
         把 86/103 件压成整件单骨、cloth 99.3×；rebuild+cutoff+geo 头区兜底是唯一可用后端。
    其余已知件名的全 Rigify 资产保持 reheat 口径不动（避免改既有基线）。
    """
    mode = str(mode or "auto").lower()
    if mode in ("rebuild", "reheat", "heat"):
        return "reheat" if mode in ("reheat", "heat") else "rebuild"
    bones = set(bones)
    if not part_names:
        return "reheat"
    if any(str(n).startswith("tripo_part_") for n in part_names):
        return "rebuild"
    if "DEF-spine.001" in bones or "DEF-hips" not in bones:
        return "reheat"
    if all(wr.zone_bones(n, bones) is not None for n in part_names):
        return "rebuild"
    return "reheat"


def main(argv=None) -> int:
    o = parse_kv_argv(argv) if argv is not None else parse_kv_argv()
    src = o.get("src")
    work = o.get("work")
    if not work:
        print("用法：-- --src 整模.blend --work <目录> [--hair-chain 骨] [--head-follow 1.0] [--shots]",
              file=sys.stderr)
        return _flow_exit(2, "input_error", "no-work")
    os.makedirs(work, exist_ok=True)
    if src:
        try:
            bpy.ops.wm.open_mainfile(filepath=os.path.abspath(src))
        except Exception as e:
            print(f"FLOW 打开输入失败：{type(e).__name__}: {e}", file=sys.stderr)
            return _flow_exit(2, "input_error", "open-input")
    elif not bpy.data.filepath:
        print("没有 --src，也没有打开的 blend", file=sys.stderr)
        return _flow_exit(2, "input_error", "no-src")
    src_path = bpy.data.filepath
    manifest = {"rev": BIND_FLOW_REV, "profile_rev": rp.RIG_PROFILE_REV,
                "src": {"path": src_path, "sha256": fs.file_sha256(src_path)},
                "stages": [], "params": {k: v for k, v in o.items() if k != "src"}}
    global _PENDING_MANIFEST
    _PENDING_MANIFEST = (os.path.join(work, "manifest.json"), manifest)
    manifest["scope"] = vm.file_scope(src_path)  # full SHA256；manifest.src.sha256 同样是完整 64 位
    manifest["scope_issues"] = vm.scope_issues(manifest["scope"], "suite")
    if manifest["scope_issues"]:
        print("FLOW scope: " + "; ".join(i["level"] + ":" + i["key"]
                                         for i in manifest["scope_issues"]),
              file=sys.stderr)

    _objs = list(bpy.context.view_layer.objects)
    arm = bs.pick_primary_armature(_objs) or wr._pick_arm()
    if arm is None:
        print("NO_ARMATURE")
        return _flow_exit(2, "input_error", "no-armature")
    _scope = bs.scope_summary(_objs, arm=arm)
    meshes = _scope["meshes"]
    total = sum(len(o.data.vertices) for o in meshes)
    manifest["input"] = {"meshes": len(meshes), "verts": total,
                         "bones": len(arm.data.bones),
                         "unbound_meshes": _scope["unbound"],
                         "other_armatures": _scope["other"]}

    # ── 段 1：拆件（可选跳过）──
    if o.get("skip-split"):
        parts_path = src_path
        print(f"FLOW split 跳过（--skip-split），直接拿 {os.path.basename(src_path)} 绑")
    else:
        if _looks_split(meshes, total):
            print(f"REFUSE 输入已拆过：{len(meshes)} 件、最大件只占 "
                  f"{max(len(m.data.vertices) for m in meshes) / max(1, total):.0%} 顶点；"
                  f"要绑已拆的件请加 --skip-split", file=sys.stderr)
            return _flow_exit(2, "input_error", "looks-split")
        parts_path = os.path.join(work, "01_parts.blend")
        zjson = os.path.join(work, "01_parts_zones.json")
        # 决策只在 split_dispatch 一处：zone_split 先（单壳），被守卫挡回再 part_split（按岛）。
        rc, split_tool = split_dispatch.split_inprocess(
            parts_path, out_json=zjson, mode="auto",
            hair_chain=o.get("hair-chain"),
            segments=o.get("segments") or rp.HAIR_SEGMENTS)
        if rc != 0:
            print(f"FLOW split 失败 rc={rc}（最后一步 {split_tool}）", file=sys.stderr)
            return _flow_exit(rc, vm.from_gate(rc, split_tool), "split")
        manifest["stages"].append({"stage": "split", "tool": split_tool,
                                   "tool_rev": part_split.PART_SPLIT_REV if split_tool == "part_split" else None,
                                   "params": {k: o.get(k) for k in ("hair-chain", "segments")},
                                   "out": parts_path, "sha256": _sha256(parts_path)})
        print(f"FLOW split -> {parts_path} sha={_sha256(parts_path)}")

        # ── 段 1.2：拆件出口契约（L0 五项 critical 阻断；两条诊断只报告）──
        # 成品态多是合并单体、区分力全在拆件态；这里挂上才有读数。docs/1137
        # --src 必须指向真实存在的源快照 00_src.blend，否则「零面积面是源自带还是切件产生」归因失效。
        gate_json = os.path.join(work, "01_parts_contract.json")
        try:
            contract_src = fs.copy_source_snapshot(src_path, work)
        except OSError as e:
            print(f"FLOW 源快照 00_src.blend 失败：{type(e).__name__}: {e}", file=sys.stderr)
            return _flow_exit(2, "input_error", "split-contract-src")
        gate = _run_split_contract(parts_path, gate_json, src=contract_src)
        manifest["stages"].append(fs.contract_stage_record(gate, gate_json))
        print(f"FLOW split_contract -> {gate['verdict']} rc={gate['rc']}")
        if gate["rc"] != 0:
            print(f"FLOW split_contract 阻断：critical={gate['critical']}，拒绝进绑定", file=sys.stderr)
            return _flow_exit(1, vm.from_gate(gate["rc"], gate["verdict"]), "split_contract")

    # ── 段 1.5：头跟颈开关（生成侧默认 0，必须显式写死；缺属性不许静默降级）──
    _hf_pb = arm.pose.bones.get("torso")
    _hf_dec = fs.head_follow_decision(o.get("head-follow"), _hf_pb is not None,
                                      _hf_pb is not None and "head_follow" in _hf_pb)
    if not _hf_dec["ok"]:
        print(f"FLOW head_follow 失败：{_hf_dec.get('error')}", file=sys.stderr)
        return _flow_exit(2, "input_error", "head-follow")
    manifest["head_follow"] = _hf_dec["value"]
    manifest["head_follow_applied"] = _hf_dec["applied"]
    if _hf_dec["applied"]:
        _hf_pb["head_follow"] = _hf_dec["value"]
        print(f"FLOW head_follow = {_hf_dec['value']}")
    else:
        manifest["head_follow_note"] = _hf_dec["reason"]
        print(f"FLOW head_follow = {_hf_dec['value']}（未写入：{_hf_dec['reason']}）")

    # ── 段 1.8：可选 —— 丢掉 rigify，按网格重建 DEF-only 手臂（docs/1003 §十六之二）──
    if o.get("defrig"):
        sides = parse_defrig(o.get("defrig"))
        if sides is None:
            print("× --defrig 要写全两侧：--defrig \"L=件名,R=件名\"", file=sys.stderr)
            return _flow_exit(2, "input_error", "defrig-arg")
        missing = [v for v in sides.values() if v not in bpy.data.objects]
        if missing:
            print(f"× --defrig 的件不在场景里：{missing}", file=sys.stderr)
            return _flow_exit(2, "input_error", "defrig-missing")
        from bind import bind_defrig_build as drb
        arm, _rows = drb.build(sides["L"], sides["R"])
        defrig_path = os.path.join(work, "01b_defrig.blend")
        bpy.ops.wm.save_as_mainfile(filepath=defrig_path)
        manifest["stages"].append({"stage": "defrig", "tool_rev": drb.DEFRIG_REV,
                                   "params": {"sleeve_l": sides["L"], "sleeve_r": sides["R"],
                                              "shoulder_mm": drb.SHOULDER_MM,
                                              "upper_mm": drb.UPPER_MM,
                                              "fore_mm": drb.FORE_MM,
                                              "hand_mm": drb.HAND_MM},
                                   "out": defrig_path, "sha256": _sha256(defrig_path)})
        print(f"FLOW defrig -> {defrig_path} sha={_sha256(defrig_path)}")

    # ── 段 2：权重后端：最小骨架+可识别件名走 rebuild（软截断），否则按件重跑 heat ──
    reheat_path = os.path.join(work, "02_reheat.blend")
    _wp = [x.name for x in bpy.data.objects if x.type == "MESH"
           and not x.name.startswith(("WGT-", "VIS-"))]
    _wmode = choose_weight_stage([b_.name for b_ in arm.data.bones], _wp,
                                 o.get("weights", "auto"))
    if _wmode == "rebuild":
        _cut = float(o.get("cutoff", wr.REBUILD_CUTOFF))
        rargs = ["--", "--rebuild", "--cutoff", str(_cut), "--out", reheat_path]
        rc = wr.main(rargs)
        if rc != 0:
            print(f"FLOW rebuild 失败 rc={rc}", file=sys.stderr)
            return _flow_exit(rc, vm.from_gate(rc, "rebuild"), "rebuild")
        manifest["stages"].append({"stage": "rebuild", "tool_rev": wr.WEIGHT_REBIND_REV,
                                   "params": {"cutoff": _cut, "side_gate": True},
                                   "out": reheat_path, "sha256": _sha256(reheat_path)})
        print(f"FLOW rebuild cutoff={_cut} -> {reheat_path} sha={_sha256(reheat_path)}")
    else:
        rargs = ["--", "--reheat", "--out", reheat_path]
        if not o.get("reheat-hair"):
            rargs.append("--keep-hair")     # 发型手写权重比 heat 懂长发（实测 1.00× vs 3.62×）
        rc = wr.main(rargs)
        if rc != 0:
            print(f"FLOW reheat 失败 rc={rc}", file=sys.stderr)
            return _flow_exit(rc, vm.from_gate(rc, "reheat"), "reheat")
        manifest["stages"].append({"stage": "reheat", "tool_rev": wr.WEIGHT_REBIND_REV,
                                   "params": {"normalize": True,
                                              "keep_hair": not o.get("reheat-hair")},
                                   "out": reheat_path, "sha256": _sha256(reheat_path)})
        print(f"FLOW reheat -> {reheat_path} sha={_sha256(reheat_path)}")

    # ── 段 2.5：刚性件（袖壳/头壳这类「本该整体跟一根骨」的件）──
    # heat 会把它们摊成「胸+臂」「头+上胸」的混合，转头/抬臂时自己先拉一遍：
    # 袖筒 2.56×、头壳给发根白送 22.7mm 滑移。这里按 `--rigid "件=骨,..."` 绑成单骨 1.0。
    _base_reheat = reheat_path          # 段 2 产物基线名；后续自愈阶段各写各的版本化文件
    rigid_spec = str(o.get("rigid", "")).strip()
    if rigid_spec:
        from tools.weight import weight_smooth as ws
        _out = fs.versioned_path(_base_reheat, "rigid")
        rc = ws.main(["--", "--rigid", rigid_spec, "--out", _out])
        if rc != 0:
            print(f"FLOW rigid 失败 rc={rc}", file=sys.stderr)
            return _flow_exit(rc, vm.from_gate(rc, "rigid"), "rigid")
        _prev = fs.archive_canonical(reheat_path, "rigid", manifest["stages"])
        _pub = fs.publish_file(_out, reheat_path)
        manifest["stages"].append({"stage": "rigid", "tool_rev": ws.SMOOTH_REV,
                                   "params": {"rigid": rigid_spec},
                                   "out": reheat_path, "artifact": _out, "previous": _prev,
                                   "sha256": _pub})
        print(f"FLOW rigid -> {reheat_path} sha={_pub}")

    # ── 段 2.6：锁骨修正（`--clav`）──
    # `DEF-shoulder` 出厂 head 在脖子上（z 0.958，比肩关节高 22cm），heat 把前襟肩部
    # 整片判给 upper_arm（肩区均 0.92、shoulder 0.00）→ 抬臂整块肩线跟着抬。
    # 挪成锁骨 + 把肩轭份额交给 shoulder：p99.9 2.27→1.80、肩线位移点 734→335。
    if o.get("clav"):
        from bind import bind_clav_yoke as cy
        _out = fs.versioned_path(_base_reheat, "clav")
        cargs = ["--", "--pieces", str(o.get("clav-pieces", "cloth_top_01")),
                 "--share", str(o.get("clav-share", 0.55)),
                 "--x", str(o.get("clav-x", "0.10,0.26")),
                 "--z", str(o.get("clav-z", "0.66,0.74")),
                 "--out", _out]
        rc = cy.main(cargs)
        if rc != 0:
            print(f"FLOW clav 失败 rc={rc}", file=sys.stderr)
            return _flow_exit(rc, vm.from_gate(rc, "clav"), "clav")
        _prev = fs.archive_canonical(reheat_path, "clav", manifest["stages"])
        _pub = fs.publish_file(_out, reheat_path)
        manifest["stages"].append({"stage": "clav", "tool_rev": cy.CLAV_REV,
                                   "params": {"pieces": str(o.get("clav-pieces", "cloth_top_01")),
                                              "share": float(o.get("clav-share", 0.55))},
                                   "out": reheat_path, "artifact": _out, "previous": _prev,
                                   "sha256": _pub})
        print(f"FLOW clav -> {reheat_path} sha={_pub}")

    # ── 段 2.9：形变契约（docs/1173）权重说该走多远，实测必须走多远 ──
    import bind_contract as bc, assetrules
    _rules = assetrules.load(o.get("rules")) if o.get("rules") else None
    _th = (_rules or {}).get("thresholds") or {}
    _objs = list(bpy.data.objects)
    _rig = bs.pick_primary_armature(_objs) or pick_largest_armature(default=None)
    _scope = bs.scope_summary(_objs, arm=_rig)
    _meshes = _scope["meshes"]
    _bone = o.get("contract-bone", "head")
    if _rig is not None and _bone in _rig.pose.bones:
        _tol, _tol_src = bc.resolve_tol(_rules, _meshes, rig=_rig, objs=_objs)
        _c = bc.run(_rig, _meshes, bone=_bone, deg=float(o.get("contract-deg", 10.0)),
                    tol_mm=_tol)
        contract_path = os.path.join(work, "03_contract.json")
        _ru.write_json(contract_path, _ru._finite_json(_c), indent=1)
        manifest["stages"].append({"stage": "contract", "params": {"bone": _bone, "deg": float(o.get("contract-deg", 10.0))},
                                   "out": contract_path, "sha256": _sha256(contract_path),
                                   "verdict": _c["verdict"]})
        print(f"FLOW contract {_c['verdict']} samples={_c['samples']} mean={_c['mean_mm']}mm")
        if _c["verdict"] not in ("OK", "PASS_WITH_LIMITS"):
            # 零样本 = UNTESTED（不是 OK）：按「未测」rc=2 收口，别让缺证据的契约静默放行
            return _flow_exit(2 if _c["verdict"] == "UNTESTED" else 1, _c["verdict"], "contract")
        if _c["verdict"] == "PASS_WITH_LIMITS":
            print("FLOW contract PASS_WITH_LIMITS（部分探针缺失或零样本，见 03_contract.json）")

    # ── 段 3：判词（只认刚产出的这个内存状态，等于 02 文件）──
    audit_path = os.path.join(work, "03_audit.json")
    args = ["--", "--out", audit_path]
    if o.get("shots"):
        args += ["--shots", os.path.join(work, "shots")]
    rc, rep = fs.run_report(bind_audit.main, args, audit_path)
    rc = fs.report_rc(rc, rep)
    manifest["stages"].append({"stage": "audit", "tool_rev": bind_audit.BIND_AUDIT_REV,
                               "params": {"shots": bool(o.get("shots"))},
                               "out": audit_path,
                               "sha256": _sha256(audit_path) if rep is not None else None})
    if rep is not None:
        manifest["verdict"] = rep.get("verdict")
        manifest["thresholds"] = rep.get("thresholds")

    # ── 段 3.5：闸门（判「变形到底存不存在」，audit 只判「变形有多难看」）──
    gate_path = os.path.join(work, "04_gate.json")
    gargs = fs.gate_cli_args(o, gate_path)
    grc, gate = fs.run_report(bind_gate.main, gargs, gate_path)
    grc = fs.report_rc(grc, gate)
    gate = gate or {}
    manifest["stages"].append({"stage": "gate", "tool_rev": bind_gate.GATE_REV,
                               "params": gate.get("thresholds"),
                               "out": gate_path,
                               "sha256": _sha256(gate_path) if gate else None})

    def _rerun_after_heal(tag):
        """自愈后重跑 audit + gate：先留档旧标准报告（旧 stage 改指留档，sha 仍可复现），
        新报告写回标准路径 03_audit.json / 04_gate.json，下游读标准名永远是最终判词。"""
        nonlocal rc, grc, rep
        a_prev = fs.archive_canonical(audit_path, tag, manifest["stages"])
        rc, rep = fs.run_report(bind_audit.main, args, audit_path)
        rc = fs.report_rc(rc, rep)
        if rep is not None:
            manifest["verdict"] = rep.get("verdict")
            manifest["thresholds"] = rep.get("thresholds")
        manifest["stages"].append({"stage": "audit_after_" + tag,
                                   "tool_rev": bind_audit.BIND_AUDIT_REV,
                                   "out": audit_path, "previous": a_prev,
                                   "sha256": _sha256(audit_path) if rep is not None else None})
        g_prev = fs.archive_canonical(gate_path, tag, manifest["stages"])
        grc2, gdoc = fs.run_report(bind_gate.main, gargs, gate_path)
        grc = fs.report_rc(grc2, gdoc)
        manifest["stages"].append({"stage": "gate_after_" + tag,
                                   "tool_rev": bind_gate.GATE_REV,
                                   "out": gate_path, "previous": g_prev,
                                   "sha256": _sha256(gate_path) if gdoc is not None else None})
        manifest["gate"] = (gdoc or {}).get("verdict")
        return gdoc or {}, a_prev, g_prev

    def _rollback_heal(tag, stage_idx, prev_blend, audit_prev, gate_prev,
                       before_rep, before_gate, before_rc, before_grc, reason):
        """自愈候选比上一版更差：留档被拒产物，标准路径与同进程 bpy 状态都退回上一版。"""
        nonlocal rc, grc, rep, gate

        def _keep_rejected(path, suffix):
            if not path or not os.path.isfile(path):
                return None
            dst = fs.versioned_path(path, suffix)
            fs.publish_file(path, dst)
            return dst

        rej_blend = _keep_rejected(reheat_path, "rejected_" + tag)
        rej_audit = _keep_rejected(audit_path, "rejected_" + tag)
        rej_gate = _keep_rejected(gate_path, "rejected_" + tag)
        if prev_blend and os.path.isfile(prev_blend):
            fs.publish_file(prev_blend, reheat_path)
        if audit_prev and os.path.isfile(audit_prev):
            fs.publish_file(audit_prev, audit_path)
        if gate_prev and os.path.isfile(gate_prev):
            fs.publish_file(gate_prev, gate_path)
        rec = manifest["stages"][stage_idx]
        if rej_blend:
            rec["out"] = rej_blend
            rec["sha256"] = _sha256(rej_blend)
        rec["rolled_back"] = True
        rec["rollback_reason"] = reason
        for r in reversed(manifest["stages"]):
            if r.get("stage") == "audit_after_" + tag and rej_audit:
                r["out"] = rej_audit
                r["sha256"] = _sha256(rej_audit)
                r["rolled_back"] = True
                r["rollback_reason"] = reason
                break
        for r in reversed(manifest["stages"]):
            if r.get("stage") == "gate_after_" + tag and rej_gate:
                r["out"] = rej_gate
                r["sha256"] = _sha256(rej_gate)
                r["rolled_back"] = True
                r["rollback_reason"] = reason
                break
        rc, grc, rep, gate = before_rc, before_grc, before_rep, before_gate
        if before_rep is not None:
            manifest["verdict"] = before_rep.get("verdict")
            manifest["thresholds"] = before_rep.get("thresholds")
        manifest["gate"] = (before_gate or {}).get("verdict")
        if prev_blend and os.path.isfile(prev_blend):
            # 必须重载场景：weight_smooth 已改过内存权重，只恢复磁盘文件会让后续 views 仍用被拒权重
            bpy.ops.wm.open_mainfile(filepath=reheat_path)
            bpy.context.view_layer.update()
        print(f"FLOW 自愈回滚 {tag}（{reason}）：恢复 {os.path.basename(prev_blend or '')}")
    # ── 段 3.7：G6 皮肤拉伸自愈（整件平滑，可多轮，默认最多 3 轮）──
    # 真实蕾娜（2026-12-19 复测）：单轮 16 轮平滑 4.25×→2.555× 仍高于 2.00；
    # 第二轮腿 2.20×、第三轮 2.01×（绝对位移 <8mm 降 WARN）后闸门 OK、audit OK。
    # 每轮只对当前仍超阈的 skin 件平滑，整轮后重跑 audit+gate；最坏值不再下降就停手，
    # 避免为了追阈值无限糊权重。每轮产物/报告按轮次留档，manifest 可逐轮追溯。
    from core import rig_profile as _rp
    _lim_skin = float(o.get("limit-skin", _rp.ACCEPT_STRETCH_SKIN))
    _smooth_iters = int(o.get("smooth-iters", 16))
    _smooth_lam = float(o.get("smooth-lam", 0.5))
    _max_rounds = max(1, int(o.get("g6-heal-rounds", 3)))
    _prev_worst = fs.g6_skin_worst_p999(gate)
    for _r in range(1, _max_rounds + 1):
        _bad_skin = [p for p in fs.g6_over_skin_parts(gate, _lim_skin)
                     if p in bpy.data.objects]
        if not _bad_skin:
            break
        from tools.weight import weight_smooth as ws2
        _tag = "g6_smooth" if _r == 1 else f"g6_smooth_r{_r}"
        _out_s = fs.versioned_path(_base_reheat, _tag)
        sargs = ["--", "--whole", "1", "--piece", ",".join(_bad_skin),
                 "--iters", str(_smooth_iters), "--lam", str(_smooth_lam), "--out", _out_s]
        rc_s = ws2.main(sargs)
        if rc_s != 0:
            msg = f"weight_smooth rc={rc_s}"
            print(f"FLOW {_tag} 失败（{msg}）；保留上一版权重，不再自愈", file=sys.stderr)
            manifest["stages"].append({"stage": _tag, "tool_rev": ws2.SMOOTH_REV,
                                       "params": {"pieces": _bad_skin, "whole": True,
                                                  "iters": _smooth_iters, "lam": _smooth_lam},
                                       "error": msg})
            break
        _prev = fs.archive_canonical(reheat_path, _tag, manifest["stages"])
        _pub = fs.publish_file(_out_s, reheat_path)
        _sidx = len(manifest["stages"])
        manifest["stages"].append({"stage": _tag, "tool_rev": ws2.SMOOTH_REV,
                                   "params": {"pieces": _bad_skin, "whole": True,
                                              "iters": _smooth_iters, "lam": _smooth_lam,
                                              "round": _r},
                                   "before_worst_p999": round(_prev_worst, 3),
                                   "out": reheat_path, "artifact": _out_s,
                                   "previous": _prev, "sha256": _pub})
        print(f"FLOW {_tag} {','.join(_bad_skin)}（{_smooth_iters} 轮，第 {_r}/{_max_rounds} 次）")
        before_gate, before_rep = gate, rep
        before_rc, before_grc = rc, grc
        gate, a_prev, g_prev = _rerun_after_heal(_tag)
        _after_worst = fs.g6_skin_worst_p999(gate)
        manifest["stages"][_sidx]["after_worst_p999"] = round(_after_worst, 3)
        _accept, _why = fs.heal_decision(before_gate, gate, "g6_skin")
        if not _accept:
            _rollback_heal(_tag, _sidx, _prev, a_prev, g_prev,
                           before_rep, before_gate, before_rc, before_grc, _why)
            break
        print(f"FLOW gate(修后 {_tag}) {gate.get('verdict')}｜g6 "
              f"{((gate.get('g6') or {}).get('verdict'))}｜skin worst "
              f"{_prev_worst:.3f}×→{_after_worst:.3f}×")
        if _after_worst <= 0 or not fs.g6_should_continue_heal(
                _r, _max_rounds, _prev_worst, _after_worst):
            break
        _prev_worst = _after_worst
    # ── 段 3.75：G6t 躯干弯折自愈（轻量 1 轮整件平滑，最多 1 轮）──
    # 真实莲（tripo_part_4 1587v 长裙/袍身上段，锁躯干链后）：audit 四肢拉伸已 OK（cloth 1.81×），
    # 但 G6t 脊柱弯 70° 仍 3.31× / +32.3mm（rebuild power=8 的过渡带过陡）。整件平滑 1 轮
    # （lam 0.5）→ G6t 2.62× / +22.9mm，audit 2.43×，两边同时过阈；平滑 3 轮以上 audit 反升 3.11×。
    _g6t = gate.get("g6t") or {}
    _g6t_worst = (_g6t.get("worst") or {}).get("part")
    if "FAIL" in str(_g6t.get("verdict") or "") and _g6t_worst and _g6t_worst in bpy.data.objects:
        _g6t_before = {"verdict": _g6t.get("verdict"), "worst": _g6t.get("worst")}
        before_gate, before_rep = gate, rep
        before_rc, before_grc = rc, grc
        from tools.weight import weight_smooth as ws3
        _t_it = int(o.get("g6t-smooth-iters", 1))
        _out_s = fs.versioned_path(_base_reheat, "g6t_smooth")
        sargs = ["--", "--whole", "1", "--piece", str(_g6t_worst),
                 "--iters", str(_t_it), "--lam", str(o.get("smooth-lam", 0.5)),
                 "--out", _out_s]
        rc_s = ws3.main(sargs)
        if rc_s != 0:
            msg = f"weight_smooth rc={rc_s}"
            print(f"FLOW g6t_smooth 失败（{msg}）；保留上一版权重", file=sys.stderr)
            manifest["stages"].append({"stage": "g6t_smooth", "tool_rev": ws3.SMOOTH_REV,
                                       "params": {"pieces": [str(_g6t_worst)], "whole": True,
                                                  "iters": _t_it, "lam": float(o.get("smooth-lam", 0.5))},
                                       "error": msg})
        if rc_s == 0:
            _prev = fs.archive_canonical(reheat_path, "g6t_smooth", manifest["stages"])
            _pub = fs.publish_file(_out_s, reheat_path)
            _sidx = len(manifest["stages"])
            manifest["stages"].append({"stage": "g6t_smooth", "tool_rev": ws3.SMOOTH_REV,
                                       "params": {"pieces": [str(_g6t_worst)], "whole": True,
                                                  "iters": _t_it, "lam": float(o.get("smooth-lam", 0.5))},
                                       "before": _g6t_before,
                                       "out": reheat_path, "artifact": _out_s,
                                       "previous": _prev, "sha256": _pub})
            print(f"FLOW g6t_smooth {_g6t_worst}（{_t_it} 轮）")
            gate, a_prev, g_prev = _rerun_after_heal("g6t_smooth")
            _after_g6t = (gate.get("g6t") or {}).get("worst")
            manifest["stages"][_sidx]["after"] = {
                "verdict": (gate.get("g6t") or {}).get("verdict"), "worst": _after_g6t}
            _accept, _why = fs.heal_decision(before_gate, gate, "g6t")
            if not _accept:
                _rollback_heal("g6t_smooth", _sidx, _prev, a_prev, g_prev,
                               before_rep, before_gate, before_rc, before_grc, _why)
            else:
                print(f"FLOW g6t_smooth 采纳：G6t "
                      f"{fs.g6t_worst_p999(before_gate):.3f}×→{fs.g6t_worst_p999(gate):.3f}×")
    manifest["gate"] = gate.get("verdict")
    manifest["reports"] = {"audit": audit_path, "gate": gate_path}
    if os.path.isfile(reheat_path):
        manifest["final_blend"] = {"path": reheat_path, "sha256": _sha256(reheat_path)}
    print(f"FLOW gate {gate.get('verdict')}（G1 分件 / G2 覆盖 / G3 死骨 / G4 单骨占比）")

    # ── 段 4：视觉联审（默认出图；`--no-views` 才关）──
    # 为什么默认开：12-07 一天里三次「读数安静、画面上在崩」都是人肉补渲才发现的。
    # 指望下一个人记得截图是不现实的，所以把「跑完就有图」写进流程本身。
    vrc = 0
    if flow_args.views_enabled(o):
        vargs = flow_args.views_args(o, work, tag="flow")
        _verr = ""
        try:
            vrc = bind_views.main(vargs)
        except Exception as e:  # 视图崩溃不能吃掉 manifest/判词，也不能静默当成功
            vrc = 1
            _verr = "%s: %s" % (type(e).__name__, e)
            print("FLOW views 异常（%s）；继续收口写 manifest" % _verr, file=sys.stderr)
        vout = vargs[vargs.index("--outdir") + 1]
        sheet = os.path.join(vout, "flow_sheet.png")
        # tools/viewer/sheet.py 默认每 2 行一页：多状态时产物是 flow_sheet_p1..pN.png，不是 flow_sheet.png。
        # 旧流程只登记不存在的 flow_sheet.png（sha=None）并报成功 —— 现在按实际产物登记。
        import glob as _glob
        _sheets = ([sheet] if os.path.exists(sheet)
                   else sorted(_glob.glob(os.path.join(vout, "flow_sheet_p*.png"))))
        vstage = {"stage": "views", "tool_rev": bind_views.VIEWS_REV,
                  "params": {"preset": vargs[vargs.index("--preset") + 1],
                             "views": vargs[vargs.index("--views") + 1],
                             "heat": "--heat" in vargs},
                  "out": _sheets[0] if _sheets else sheet,
                  "sheets": _sheets,
                  "sheet_records": fs.sheet_records(_sheets),
                  "sha256": _sha256(_sheets[0]) if _sheets else None}
        if _verr:
            vstage["error"] = _verr
        elif vrc != 0:
            vstage["error"] = "views_rc=%d" % vrc
        manifest["stages"].append(vstage)
        if _verr or vrc != 0:
            print("FLOW views 未成功（rc=%d%s）：交付时不能当已看图验证"
                  % (vrc, "，" + _verr if _verr else ""), file=sys.stderr)
        elif not _sheets:
            print("FLOW views 返回 rc=0 但没有任何汇总表产物：交付不完整", file=sys.stderr)
            vstage["error"] = "views_no_sheet"
            vrc = vrc or 4
        else:
            print("FLOW views -> %s" % "，".join(_sheets))
    else:
        print("FLOW views 跳过（--no-views）：这次没有图，交付时别当已验证")

    mp = _flush_manifest()
    print(f"FLOW manifest -> {mp}")
    print(f"FLOW verdict {manifest.get('verdict')}｜gate {manifest.get('gate')}")
    views = flow_args.views_enabled(o)
    qa = _shadow_qa(manifest, rc, grc, vrc, views)
    old_rc = fs.old_rc_of(rc, grc, views, vrc)
    print(vm.shadow_line("bind_flow", old_rc, qa))
    if grc != 0:
        print("FLOW 闸门未过：这份产物不许当基线（见 04_gate.json）", file=sys.stderr)
    return _flow_rc(old_rc, qa)


if __name__ == "__main__":
    ensure_utf8_stdio()
    sys.exit(main())
