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


def _fsha(p):
    """交付件在**固化这一刻**的内容指纹（分块读，纯 stdlib）。

    为什么必须由 manifest 写：`backup_manifest.sha256` 是「全树重算」的快照，doctor 每次
    都覆盖它，于是 `status_scan` 的 mtime 复核只能证明「距上次重算以来没变」——真重导过
    只要跑过一次 doctor 就永久洗成 `copy_only`（2026-12-01 台账审计：8 件 mtime 比冻结晚
    1.3~16.3h，仓内最早的清单快照已晚于该 mtime，判据不可证伪）。随读数一起冻结的这份
    才是「探针所测的那份内容还在不在」的自证基准。件读不到 → None（判据退回备份清单）。
    """
    if not p or not os.path.exists(p):
        return None
    try:
        import hashlib
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for blk in iter(lambda: f.read(1 << 20), b""):
                h.update(blk)
        return h.hexdigest()
    except OSError:
        return None


def _resolve_out_ptr(raw):
    """asset.json 里的交付指针（仓库相对 / 绝对）→ 绝对路径。"""
    if not raw:
        return None
    return raw if os.path.isabs(raw) else os.path.join(_REPO_PATH, *raw.replace("\\", "/").split("/"))


def _rewrite_preserving(path, mutate):
    """外科式改一个已有 asset.json：只动 `mutate(doc)` 返回的键，保持原缩进与行尾。

    与 `--backfill-over` 同一套规矩（实测整份重跑会洗掉 geometry/rig 段），diff 才看得清
    是补数还是改版。改完 `raise SystemExit(0)` 由调用方决定。
    """
    with open(path, encoding="utf-8", newline="") as f:
        raw = f.read()
    doc = json.loads(raw)
    mutate(doc)
    lines = raw.splitlines()
    ind = (len(lines[1]) - len(lines[1].lstrip())) if len(lines) > 1 else 2
    nl = "\r\n" if "\r\n" in raw else "\n"
    txt = json.dumps(doc, ensure_ascii=False, indent=ind or 2).replace("\n", nl)
    if not raw.endswith("\n"):
        txt = txt.rstrip("\r\n")
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(txt)
    return doc


def files_sha(blend=None, glb=None, from_files=None):
    """交付件内容指纹 → `{"glb_sha": ..., "blend_sha": ...}`，写进 asset.json 的 files 段。

    这是「冻结时刻所测内容」的自证基准：`backup_manifest.sha256` 会被 doctor 全树重算覆盖，
    只能证明「距上次重算以来没变」。算不出的件 → 省略该键，`status_scan` 自动退回备份清单口径
    （判据变弱但不误杀）。`from_files` = 已写好的 files 段（事后补写时按指针解析文件）。
    """
    out = {}
    for key, path in (("blend", blend), ("glb", glb)):
        if not path and isinstance(from_files, dict):
            path = _resolve_out_ptr(from_files.get(key))
        h = _fsha(path) if path else None
        if h:
            out[f"{key}_sha"] = h
    if out and "sha_src" not in out:
        out["sha_src"] = "stamped" if from_files is not None else "freeze"
    return out


# 180 的 worst[:3] 指纹：同一轮 probe_deform 对同一件是确定性的，逐字相等才认定同轮
# （按文件名 reports/<asset>_deform.json 找会漏掉 unicorn_tripo 与 probe_frame_* 两种命名）。
def worst_fingerprint(rs):
    return [(w.get("bone"), w.get("max_mm"), w.get("gt_edge")) for w in (rs or [])[:3]]


