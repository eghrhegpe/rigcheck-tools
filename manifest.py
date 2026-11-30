"""manifest.py — 把闸门/探针结果固化成 asset.json（P1 基线）

    python manifest.py --asset ch_congyu --kind character --source "..." \
        --blend PATH --glb PATH --gate reports/glb_gate_x.json --probe reports/probe_x.json \
        --bind no-weights --out DIR/asset.json

status 由事实推导，不手填：
    BLOCKED            闸门 FAIL，或绑定不成立
    PASS_WITH_LIMITS   闸门 PASS 但探针有超线姿态（须在 known_limits 里写明）
    PASS               全绿
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime


def load(p):
    if not p or not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def merge_limits(old, new, reset=False):
    """known_limits 的保全规则：与 refs 同一套——重跑 manifest 不主动洗掉手工条目。

    - reset=True：显式清空（只保留本次 --note）；
    - new 为空：**保留旧条目**（这是 2026-11-28 多次「重跑 deliver 洗掉 known_limits」的根因）；
    - 否则：以本次 --note 为新列表（保持 deliver「一次给全量」的语义）。
    """
    old = list(old or [])
    new = list(new or [])
    if reset:
        return new
    return new if new else old


# 仓库根 = _rigcheck/ 的上一级。比较用 normcase（Windows 大小写不敏感），
# 输出用原始大小写——否则 Windows 上 relpath 会把 README.md 写成 readme.md，
# Linux 侧大小写敏感时解不开（R11-F4 / 分发测试实测）。
_REPO_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir))
_REPO_ROOT = os.path.normcase(_REPO_PATH)


def _norm(p):
    """把交付文件路径归一化：仓库内的绝对路径转成相对仓库根的相对路径（正斜杠、保留大小写）。

    资产 .blend/.glb 按白名单不进 git，asset.json 若锁死绝对路径，
    换机器/挪目录即失效（莲交付件丢失即此隐患）。统一存相对路径更稳。
    """
    if not p:
        return p
    absp = os.path.abspath(p)
    norm = os.path.normcase(absp)
    try:
        if norm == _REPO_ROOT or norm.startswith(_REPO_ROOT + os.sep):
            # 正斜杠：Windows 上 os.path.relpath 会给反斜杠，asset.json 跨平台（Linux 渲染机/
            # 网页 viewer）解不开——与 backup_manifest.sha256 / status.json 的正斜杠口径统一（R10-F4）。
            return os.path.relpath(absp, _REPO_PATH).replace(os.sep, "/")
    except ValueError:
        # 跨盘符等无法求相对路径的情形，保留原样
        pass
    return p


# 只对这几个键做数字转换。其余一律留字符串——`model=3.10` 若被转成 float 会变 3.1，
# 版本号这类标识一旦被数值化就再也还原不回来（2026-11-29）。
_GEN_NUMERIC = {"cost", "cost_credits", "face_count", "face_count_target",
                "islands", "texel", "seed", "seconds"}


def _coerce(k: str, v: str):
    """`--gen pbr=true` → True；`--gen cost=40` → 40；`--gen model=3.10` → "3.10"。"""
    low = v.strip().lower()
    if low in ("true", "yes"):
        return True
    if low in ("false", "no"):
        return False
    if k not in _GEN_NUMERIC:
        return v
    try:
        return int(low)
    except ValueError:
        pass
    try:
        return float(low)
    except ValueError:
        return v


def _parse_gen(pairs, variants):
    """把 `--gen k=v` / `--gen-variant "path|verdict|note"` 收成 generation 节。

    为什么不另立 gen.json：同资产 N 个生成件就是 N 份台账，撞 AGENTS「单台账」纪律，
    还要扩 .gitignore 白名单与 viewer glob。生成端信息放这里，交付实测仍归 files/checks，
    两边各管一段、一份文件说完（docs/124 §五）。
    """
    if not pairs and not variants:
        return None
    gen = {}
    for p in pairs:
        if "=" not in p:
            raise SystemExit(f"--gen 要写成 key=value：{p!r}")
        k, v = p.split("=", 1)
        k = k.strip()
        if k == "variants":
            raise SystemExit("variants 用 --gen-variant 传，不要塞进 --gen")
        gen[k] = _coerce(k, v)
    out = []
    for v in variants:
        parts = [x.strip() for x in v.split("|")]
        item = {"path": _norm(parts[0])}
        if len(parts) > 1 and parts[1]:
            item["verdict"] = parts[1]
        if len(parts) > 2 and parts[2]:
            item["note"] = parts[2]
        out.append(item)
    if out:
        gen["variants"] = out
    return gen


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset", required=True)
    ap.add_argument("--kind", default="character")
    ap.add_argument("--source", default="")
    ap.add_argument("--blend")
    ap.add_argument("--glb")
    ap.add_argument("--gate")
    ap.add_argument("--probe")
    ap.add_argument("--anim", help="anim_probe.py 输出的 JSON（真实动作逐帧形变）")
    ap.add_argument("--bind", default="-", help="ok / no-weights / no-modifier / names-mismatch / -")
    ap.add_argument("--note", action="append", default=[])
    ap.add_argument("--reset-limits", action="store_true",
                    help="显式清空 known_limits 再只写本次 --note"
                         "（默认：--note 为空时保留旧条目，防止重跑洗掉）")
    ap.add_argument("--gen", action="append", default=[],
                    metavar="K=V",
                    help="生成端信息，可重复：vendor=hunyuan model=3.0 topology=triangle "
                         "job=<id> ref=<相对路径> cost=40")
    ap.add_argument("--gen-variant", action="append", default=[],
                    metavar="PATH|VERDICT|NOTE",
                    help="同资产的多个生成件，可重复（小春=混元件+tripo 件）："
                         "\"obj原始模型（混元3d-3.0）/小春.obj|rigfit OK|1 连通块\"")
    ap.add_argument("--ref-art", default="",
                    help="基准立绘（设定图）相对资产目录的路径，如 "
                         "校服-三视图/立绘姿势/朝武芳乃-原始立绘.png；"
                         "写进 asset.json 的 refs.character_art，"
                         "run.py overlay / --all 就靠它自动取基准")
    ap.add_argument("--ref-view", action="append", default=[],
                    metavar="OUTFIT.KEY=REL",
                    help="服装视角登记（存储 v2 权威层），可重复。OUTFIT=服装名（如 常服），"
                         "KEY=character_art/front/left/right/back/tpose/figma/lineart；"
                         "REL=资产目录相对路径（指向任意现有位置，不搬文件）。"
                         "KEY=character_art 写 refs.outfits.<服装>.character_art，"
                         "其余写 refs.outfits.<服装>.views.<KEY>。"
                         "单服装资产可不建 outfits，用 --ref-art 一条即够。")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    gate = load(args.gate)
    probe = load(args.probe)
    anim = load(args.anim)

    # probe/anim 报告的必需字段护栏（R15-F9 收尾）：探针顶层字段全走 .get() 容错，
    # 探针改字段名 → 这里读出 None/0 → asset.json 静默缺块（gate 段早有 raise 护栏，这两段没有）。
    # frames 条目字段是直接下标（KeyError 会炸），顶层才是静默面——这里只挡顶层必需键。
    _REQUIRED = {
        # R17-F1：poses_blocked/blocked_bones/named_poses 是 run.py「.blend 空跑→GLB 补跑」
        # 的触发源（run.py:458-459 .get(...,0) 静默归零会让空跑伪装成通过），必须进护栏。
        "--probe": ("--probe", probe, ("armature", "gate_mm", "height_m", "poses_run", "failed_poses",
                                       "poses_blocked", "blocked_bones", "named_poses")),
        "--anim": ("--anim", anim, ("armature", "gate_mm", "frames")),
    }
    for flag, doc_json, required in _REQUIRED.values():
        if doc_json is None:
            continue
        missing = [k for k in required if k not in doc_json]
        if missing:
            raise SystemExit(
                f"{flag} {args.probe if flag == '--probe' else args.anim} 缺必需字段：{missing}\n"
                f"探针报告 schema 变了？manifest 消费端按字段名取值，缺了会静默写 None/0。"
                f"重跑对应探针，或修 manifest 的消费字段。")

    # gate 报告必须对得上当前 --glb：manifest 按文件路径匹配读数。
    # 旧版匹配不到就静默丢掉 geometry/rig/glb_gate 整段，asset.json 看着生成了其实缺块。
    if args.gate and gate is None:
        raise SystemExit(f"--gate 文件不存在或读不了：{args.gate}")
    rec = None
    if gate is not None and args.glb:
        target = os.path.normcase(os.path.abspath(args.glb))
        for r in gate.get("records", []):
            if os.path.normcase(os.path.abspath(r["file"])) == target:
                rec = r
                break
        if rec is None:
            raise SystemExit(
                f"--gate {args.gate} 里没有 {args.glb} 的记录。\n"
                "manifest 按文件路径匹配 gate 读数：换过交付文件（重导出/加贴图）后，"
                "必须对新文件重跑 python _rigcheck\\glb_gate.py，"
                "否则 geometry/rig/glb_gate 会整段缺失。")

    # refs / known_limits 都是**手工维护**的元数据：重跑 manifest 不该把它们洗掉。
    # 两者用同一套保全策略（merge_limits），别再一个保留一个覆盖（2026-11-29 的教训）。
    old_doc = {}
    if os.path.exists(args.out):
        try:
            with open(args.out, encoding="utf-8") as f:
                old_doc = json.load(f)
        except (OSError, ValueError):
            old_doc = {}
    refs = old_doc.get("refs") or {}
    if args.ref_art:
        refs["character_art"] = args.ref_art
    # 147 A4：checks 与 refs/known_limits 同等级保全（AGENTS「重跑 deliver 洗掉 known_limits」
    # 教训只修了手工元数据；机器段同样会洗——事后单独固化只传 --gate 时，旧 probe/anim
    # 段静默消失且无必需字段护栏、status_scan 不红）。保全策略：旧 checks 打底，本次
    # 传入的 flag 在其上覆盖（--gate 单传 → 保留旧 deform_probe/anim_probe 段，glb_gate 段刷新）。
    _kept_checks = dict(old_doc.get("checks") or {})
    # --ref-view：外科手术式写 refs.outfits（与 refs 保全策略同源：读旧 doc 合并，重跑不洗）。
    # 格式 OUTFIT.KEY=REL，KEY=character_art 进 outfits.<服装>.character_art，
    # 其余进 outfits.<服装>.views.<KEY>；路径指向任意现有位置（双轨），不搬文件。
    _VIEW_KEYS = {"front", "left", "right", "back", "tpose", "figma", "lineart"}
    for item in args.ref_view:
        eq = item.find("=")
        if eq <= 1 or eq + 1 >= len(item) or "." not in item[:eq]:
            raise SystemExit(f"--ref-view 格式应为 OUTFIT.KEY=REL：{item!r}")
        head, rel = item[:eq], item[eq + 1:]
        outfit, key = head.rsplit(".", 1)
        if key == "character_art":
            refs.setdefault("outfits", {}).setdefault(outfit, {})["character_art"] = rel
        elif key in _VIEW_KEYS:
            refs.setdefault("outfits", {}).setdefault(outfit, {}).setdefault("views", {})[key] = rel
        else:
            raise SystemExit(f"--ref-view 未知 KEY={key!r}（可用：character_art / {'/'.join(sorted(_VIEW_KEYS))}）")
    limits = merge_limits(old_doc.get("known_limits"), args.note, args.reset_limits)

    doc = {
        "asset": args.asset,
        "kind": args.kind,
        "source": args.source,
        "generated": datetime.now().astimezone().isoformat(timespec="seconds"),
        "files": {
            "blend": _norm(args.blend),
            "glb": _norm(args.glb),
            "blend_mb": round(os.path.getsize(args.blend) / 1048576, 1) if args.blend and os.path.exists(args.blend) else None,
            "glb_mb": round(os.path.getsize(args.glb) / 1048576, 1) if args.glb and os.path.exists(args.glb) else None,
        },
        "bind": args.bind,
        "known_limits": limits,
        **({"refs": refs} if refs else {}),
        # 147 A4：旧 checks 打底（与 refs 同条件省略：全新资产无 checks 时不写空键）
        **({"checks": _kept_checks} if _kept_checks else {}),
        # 输入侧：件从哪来（多件并存时列在 variants）。没传 --gen 就不写这个键，
        # 旧台账不受影响——存量资产不追认（docs/124 §五）。
        **({"generation": _parse_gen(args.gen, args.gen_variant)}
           if (args.gen or args.gen_variant) else {}),
    }

    if rec:
        doc["geometry"] = {
            "vertices": rec.get("vertices"),
            "triangles": rec.get("triangles"),
            "materials": rec.get("materials"),
            "images": rec.get("images"),
            "height_m": rec.get("height"),
            "up_extent": rec.get("up_extent"),
        }
        doc["rig"] = {
            "skins": rec.get("skins"),
            "joints": rec.get("joints"),
            "max_influences": rec.get("max_influences"),
            "weight_sum_range": rec.get("weight_sum_range"),
            "unweighted_vertices": rec.get("unweighted_vertices", 0),
            "animations": rec.get("animations"),
            "morph_targets": rec.get("morph_targets"),
        }
        doc["checks"] = doc.get("checks", {})
        doc["checks"]["glb_gate"] = {
            "verdict": rec.get("verdict"),
            "findings": [f for f in rec.get("findings", []) if f["level"] != "INFO"],
        }

    if probe:
        doc["checks"] = doc.get("checks", {})
        doc["checks"]["deform_probe"] = {
            "armature": probe.get("armature"),
            "poses_run": probe.get("poses_run"),
            "failed_poses": probe.get("failed_poses"),
            # 旋转被约束接管（Rigify 的 DEF 骨）的次数：>0 说明这份工程的形变数字不完整，
            # 不是资产坏，是量错了对象——得用 glb_probe.py 量导出的 GLB。
            "poses_blocked": probe.get("poses_blocked") or 0,
            "blocked_bones": probe.get("blocked_bones") or [],
            "gate_mm": probe.get("gate_mm"),
            "height_m": probe.get("height_m"),
            "worst": probe.get("worst", [])[:5],
            "bone_axis_outside": [
                {"bone": b["bone"], "outside": b["outside"], "stations": b["stations"],
                 "max_dist_mm": b["max_dist_mm"]}
                for b in probe.get("bone_axis", []) if b["outside"] > 0
            ][:6],
            "roll_flags": probe.get("roll_flags", [])[:6],
        }
        # 命名复合姿态（P2）：多骨同时摆，对接 forge 的绑定验收口径。
        # 单独成节，不并进 deform_probe 的 worst（那是单骨扫描）。
        np_runs = [r for r in probe.get("named_poses", []) if "gt_edge" in r]
        np_skipped = probe.get("named_pose_skipped") or 0
        if np_runs or np_skipped:
            # 一个姿态都没匹配到也要留痕：否则「0/48 通过」和「根本没跑」在 asset.json 里长得一样。
            doc["checks"]["deform_pose"] = {
                "named_pose_runs": probe.get("named_pose_runs"),
                "named_pose_failed": probe.get("named_pose_failed"),
                "named_pose_skipped": np_skipped,
                "named_pose_blocked": probe.get("named_pose_blocked") or 0,
                "worst": sorted(np_runs,
                                key=lambda r: (r["gt_edge"], r["max_mm"]), reverse=True)[:5],
            }

    if anim:
        frames = anim.get("frames", [])
        by_action = {}
        for f in frames:
            key = f["action"]
            cur = by_action.setdefault(key, {"max_mm": 0.0, "frames": 0, "worst_frame": None})
            cur["frames"] += 1
            if f["max_mm"] > cur["max_mm"]:
                cur["max_mm"] = f["max_mm"]
                cur["worst_frame"] = f["frame"]
        doc["checks"] = doc.get("checks", {})
        doc["checks"]["anim_probe"] = {
            "armature": anim.get("armature"),
            "gate_mm": anim.get("gate_mm"),
            "frames_sampled": len(frames),
            "by_action": by_action,
        }

    gate_bad = bool(rec and rec.get("verdict") == "FAIL")
    bind_bad = args.bind in {"no-weights", "no-modifier", "names-mismatch"}
    probe_bad = bool(probe and probe.get("failed_poses", 0) > 0)
    anim_bad = bool(anim and anim.get("gate_mm")
                    and any(a["max_mm"] > anim["gate_mm"] for a in
                            doc.get("checks", {}).get("anim_probe", {}).get("by_action", {}).values()))

    if gate_bad or bind_bad:
        doc["status"] = "BLOCKED"
    elif probe_bad or anim_bad:
        doc["status"] = "PASS_WITH_LIMITS"
    else:
        doc["status"] = "PASS"
    if anim_bad:
        worst = max(doc["checks"]["anim_probe"]["by_action"].items(), key=lambda kv: kv[1]["max_mm"])
        doc.setdefault("reasons", []).append(
            f"文件自带动作本身超线：{worst[0]} 帧 {worst[1]['worst_frame']} 达 {worst[1]['max_mm']:.0f}mm"
            f"（gate {anim['gate_mm']:.1f}mm）")
    if args.bind == "no-weights":
        doc.setdefault("reasons", []).append(
            "有顶点带权重的顶点数 < 网格顶点数（check_bind 的 weighted<verts），"
            "明细见 deliver 日志；注意这不等于「全部为空」，GLB 侧以 glb_gate/unweighted_vertices 为准")
    if gate_bad:
        doc.setdefault("reasons", []).append("GLB 结构性错误，见 checks.glb_gate.findings")

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    print(f"{doc['status']:<18} {args.asset}  → {args.out}")


if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    main()
