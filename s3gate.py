"""s3gate.py — S3 白模体检一条命令总判定（P1，2026-12-02 瓶颈分析落地件）

    python _rigcheck\\run.py s3gate x.obj|x.glb [--json out.json]

为什么再写一个：S3 停止条件是「三数过关 + 逐件复核 + 目视完整 + 参考图对照」四段，
但工具侧散在 obj_peek / part_peek / rigfit 三条命令里——同批文件解析 4~5 遍（docs/705），
且没有一条命令给 pass/fail 退出码与机读 JSON（三工具 rc 全 0，判定只在人读文本）。
本命令合成一次判定，**零新判据**（用户拍板纪律，规则全部引用既有单源）：

  PASS              无阻断无提醒 → S3 出口成立（S3.5 / S4b 二选一，禁止直接 S4）
  PASS_WITH_LIMITS  有提醒项（岛数闸门/零 UV/碎件处置候选/朝向待复核…）→ 带 known_limits 继续
  BLOCKED           有阻断项：pc 面数超档 / 焊后仍 >100 块（焊救不了）/ 面骨比绑不动档

判定语义与已定案口径逐条对齐：
  未焊件是处理步骤不是缺陷（docs/400「进门先焊」）→ NEEDS_WELD = PASS_WITH_LIMITS；
  碎/开壳 suspect = 处置候选 ≠ 必须重生成，目检定夺（docs/704 §八、docs/712、锐评台账）→
  PART_SUSPECT 不阻断；真正的重生成门槛是视觉完整性缺失，那是人工出口（本命令点名提示）。
与 rigfit 的分工：rigfit 面向「开绑前该撞哪堵墙」（S4 预检、含 bone 档位参数）；
s3gate 面向「S3 基准版出口成不成立」——焊接/UV/逐件三项以本文件口径为准，
rigfit 里这三行不再重复计入（防 docs/705 同数多读）；其余行（预算/面骨比/翻面/朝向/关节带）直搬。

输出契约：--json 落 {file, src_sha, s3gate_rev, verdict, rc, checks:[{code,level,detail,action}],
readouts:{三数/件数/suspect/岛数}}；退出码 = verdict 映射（BLOCKED → 1）。
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rigcheck_util  # noqa: E402
from rigcheck_util import (BUDGET_TIERS, UV_ISLAND_GATE, S3_COMPONENT_GATE,  # noqa: E402
                           S3_WELDED_OK_GATE, repo_rel, sha256_of, face_pressure)

rigcheck_util.ensure_utf8_stdio()

# 判定规则版本（≠ part_peek.TOOL_REV：那是读数口径，这是总判定合成规则）。改规则必须 +1。
S3GATE_REV = 1
RC = {"PASS": 0, "PASS_WITH_LIMITS": 0, "BLOCKED": 1}
_ORDER = {"PASS": 0, "PASS_WITH_LIMITS": 1, "BLOCKED": 2}


def _row(checks, code, level, detail, action=""):
    checks.append({"code": code, "level": level, "detail": detail, "action": action})


def _escalate(worst, level):
    return level if _ORDER[level] > _ORDER[worst] else worst


def _suspect_rows(checks, parts):
    """part_peek 的 suspect → S3 口径两行（docs/704 §八：处置候选 ≠ 必须重生成）。"""
    sus = [p for p in parts if p.get("suspect")]
    if not sus:
        _row(checks, "PARTS_OK", "PASS", f"焊后 {len(parts)} 件全部健康（无可疑件）")
        return
    cats = {}
    for q in sus:
        for w in q["suspect"].split():
            k = "".join(ch for ch in w if not ch.isdigit() and ch != "%")
            cats[k] = cats.get(k, 0) + 1
    detail = f"可疑件 {len(sus)}/{len(parts)}（" + " ".join(f"{k}{v}" for k, v in cats.items()) + "）"
    hard = [q for q in sus if "碎" in q["suspect"] or "开壳" in q["suspect"]]
    if hard:
        _row(checks, "PART_SUSPECT", "PASS_WITH_LIMITS", detail,
             "碎/开壳件先 mesh_render/变体页目检定夺，确认缺面才送生成端局部重建"
             "（docs/704 §八：非流形/边界边多不是重生成理由）")
    else:
        _row(checks, "PART_WARN", "PASS_WITH_LIMITS", detail,
             "薄壳/非流形占比级提醒：裙片发片属正常开放薄面（docs/712），目检定夺")


def gate_obj(path, intent="bind"):
    """OBJ 白模：三数 obj_peek、逐件 part_peek、岛数 uv_peek、预算 rigfit——全部既有实现。"""
    import obj_peek
    import part_peek
    import mesh_topology
    checks = []
    r = {"file": repo_rel(path), "src_sha": sha256_of(path, short=16), "s3gate_rev": S3GATE_REV,
         "ext": ".obj", "readouts": {}}

    topo = mesh_topology.build(path)
    pk = obj_peek.peek(path, topo=topo)
    ro = r["readouts"]
    ro.update(verts=pk["verts"], faces=pk["faces"], tri_equiv=pk["tri_equiv"],
              components=pk["components"], weld_components=pk["weld_components"],
              dup_verts=pk["dup_verts"], boundary_edges=pk["boundary_edges"],
              nonmanifold_edges=pk["nonmanifold_edges"], flip_edges=pk["flip_edges"],
              uv_vt=pk["uv"], uv_islands=None)

    # ① 焊接三数（docs/400：进门先焊——未焊是步骤；焊后仍 >100 块才是拓扑死路）
    if pk["components"] > S3_COMPONENT_GATE:
        wc = pk["weld_components"]
        if wc > S3_WELDED_OK_GATE:
            _row(checks, "WELD_STUCK", "BLOCKED",
                 f"未焊且焊不动：连通块 {pk['components']:,}，0.1mm 模拟合并后仍 {wc:,} 块",
                 "缝是拓扑不是输出端——回生成端降件数/重出（docs/400/705）")
        else:
            _row(checks, "NEEDS_WELD", "PASS_WITH_LIMITS",
                 f"当前未焊：连通块 {pk['components']:,}、重合顶点 {pk['dup_verts']:,}、"
                 f"边界边 {pk['boundary_edges']:,}；0.1mm 模拟焊后 → {wc} 块（焊有效）",
                 "genintake 入库链会焊；焊后件重跑本命令出最终判定（已绑权重件禁焊）")
    else:
        _row(checks, "WELD_OK", "PASS",
             f"连通块 {pk['components']}（焊后 {pk['weld_components']}）、重合顶点 {pk['dup_verts']}、"
             f"边界边 {pk['boundary_edges']:,}")

    # ② 逐件（part_peek 焊后口径 + b/χ 分型，docs/712；壳数读数 docs/721 判别器）
    pa = part_peek.analyze(path, topo=topo, with_bowtie=False)
    parts = pa.get("parts") or []
    ro.update(parts_total=len(parts), shells=pa.get("shells"), shell_merges=pa.get("shell_merges"),
              suspect=sum(1 for p in parts if p.get("suspect")))
    _suspect_rows(checks, parts)

    # ③ UV 闸门（岛数单源 UV_ISLAND_GATE；只管采样型取色，结构型平涂不受限 docs/106）
    if pk["uv"] == 0:
        _row(checks, "UV_ABSENT", "PASS_WITH_LIMITS", "零 vt（当前件未带 UV）",
             "单网格走 S4a 网页 Smart UV（Save 后导出 UV-only 件），拆分件直接 S5a（s4a-smart-uv/docs/730）")
    else:
        det = f"{pk['uv']:,} 条 vt"
        lvl = "PASS"
        try:
            import uv_peek
            fvs, fvts, vt, vc, _m, _t = uv_peek.parse_uv(path)
            isl = uv_peek.uv_island_count(fvs, fvts, vt, vc)
            ro["uv_islands"] = isl
            det += f"；UV 岛 {isl:,}"
            if isl > UV_ISLAND_GATE:
                lvl = "PASS_WITH_LIMITS"
                det += f"（>{UV_ISLAND_GATE} 禁采样型取色/反投）"
        except Exception as e:
            det += f"；岛数异常 {type(e).__name__}"
        _row(checks, "UV_GATE", lvl, det)

    # ④ rigfit 直搬（预算/面骨比/翻面/材质/朝向/关节带；焊接/UV/逐件三行已由 ①②③ 出，跳过防重复）
    import rigfit
    # 2026-12-06：pk/pa 已经在上面算过，直接共享给 rigfit；别让 ⑨ 逐件健康再解析一遍。
    rows, _verdict, _head = rigfit.fit(
        path, intent=intent,
        readout={"peek": pk, "parts": pa, "topo": topo, "skip_uv": True})
    _skip = {"焊接", "UV", "逐件健康"}
    _code = {"面数": "TRI_BUDGET", "面骨比": "FACE_BONE_RATIO", "翻面/薄片": "FLIP_SHEET",
             "材质": "MTL_MISSING", "朝向": "FACING", "关节带": "JOINT_LOOPS"}
    for lv, title, detail, action in rows:
        if title in _skip:
            continue
        _row(checks, _code.get(title, title),
             {"OK": "PASS", "WARN": "PASS_WITH_LIMITS", "BLOCKED": "BLOCKED"}[lv], detail, action or "")

    return checks, r


def gate_glb(path, intent="bind"):
    """GLB 进门件（纯 GLB 生成源，docs/704）：几何面 part_peek、岛数 glb_uv_peek。
    glb_gate 的 FAIL 面向交付口径——未绑生成件 RIG_NO_SKIN 是预期状态，不搬进 S3 闸门；
    已绑件（有 skin）只提醒拓扑冻结，交付判定走 deliver/glb_probe。"""
    import io
    import contextlib
    import part_peek
    checks = []
    r = {"file": repo_rel(path), "src_sha": sha256_of(path, short=16), "s3gate_rev": S3GATE_REV,
         "ext": ".glb", "readouts": {}}
    ro = r["readouts"]

    pa = part_peek.analyze(path)
    parts = pa.get("parts") or []
    tri = pa.get("faces", 0)  # glTF 只认三角面（docs/114），faces 即 tri 数
    ro.update(verts=pa.get("verts"), tri=tri, parts_total=len(parts),
              shells=pa.get("shells"), shell_merges=pa.get("shell_merges"),
              suspect=sum(1 for p in parts if p.get("suspect")), uv_islands=None)
    _suspect_rows(checks, parts)

    lv, note, act = face_pressure(tri, intent)
    _row(checks, "TRI_BUDGET", {"OK": "PASS"}.get(lv, lv),
         f"三角 {tri:,}" + (f"（{note}）" if note else ""),
         act or ("本地减面=丢 UV+贴图（docs/119 §二）" if lv != "OK" else ""))

    try:
        import glb_gate
        g = glb_gate.gate(path)
        if g.get("skins") or g.get("joints"):
            _row(checks, "RIGGED_NOTE", "PASS_WITH_LIMITS",
                 f"已绑（skin {g.get('skins', 0)} / joints {g.get('joints', 0)}）",
                 "有权重禁焊/改拓扑（耀星教训）；交付判定走 deliver + glb_probe，别用 s3gate")
    except Exception as e:
        _row(checks, "GLB_GATE_READ", "PASS_WITH_LIMITS", f"绑定事实读取异常 {type(e).__name__}")

    try:
        import glb_uv_peek
        tmp = os.path.join(os.environ.get("TEMP", "/tmp"), "s3gate_glbuv.json")
        with contextlib.redirect_stdout(io.StringIO()):   # 取数不刷屏（完整读数请直跑 glb_uv_peek）
            glb_uv_peek.main(path, json_out=tmp)
        rep = json.load(open(tmp, encoding="utf-8"))
        os.remove(tmp)
        isl = rep.get("uv_islands")
        ro["uv_islands"] = isl
        if rep.get("vt", 0) == 0:
            lvl, det = "PASS_WITH_LIMITS", "零 UV（白模生成源；单网格走 S4a 网页展 UV，拆分件直接 S5a）"
        else:
            lvl = "PASS_WITH_LIMITS" if (isl or 0) > UV_ISLAND_GATE else "PASS"
            det = f"UV 岛 {isl}（判读 {rep.get('verdict_code')}）"
        _row(checks, "UV_GATE", lvl, det)
    except Exception as e:
        _row(checks, "UV_GATE", "PASS_WITH_LIMITS", f"岛数读数异常 {type(e).__name__}: {e}")
    return checks, r


def gate(path, intent="bind"):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".obj":
        checks, r = gate_obj(path, intent)
    elif ext in (".glb", ".gltf"):
        if ext == ".gltf":
            raise SystemExit("[s3gate] .gltf+外部分体走 Blender/convert；s3gate 吃 .obj / .glb（docs/114）")
        checks, r = gate_glb(path, intent)
    elif ext == ".fbx":
        raise SystemExit("[s3gate] FBX 不能直接进体检链——先 "
                         "blender -b -P _rigcheck\\fbx_to_obj.py -- <in.fbx> <out.obj>（docs/714 §五）")
    elif ext == ".blend":
        raise SystemExit("[s3gate] blend 走 run.py audit/budget；s3gate 吃生成件 .obj / .glb")
    else:
        raise SystemExit(f"[s3gate] 不认识的类型 {ext}：吃 .obj / .glb")
    verdict = "PASS"
    for c in checks:
        verdict = _escalate(verdict, c["level"])
    r.update(verdict=verdict, rc=RC[verdict], checks=checks)
    return r


def render(r):
    lines = [f"== s3gate {r['file']}（{r['ext']}, src={r['src_sha']}, rev={r['s3gate_rev']}） =="]
    mark = {"PASS": "√", "PASS_WITH_LIMITS": "!", "BLOCKED": "×"}
    for c in r["checks"]:
        lines.append(f" {mark[c['level']]} {c['code']:16s} {c['detail']}")
        if c["action"]:
            lines.append(f"     -> {c['action']}")
    n_b = sum(1 for c in r["checks"] if c["level"] == "BLOCKED")
    n_w = sum(1 for c in r["checks"] if c["level"] == "PASS_WITH_LIMITS")
    tail = {"PASS": "S3 出口成立：S3.5 网页 UV→贴图 / S4b 拆分→补全 二选一，不得直接 S4（S3 卡硬闸 6）",
            "PASS_WITH_LIMITS": f"{n_w} 项提醒——known_limits 记明后按出口继续",
            "BLOCKED": f"{n_b} 项阻断——先处理再重跑本命令"}[r["verdict"]]
    lines.append(f"判定 {r['verdict']}：{tail}")
    lines.append("人工出口（工具不判）：灰模正/背目视完整 + 三视角并排对照 参考图/views/ 无面桥嫌疑"
                 "（s3-inspection §对照闸；白模对照已接——离线等价物 _rigcheck/view_compare.py --mode gray，"
                 "叠加尺子 run.py overlay）")
    return "\n".join(lines)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    intent = "bind"
    if "--bind-intent" in argv:
        i = argv.index("--bind-intent")
        if i + 1 >= len(argv):
            print("--bind-intent 需要参数值（bind|static）")
            return 2
        intent = argv[i + 1]
        del argv[i:i + 2]
    if intent not in ("bind", "static"):
        print("--bind-intent 只认 bind|static")
        return 2
    if "--json" in argv:
        i = argv.index("--json")
        if i + 1 >= len(argv):
            print("--json 需要参数值")
            return 2
        out = argv[i + 1]
        del argv[i:i + 2]
    if not argv:
        print(__doc__)
        return 2
    p = argv[0]
    if not os.path.exists(p):
        raise SystemExit(f"找不到 {p}")
    t0 = time.time()
    r = gate(p, intent)
    print(render(r))
    print(f"（耗时 {time.time() - t0:.1f}s）")
    if out:
        d = os.path.dirname(os.path.abspath(out))
        os.makedirs(d, exist_ok=True)
        with open(out, "w", encoding="utf-8") as f:
            json.dump(r, f, ensure_ascii=False, indent=1)
        print(f"json → {out}")
    return r["rc"]


if __name__ == "__main__":
    sys.exit(main())