def peak_of(all_poses):
    """all_poses 里**按 max_mm** 最坏的一条（台账「形变最坏」该用它）。

    探针的 `worst` 是按 `(gt_edge, max_mm)` 排序截断的（probe_deform.py:355），所以
    `worst[0].max_mm` 是「撕边最多的那个姿态的峰值」，不是全量峰值——8 件实测 7 件低报
    （芳乃 64.87 显示 vs 139.31 真值，碧蓝独角兽 48.77 vs 83.38），`worst_bone` 归因也跟着偏。
    """
    rows = [r for r in (all_poses or []) if isinstance(r.get("max_mm"), (int, float))]
    return max(rows, key=lambda r: r["max_mm"]) if rows else None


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
    ap.add_argument("--backfill-over", action="store_true",
                    help="只往现有 asset.json 补 checks.deform_probe.over_total（180），"
                         "不重跑整份 manifest（存量件重跑会改坏 rig.animations 等交付事实）")
    ap.add_argument("--stamp-sha", action="store_true",
                    help="只往现有 asset.json 的 files 段补交付件内容指纹（glb_sha/blend_sha，"
                         "标 sha_src=stamped），给 status_scan 一个不随 doctor 重算漂移的"
                         "新鲜度基准；不重跑探针、不动其它段")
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

    # 180：存量件补 over_total 只能外科式写。实测拿盘上旧报告重跑整份 manifest：
    # ① 缺 --gate → geometry/rig 整段消失（asset.json 看着生成了其实缺块）；
    # ② 补上 --anim 后 rig.animations 被换成 R21-F2 之前 blend 侧报告的幻影名
    #    （独角兽实测 5 个真动作只剩 2 个，reasons 也跟着指错动作）。
    # 所以这里只动一个键，并保持原缩进与行尾，diff 才看得清是补数还是改版。
    if args.backfill_over:
        if probe is None:
            raise SystemExit("--backfill-over 需要 --probe（真值来自探针 all_poses 全量）")
        with open(args.out, encoding="utf-8") as f:
            raw = f.read()
        doc = json.loads(raw)
        dp = (doc.get("checks") or {}).get("deform_probe")
        if not dp:
            raise SystemExit(f"{args.out} 没有 checks.deform_probe 段：先跑 deliver 再补")
        # 身份核对用 armature：实测两份不同资产的报告 gate_mm/height_m/poses_run 完全相同
        # （丛雨与独角兽都是 9.0 / 0.9995 / 438），只比这三项会放行拿错报告的补写。
        for k in ("armature", "gate_mm", "height_m", "poses_run"):
            if dp.get(k) is not None and probe.get(k) is not None and dp[k] != probe[k]:
                raise SystemExit(f"--probe 与 asset.json 的 {k} 不一致（{probe[k]} vs {dp[k]}）"
                                 f"——这份报告不是该件的，拒绝补写")
        rows = probe.get("all_poses") or []
        if not rows:
            raise SystemExit("--probe 的 all_poses 为空：没有全量姿态，补不出真值")
        # 同轮指纹：armature 相同也可能是重跑（丛雨盘上 congyu_tripo 与 probe_frame_congyu_sym
        # 就差 1 个 failed_poses）。worst[:3] 逐字相同才认定同一轮——实测三件全中，
        # 而按文件名 reports/<asset>_deform.json 找会漏掉 unicorn_tripo 与 probe_frame_* 两种命名。
        _k = worst_fingerprint
        if dp.get("worst") and _k(dp["worst"]) != _k(probe.get("worst") or []):
            raise SystemExit(f"--probe {os.path.basename(args.probe)} 的 worst[:3] 与 asset.json 不一致："
                             f"{_k(probe.get('worst') or [])} vs {_k(dp['worst'])}——不同探针轮次，拒绝混写")

        def _fill(d):
            p = d["checks"]["deform_probe"]
            p["over_total"] = sum((r.get("gt_edge") or 0) for r in rows)
            p["over_poses_listed"] = len(rows)
            p["over_src_probe"] = os.path.basename(args.probe)      # 出处自证：别再靠文件名猜
            p["over_src_generated"] = probe.get("generated")
            pk = peak_of(rows)                                      # 台账「形变最坏」该用的峰值
            if pk:
                p["peak_mm"], p["peak_bone"] = pk.get("max_mm"), pk.get("bone")
                p["peak_axis"], p["peak_deg"], p["peak_gt_edge"] = (
                    pk.get("axis"), pk.get("deg"), pk.get("gt_edge"))

        _rewrite_preserving(args.out, _fill)
        sub = sum((w.get("gt_edge") or 0) for w in (dp.get("worst") or []))
        new = load(args.out)["checks"]["deform_probe"]
        print(f"BACKFILL_OVER {args.out}：over_total={new['over_total']}（{len(rows)} 姿态全量，"
              f"源报告 {new['over_src_probe']} @ {new['over_src_generated']}）"
              f"｜旧 worst[:5] 子集和 {sub}"
              + (f"｜峰值补写 {new.get('peak_mm')}mm @ {new.get('peak_bone')}"
                 if new.get("peak_mm") is not None else "｜all_poses 无 max_mm，峰值未补"))
        raise SystemExit(0)

    # --stamp-sha：只给现有 asset.json 补交付件指纹（存量 8 件当年没记，判据只能靠会被
    # doctor 重算的 backup_manifest）。诚实标注基线建于此刻：sha_src="stamped" + 时刻，
    # status_scan 据此把新鲜度判据标成「自补写起」而不是「自冻结起」。
    if args.stamp_sha:
        if not os.path.exists(args.out):
            raise SystemExit(f"--stamp-sha 找不到 asset.json：{args.out}")

        def _stamp(d):
            fl = d.get("files") or {}
            d["files"] = {**{k: v for k, v in fl.items() if not k.endswith("_sha")},
                          **files_sha(from_files=fl), "sha_src": "stamped",
                          "sha_stamped": datetime.now().astimezone().isoformat(timespec="seconds")}

        doc = _rewrite_preserving(args.out, _stamp)
        fl = doc.get("files") or {}
        got = [k for k in ("blend_sha", "glb_sha") if fl.get(k)]
        print(f"STAMP_SHA {args.out}：{' '.join(got) or '两件都读不到，未写指纹'}"
              f"（基线自 {fl.get('sha_stamped')} 起，冻结之前的漂移查不出来）")
        raise SystemExit(0)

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
            # 冻结指纹：status_scan 的新鲜度判据优先比这个，而不是会被 doctor 重算覆盖的
            # backup_manifest.sha256（后者只能证明「距上次重算以来没变」）
            **files_sha(blend=args.blend, glb=args.glb),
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
        # 180：worst 是「最坏前几条」，把它们的 gt_edge 相加当「超线边总数」会低报 3.6~16 倍
        # （实测 8 件：独角兽 1,545 显示 vs 6,247 真值、祭 6,625 vs 105,733）。
        # 真值在探针的 all_poses（截断前全量），固化成 over_total 随读数一起走。
        _ap = probe.get("all_poses") or []
        # 峰值同族补第二个数（12-01 审计）：worst 按 gt_edge 排序截断，`worst[0].max_mm` 是
        # 「撕边最多姿态的峰值」而非全量峰值——8 件实测 7 件低报（芳乃 64.87 vs 真 139.31）。
        _pk = peak_of(_ap)
        doc["checks"]["deform_probe"] = {
            "armature": probe.get("armature"),
            "poses_run": probe.get("poses_run"),
            "failed_poses": probe.get("failed_poses"),
            "over_total": sum((r.get("gt_edge") or 0) for r in _ap) if _ap else None,
            "over_poses_listed": len(_ap) or None,
            **({"peak_mm": _pk.get("max_mm"), "peak_bone": _pk.get("bone"),
                "peak_axis": _pk.get("axis"), "peak_deg": _pk.get("deg"),
                "peak_gt_edge": _pk.get("gt_edge")} if _pk else {}),
            # 出处随数走（181）：存量件吃过亏——报告按「件」命名（unicorn_tripo / probe_frame_*），
            # 按 reports/<asset>_deform.json 猜会认错轮次
            "src_report": os.path.basename(args.probe),
            "probe_generated": probe.get("generated"),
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
        # 180：逐边跨帧最坏是动作侧真值（anim_probe L118-124 已算，manifest 原先丢掉不固化）；
        # by_action[k].frames 只是「采样到的帧数」（deliver --step 默认 4），不是动作总帧数——
        # 原先 app.js 直接标「N 帧」，25% 采样冒充全片。键名改成 frames_sampled，让口径自己说话。
        es = {e.get("action"): e for e in (anim.get("edge_summary") or [])}
        by_action = {}
        for f in frames:
            key = f["action"]
            cur = by_action.setdefault(key, {"max_mm": 0.0, "frames_sampled": 0, "worst_frame": None})
            cur["frames_sampled"] += 1
            if f["max_mm"] > cur["max_mm"]:
                cur["max_mm"] = f["max_mm"]
                cur["worst_frame"] = f["frame"]
        for key, cur in by_action.items():
            cur["frames"] = cur["frames_sampled"]        # 旧键保留（存量 asset.json 与 status_scan 在读）
            e = es.get(key) or {}
            cur["edges_over_gate"] = e.get("edges_over_gate")
            cur["edges_total"] = e.get("edges_total")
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
