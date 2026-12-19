"""g1gate.py — G1 白模出口体检一条命令总判定（P1，2026-12-02 瓶颈分析落地件）

文件名 `g1gate` 是历史工具卡号（旧 S3 = 白模体检），不是阶段名；阶段口径见 docs/017 §一。

    python _rigcheck\\run.py g1gate x.obj|x.glb [--json out.json]

为什么再写一个：S3 停止条件是「三数过关 + 逐件复核 + 目视完整 + 参考图对照」四段，
但工具侧散在 obj_peek / part_peek / rigfit 三条命令里——同批文件解析 4~5 遍（docs/705），
且没有一条命令给 pass/fail 退出码与机读 JSON（三工具 rc 全 0，判定只在人读文本）。
本命令合成一次判定，**零新判据**（用户拍板纪律，规则全部引用既有单源）：

  PASS              无阻断无提醒 → G1 出口成立（G2 贴图：网页 UV / 拆分补全 二选一，不得跳过贴图直接绑定）
  PASS_WITH_LIMITS  有提醒项（岛数闸门/零 UV/碎件处置候选/朝向待复核…）→ 带 known_limits 继续
  BLOCKED           有阻断项：pc 面数超档 / 焊后仍 >100 块（焊救不了）/ 面骨比绑不动档

判定语义与已定案口径逐条对齐：
  未焊件是处理步骤不是缺陷（docs/400「进门先焊」）→ NEEDS_WELD = PASS_WITH_LIMITS；
  碎/开壳 suspect = 处置候选 ≠ 必须重生成，目检定夺（docs/704 §八、docs/712、锐评台账）→
  PART_SUSPECT 不阻断；真正的重生成门槛是视觉完整性缺失，那是人工出口（本命令点名提示）。
与 rigfit 的分工：rigfit 面向「开绑前该撞哪堵墙」（S4 预检、含 bone 档位参数）；
g1gate 面向「S3 基准版出口成不成立」——焊接/UV/逐件三项以本文件口径为准，
rigfit 里这三行不再重复计入（防 docs/705 同数多读）；其余行（预算/面骨比/翻面/朝向/关节带）直搬。

输出契约：--json 落 {file, src_sha, g1gate_rev, verdict, rc, checks:[{code,level,detail,action}],
readouts:{三数/件数/suspect/岛数}}；退出码 = verdict 映射（BLOCKED → 1）。
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from proc_io import write_json  # noqa: E402
from paths_hash import text_digest  # noqa: E402  摘要唯一实现
import rigcheck_util  # noqa: E402
from rigcheck_util import (BUDGET_TIERS, UV_ISLAND_GATE, S3_COMPONENT_GATE,  # noqa: E402
                           S3_WELDED_OK_GATE, repo_rel, sha256_of, face_pressure, read_json)

rigcheck_util.ensure_utf8_stdio()

# 判定规则版本（≠ part_peek.TOOL_REV：那是读数口径，这是总判定合成规则）。改规则必须 +1。
# 2026-12-15 +1：SELF_INTERSECT 的 check 行开始带 evidence（前 5 处 face_a/face_b/position）——
#   判定与退出码不变，补的是判词引用过却从未输出的定位数据。
# 2026-12-08 +1：输出契约新增 lineage_guess / strata（同线分位）/ topk（前 3 件带位置）。
# 判定与退出码不变——这一版只让读数被记下来，不是新判据。
# 2026-12-15 +1：新增结构层（L1）三行 STRUCT_*，默认 PASS_WITH_LIMITS（不改存量判定），
#   `--require-structure` 才把它们升成 BLOCKED。理由见 structure_rows() 与 docs 验收矩阵。
# 2026-12-16 +1：UV 闸门补第二行 UV_DEGENERATE（源 UV 塌陷面），并把零 vt 的 UV_ABSENT
#   从 exec=OK 改成 exec=SKIPPED——白模不是「UV 检查通过」，是「没有 UV 可查」。
# 2026-12-18 +1：开放片的闭壳内外判定改用绕数；不可信闭壳不报确定值。
# 2026-12-18 +1：超预算按表面积分层取样，面序不再影响判词。
# 2026-12-18 +1：有面积的单三角开放片也参与埋入判定。
# 2026-12-18 +1：贴面接触与原始零面积片不进入埋入计数。
G1GATE_REV = 9
RC = {"PASS": 0, "PASS_WITH_LIMITS": 0, "BLOCKED": 1}
_ORDER = {"PASS": 0, "PASS_WITH_LIMITS": 1, "BLOCKED": 2}
# 源 UV 塌陷面占比的提醒线。实测正常件 0.01–0.02%（5/49,833、9/28,262），异常件 0.51%
# （丛雨和服 262/50,956）。0.1% 取两者之间的量级中点，属**项目自定**（ADR-016 阈值来源第三级），
# 只出 PASS_WITH_LIMITS，不阻断：塌陷面能不能接受取决于用途（平涂可忍、采样取色不可忍）。
UV_DEGENERATE_WARN = 0.001
# 只出读数、不许阻断的行（依据见 docs 验收矩阵 §5.8：面骨比被预算严格支配、关节带四版零区分）。
_READOUT_ONLY = {"面骨比", "关节带"}
# 上游（rigcheck_util.face_pressure）用 OK/WARN/BLOCKED 三态；OBJ 分支手写了映射，
# GLB 分支漏了 → 三角落在 pc 档预算(80k)之上的 GLB 直接 KeyError 'WARN'（2026-12-08 实跑撞到，
# 96,429 tri 必现）。教训写在这里不写在提交里：**闸自己崩掉比漏报更难发现**——
# 漏报还有读数可查，崩掉只剩一行 traceback，且往往被"没人传"这类流程解释盖过去。
# 映射收进 _escalate：任何调用方漏转都退化成降级提醒，不会把整条链崩成 traceback。
_LEVEL_ALIAS = {"OK": "PASS", "WARN": "PASS_WITH_LIMITS"}


# 执行状态（与 verdict 正交：verdict 说「资产如何」，exec 说「这项检查到底跑成没跑成」）
#   OK          检查完成、结论可信
#   UNVERIFIED  检查没完成或结果不可信 —— **不得判 PASS**（由 _row 强制，不靠自觉）
#   SKIPPED     按设计不适用（如零 vt 的件不做岛数判定），detail 必须说明原因
_EXEC = {"OK": 0, "UNVERIFIED": 1, "SKIPPED": 0}


# ── 「鼠标该点哪」的唯一真源 ───────────────────────────────────────────
# `detail` 回答「发生了什么」（给复核者看数字），`action` 回答「往哪个方向走」
# （给熟悉管线的人看），这里回答「在 Blender 里点哪个键」（给第一次用的人看）。
#
# 2026-12-13 加：外部评审指出 detail 是 TA 黑话——「跨关节长壳要热权重+吸附」
# 「单骨 ±45° 接缝滑移」——创作者读完不知道从哪下手。detail 不该为此变模糊
# （那会毁掉复核性），所以单独加这一层，只在**阻断项**展开：
# 提醒项用户可以先不管，阻断项他必须做点什么，这时候最容易卡住。
HOWTO = {
    "SELF_INTERSECT": [
        "Blender 打开这个文件 → 选中模型 → Tab 进编辑模式",
        "右侧 N 面板 → 视图 → 把「3D 游标」坐标设成 evidence 里第一条的 position（三个数），游标就落在穿模点上",
        "看那一块：两片布/发丝/裙摆叠住了 → 全选按 Ctrl+M「按距离合并」，距离先填 0.001",
        "是主体自己卷进去了（不是薄片压薄片）→ 不要手补，回 Tripo/混元重生成；手补的模型绑骨时会炸",
        "把 Blender 界面上看到的编号设成 face_a + 1：evidence 的编号是三角化后从 0 开始，界面从 1 开始",
    ],
    "WELD_STUCK": [
        "别在这个文件上硬缝——连通块多说明生成端就吐出了多个壳，缝合只会把它们粘成一个假壳",
        "回 Tripo/混元把「件数」调低一档，或提高面数重出（docs/400、705）",
        "重出后重跑本命令，连通块数应该 ≤ 你设的件数",
    ],
    "TRI_BUDGET": [
        "别在本地减面：减面会一起丢掉 UV 和贴图（docs/119 §二），贴图重做比面数超预算贵得多",
        "回生成端调「面数」档位重出；如果已经是最高档，改走拆分路线（每件单独控预算）",
        "绑骨前就把面数定下来——绑完再减面会把权重全部打乱",
    ],
    "DUP_SHELL": [
        "先看 -> 那行的例子（面 #a 与 #b 顶点坐标完全重合）：同一块几何被写了两遍，不是「该焊」而是多了一份",
        "Blender 打开这个文件 → 选中模型 → Tab 进编辑模式 → 按 Ctrl+L 把和重复面连着的整壳选出来",
        "看选中的壳是不是完全叠在另一片上：是的话按 X → 删除顶点，删掉重复的那整份（只删重复面会留下孤点）",
        "分不清哪份是重复的就回生成端重导出，别在本地硬删——两份面数、两份权重会让后续绑骨和烘焙都双份",
        "删完 Tab 回物体模式另存，重跑本命令确认 DUP_SHELL 变 PASS 再交",
    ],
}
_DEFAULT_HOWTO = ["本项无预置操作步骤：先看 -> 那行的建议，或查 docs/ 下对应编号"]


def _row(checks, code, level, detail, action="", exec="OK", evidence=None):
    """level 在入口就归一到三态：JSON/判词/下游 manifest 都只该见到 PASS｜PASS_WITH_LIMITS｜BLOCKED。
    例外：未知等级是编程错误，宁可当场炸，不要静默降级成提醒。

    2026-12-13 加 exec：检查抛异常却判 PASS，等于「没验证」冒充「验过了」。
    不变式写在**这一个函数里**——散在各分支的 if 迟早会漏一处，这里漏不了。

    2026-12-15 加 evidence：BLOCKED 判词的 action 写着「按 evidence 的 face_a/face_b 定位」，
    但 SELF_INTERSECT 分支从没把 `SI.check_file` 已经算出来的 evidence 递出来（实测 v2 有
    6,731 处穿模、JSON 里一个坐标都没有），照着判词找位置的人只能空手。
    """
    level = _LEVEL_ALIAS.get(level, level)
    if level not in _ORDER:
        raise ValueError(f"[g1gate] 未知判定等级 {level!r}（{code}）：只许 PASS / PASS_WITH_LIMITS / BLOCKED")
    if exec not in _EXEC:
        raise ValueError(f"[g1gate] 未知执行状态 {exec!r}（{code}）：只许 OK / UNVERIFIED / SKIPPED")
    if exec == "UNVERIFIED" and level == "PASS":
        raise ValueError(f"[g1gate] {code}: 检查未验证（{exec}）却判 PASS —— 未验证不得冒充通过")
    row = {"code": code, "level": level, "detail": detail, "action": action, "exec": exec}
    if evidence:
        row["evidence"] = evidence
    checks.append(row)


def _escalate(worst, level):
    level = _LEVEL_ALIAS.get(level, level)
    return level if _ORDER[level] > _ORDER[worst] else worst


# ── 分层基线 + top-k（2026-12-08）
# 存量实测：nm_per_vert 的旧阈值 0.02 落在全库 P87，标记率恒为 13.7%——它是"固定分位"，
# 不是校准。混杂（混元直出 0% vs tripo 拆件 13.8%）压过缺陷信号，所以这一版只做三件事：
#   ① 从读数派生 lineage_guess（不读路径，路径命名会漂）；
#   ② 报"同线分位"（同 lineage 的 P50/P95/P99），不改判定；
#   ③ top-k 待核清单带 bbox/y_band——"计数不是位置"的落地。
# 基线由存量读数生成（baselines/g1/strata.json，132 份 / 8,328 件），不重算几何。
G1_STRATA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "baselines", "g1", "strata.json")
_STRATA = None
TOPK_N = 3
STRATA_Q = [0.0, 0.5, 0.75, 0.9, 0.95, 0.99, 1.0]


def strata():
    global _STRATA
    if _STRATA is None:
        try:
            _STRATA = read_json(G1_STRATA_PATH)
        except Exception:
            _STRATA = {}
    return _STRATA


def lineage_of(shells, faces, bnd):
    """产线猜测：只从读数派生，与 baselines/g1/strata.json 的 lineage_rules 同一条。

    v3（2026-12-08，基线 version 3）：旧规则 `shells<=1 && faces>=45k && bnd==0` 双向误分类——
    ① 把 1 壳 1.49M 面的高模（独角兽_幸福乐章）当混元，混元层 n=8 里混进一头大象；
    ② 混元直出件实测壳数 1–5（茉子/芳乃校服、小春/芦花和服、独角兽常服都是 2–5 壳的 59.9k 真混元件），
       旧规则把它们全扔进 unknown，混元层实际样本只有 13 份而账上写着 8 份。
    改用混元的实测签名：**闭合 + 面数贴 60k 档（55k–65k）+ 壳数 ≤6**。tripo 智能网格面数不贴档、壳数 ≥20，可分。
    """
    sh, fa = shells or 0, faces or 0
    if (bnd == 0 if bnd is not None else True) and 55000 <= fa <= 65000 and sh <= 6:
        return "hunyuan_direct"
    if sh >= 20:
        return "tripo_split"
    return "unknown"


def _pct(knots, x):
    """按冻结的 7 个分位结点做线性插值，返回 0..1 经验分位。"""
    if not knots or x is None:
        return None
    if x <= knots[0]:
        return 0.0
    if x >= knots[-1]:
        return 1.0
    for i in range(1, len(knots)):
        if x <= knots[i]:
            k0, k1 = knots[i - 1], knots[i]
            if k1 == k0:
                return STRATA_Q[i]
            return STRATA_Q[i - 1] + (x - k0) / (k1 - k0) * (STRATA_Q[i] - STRATA_Q[i - 1])
    return 1.0


def strata_block(ro):
    """同线分位块：value 是本件速率，p50/p95/p99 是同线 132 份文件的分布。"""
    faces = ro.get("tri_equiv") or ro.get("tri") or ro.get("faces") or 0
    lin = lineage_of(ro.get("shells"), faces, ro.get("boundary_edges"))
    lb = (strata().get("lineages") or {}).get(lin)
    if not lb:
        return lin, None
    m = lb.get("metrics") or {}
    n_files = lb.get("files") or 0
    # n<30 的层：P95/P99 与"最大值"几乎同义（混元层 8 份，P99 就是 max）。
    # 保留字段但标 small_n，判词只报 P50/max——不让人把 8 件的分位当分布读。
    blk = {"lineage": lin, "n_files": n_files, "n_parts": lb.get("parts"),
           "small_n": n_files < 30, "metrics": {}}
    for key, val in (("shells_per_1k", (ro.get("shells") or 0) * 1000 / faces if faces else None),
                     ("bnd_per_1k", (ro.get("boundary_edges") * 1000 / faces)
                      if (faces and ro.get("boundary_edges") is not None) else None),
                     ("nm_per_1k", (ro.get("nonmanifold_edges") * 1000 / faces)
                      if (faces and ro.get("nonmanifold_edges") is not None) else None)):
        if key not in m:
            continue
        blk["metrics"][key] = {"value": None if val is None else round(val, 2),
                               "p50": m[key].get("p50"), "p95": m[key].get("p95"),
                               "p99": m[key].get("p99"), "max": m[key].get("max")}
    return lin, blk


def topk(parts, lin, k=TOPK_N):
    """按同线分位排序的前 k 件：带件号、面数、非流形、bbox、高度带。"""
    m = ((strata().get("lineages") or {}).get(lin) or {}).get("metrics") or {}
    nk, hk = m.get("nm_ratio_knots"), m.get("hole_ratio_knots")
    rows = []
    for i, p in enumerate(parts):
        pn = _pct(nk, float(p.get("nm_ratio") or 0)) if nk else None
        ph = _pct(hk, float(p.get("hole_ratio") or 0)) if (hk and p.get("topo") == "multi") else 0.0
        rows.append((max(pn or 0.0, ph or 0.0), i, p, pn, ph))
    rows.sort(key=lambda t: t[0], reverse=True)
    out = []
    for score, i, p, pn, ph in rows[:k]:
        if score <= 0:
            continue
        out.append({"part": i, "score": round(score, 3),
                    "nm_pct": None if pn is None else round(pn, 2),
                    "hole_pct": None if ph is None else round(ph, 2),
                    "faces": p.get("faces"), "verts": p.get("verts"),
                    "nm_edges": p.get("nonmanifold_edges"),
                    "hole_ratio": p.get("hole_ratio"),
                    "suspect": p.get("suspect") or "",
                    "bbox": p.get("bbox"), "y_band": p.get("y_band")})
    return out


# 逐件健康三级 → 行模板：顺序即优先级（ERR 先于 WARN，命中即停）。
# 阈值/分级仍在 part_peek（单一事实源），这里只决定「哪一级出行、叫什么、给什么建议」。
SEVERITY_ROW_SPECS = (
    ("ERR", "PART_SUSPECT", "真缺陷件",
     "ERR 件逐件出图定夺（mesh_render/变体页）；确认缺面才送生成端局部重建"
     "（docs/704 §八：非流形/边界边多不是重生成理由）"),
    ("WARN", "PART_WARN", "需目检件",
     "WARN 件按 g1-white-model-check 清单逐件看；碎件先定夺是否缺面"),
)


def _suspect_rows(checks, parts):
    """part_peek 的逐件健康 → S3 口径两行（docs/704 §八：处置候选 ≠ 必须重生成）。

    2026-12-15 口径对齐（矩阵 §5.1 洞⑤）：旧版按 `suspect`（比例法）数可疑件——
    实测四版 22 件里 **16 件是「仅非流形」**，且文案自己写着「接缝读数」（开放薄面的
    边界与接缝），等于给每条裙褶/发片记一笔缺陷，可疑件比例被结构性抬高。
    现在按 `severity`（part_peek.severity_of 的单一事实源）分三级：
      ERR  真缺陷（闭合件负体积等）      → PART_SUSPECT
      WARN 需目检（碎件 / 非流形条数与顶点数同时过线 / 翻转≥阈值）→ PART_WARN
      INFO 读数（接缝 / 薄壳 / 开放薄面）→ 不计数，只在文案里报个数
    判级阈值不在这里定，读 part_peek；本函数只负责「把哪一级放进行，哪一级只报数」。
    """
    if not parts:
        _row(checks, "PARTS_OK", "PASS", "焊后 0 件（空网格？先看 obj_peek）")
        return
    seam = [q for q in parts if "接缝" in (q.get("severity_reason") or "")]

    def _cats(lst):
        """按已知缺陷词计数（每件每类只记一次）。不去解析整句——文案随时会改。"""
        keys = ("碎", "非流形", "翻转", "负体积", "薄壳", "开放薄面")
        cnt = {}
        for q in lst:
            txt = (q.get("severity_reason") or "") + " " + (q.get("suspect") or "")
            for k in keys:
                if k in txt:
                    cnt[k] = cnt.get(k, 0) + 1
        return " ".join("%s%d" % (k, v) for k, v in cnt.items())

    tail = f"；另有接缝读数 {len(seam)} 件（INFO，开放薄面正常结构，不计缺陷）" if seam else ""
    for sev, code, label, action in SEVERITY_ROW_SPECS:
        lst = [q for q in parts if q.get("severity") == sev]
        if lst:
            _row(checks, code, "PASS_WITH_LIMITS",
                 f"{label} {len(lst)}/{len(parts)}（{_cats(lst)}）{tail}", action)
            return
    _row(checks, "PARTS_OK", "PASS",
         f"焊后 {len(parts)} 件：0 ERR / 0 WARN{tail}")


def dup_shell_rows(coords, faces, checks):
    """重复面 / 重复壳——独立一行（矩阵 §5.1 洞③）。

    为什么单列：完全重合的壳在 `SELF_INTERSECT` 里只是「共面 N / 接触 M」（按定义没有
    穿透，面贴面），在逐件健康里也不一定命中——于是同一块几何被写两遍的件可以一路绿灯
    到贴图（z-fighting、双份面数、绑骨双份权重）。

    为什么按**面**指纹而不是按件：`part_peek` 是焊后口径，两个顶点完全重合的壳焊完就是
    一件（实测：重合两盒 → 连通块 2、焊后 1），件级看不见。面指纹（顶点坐标量化 1e-5
    后排序）在焊前就成立，且对「重复面」同样有效。

    OBJ/GLB 共用同一坐标和面索引口径（原始顶点，面索引 1-based）。
    """
    try:
        if not faces:
            _row(checks, "DUP_SHELL", "PASS", "无面可查")
            return
        seen, dup_faces = {}, 0
        example = None
        for fi, fv in enumerate(faces):
            pts = tuple(sorted((int(round(coords[v - 1][0] * 1e5)),
                                int(round(coords[v - 1][1] * 1e5)),
                                int(round(coords[v - 1][2] * 1e5)))
                               for v in fv if 0 < v <= len(coords)))
            if len(pts) < 3:
                continue
            h = text_digest("%d|" % len(pts) + "|".join("%d,%d,%d" % q for q in pts), "sha1")
            if h in seen:
                dup_faces += 1
                if example is None:
                    example = (seen[h], fi)
            else:
                seen[h] = fi
    except (OSError, ValueError, IndexError) as e:   # 只捕解析类失败；读不到就标未验证
        _row(checks, "DUP_SHELL_READ", "PASS_WITH_LIMITS",
             f"重复面判据异常 {type(e).__name__}: {e}（未验证）", exec="UNVERIFIED")
        return
    if dup_faces:
        _row(checks, "DUP_SHELL", "BLOCKED",
             f"重复面 {dup_faces} 片 / 共 {len(faces)} 片（例：面 #{example[0]} 与 #{example[1]} 顶点集完全重合）",
             "删掉重复的那份（坐标完全相同的面/壳）——它不是「该焊」，是同一块几何被写了两遍："
             "z-fighting、双份面数、绑骨双份权重都从这里来")
    else:
        _row(checks, "DUP_SHELL", "PASS", f"{len(faces)} 片无重复面（坐标指纹量化 1e-5）")


def _point_in_tris(pt, tris, diag, axis):
    """沿 +axis 的射线奇偶（Möller–Trumbore，双面）。返回 bool。"""
    import numpy as np
    d = np.zeros(3)
    d[axis] = 1.0
    v0 = tris[:, 0]
    e1 = tris[:, 1] - v0
    e2 = tris[:, 2] - v0
    h = np.cross(d, e2)
    a = np.einsum("ij,ij->i", e1, h)
    ok = np.abs(a) > 1e-12
    f = np.zeros_like(a)
    f[ok] = 1.0 / a[ok]
    sv = pt - v0
    u = f * np.einsum("ij,ij->i", sv, h)
    q = np.cross(sv, e1)
    v = f * np.einsum("j,ij->i", d, q)      # d 是 (3,)，q 是 (N,3)
    t = f * np.einsum("ij,ij->i", e2, q)
    hit = ok & (u >= 0) & (u <= 1) & (v >= 0) & (u + v <= 1) & (t > 1e-9)
    return int(np.count_nonzero(hit)) % 2 == 1


def _point_in_mesh(pt, tris, diag):
    """三轴投票 + 微抖：轴对齐几何上单条射线必打到面片对角线（两片各记一次=偶数），
    单轴判奇偶会把「在体内」判成「体外」——2026-12-15 实测踩到的坑。"""
    import numpy as np
    if tris is None or len(tris) < 4:
        return False
    q = pt + np.array([0.000317, 0.000211, 0.000113]) * max(diag, 1e-6)
    return sum(1 for ax in range(3) if _point_in_tris(q, tris, diag, ax)) >= 2


def _shell_boundary_band(vertices):
    """Radius of the scale-relative tie-break for G1 occupancy."""
    import numpy as np
    return float(np.linalg.norm(np.ptp(vertices, axis=0))) * 1e-7


def _points_in_closed_shell(points, tris, *, reserve=None):
    """Strict interior of a consistently oriented closed shell; surface contact is not burial.

    reserve(cost)：可选预算回调，只在样点真正进入绕数计算前上报「样点数 × 目标三角形数」。
    """
    import numpy as np
    from core.si_geom import closest_dists, winding_numbers

    vertices = tris.reshape(-1, 3)
    lo, hi = vertices.min(axis=0), vertices.max(axis=0)
    band = _shell_boundary_band(vertices)
    # An enclosing shell's box is a necessary condition. Do not nudge a sample
    # to one arbitrarily chosen side of its wall.
    near_box = ((points >= lo) & (points <= hi)).all(axis=1)
    inside = np.zeros(len(points), dtype=bool)
    if near_box.any():
        if reserve is not None:
            reserve(int(near_box.sum()) * len(tris))
        indices = np.arange(len(vertices)).reshape(-1, 3)
        inside[near_box] = np.abs(winding_numbers(points[near_box], vertices, indices)) > 0.5
        if inside.any():
            dist, _, _, _ = closest_dists(points[inside], vertices, indices)
            inside[inside] = dist > band
    return inside


class _PartFaceIndex:
    """Lazily bucket polygon references by the first valid vertex's component."""

    def __init__(self, faces):
        self.faces = faces
        self.by_part = None

    def for_part(self, component, nverts, vc):
        if self.by_part is None:
            buckets = {}
            for face in self.faces:
                first = next((v for v in face if 0 < v <= nverts), None)
                if first is not None:
                    buckets.setdefault(vc[first - 1], []).append(face)
            self.by_part = buckets
        return self.by_part.get(component, ())


def _mesh_parts(pa, faces):
    """Reuse the component map from the primary geometry pass."""
    import numpy as np
    vc = pa.get("vertex_comp") or []
    coords = pa.get("coords") or []
    parts = pa.get("parts") or []
    bins = {}
    for vi, ci in enumerate(vc):
        if 0 <= vi < len(coords):
            bins.setdefault(ci, []).append(vi)
    pts = {ci: np.array([coords[v] for v in vs], dtype=float) for ci, vs in bins.items()}
    return coords, vc, parts, _PartFaceIndex(faces), pts


def _part_tris(faces, coords, vc, ci):
    """件 → (M,3,3) 三角顶点数组。"""
    import numpy as np
    out = []
    n = len(coords)
    selected = faces.for_part(ci, n, vc) if isinstance(faces, _PartFaceIndex) else faces
    for fv in selected:
        vs = [v - 1 for v in fv if 0 < v <= n]
        if not vs or vc[vs[0]] != ci:
            continue
        for k in range(1, len(vs) - 1):
            out.append((coords[vs[0]], coords[vs[k]], coords[vs[k + 1]]))
    return np.array(out, dtype=float) if out else None


def inner_shell_rows(mesh_parts, checks):
    """内含壳候选，不证明整件被包住。

    包围盒严格内含（留 1 mm 余量）后，只用源件顶点均值做三轴射线筛查。
    源件可能开放，且即使均值在内，边和面仍可能越出凹壳。开放片的面积读数
    另见 buried_sheet_rows；这条筛查只用于定位，不作删件依据。
    """
    try:
        coords, vc, parts, faces, pts = mesh_parts
        if not vc or not coords or len(parts) < 2:
            return []
        diag = 0.1
        bs = [p.get("bbox") for p in parts if p.get("bbox")]
        if bs:
            import math
            ext = [max(b[k] for b in bs) - min(b[k] for b in bs) for k in range(0, 6, 2)]
            diag = math.sqrt(sum(e * e for e in ext)) or 0.1

        def closed(ci):
            p = parts[ci]
            return (p.get("boundary_loops") or 0) == 0 and (p.get("volume") or 0) > 0

        found = []
        for j, pj in enumerate(parts):
            if j not in pts or len(pts[j]) == 0:
                continue
            bj = pj.get("bbox")
            if not bj:
                continue
            for i, pi in enumerate(parts):
                if i == j or i not in pts or not closed(i):
                    continue
                bi = pi.get("bbox")
                if not bi:
                    continue
                # bbox 顺序：x0,x1,y0,y1,z0,z1（part_peek 口径）
                if not (bi[0] + 0.001 < bj[0] and bj[1] < bi[1] - 0.001 and
                        bi[2] + 0.001 < bj[2] and bj[3] < bi[3] - 0.001 and
                        bi[4] + 0.001 < bj[4] and bj[5] < bi[5] - 0.001):
                    continue
                tris = _part_tris(faces, coords, vc, i)
                if _point_in_mesh(pts[j].mean(axis=0), tris, diag):
                    found.append((j, i, len(pts[j])))
                    break
    except (OSError, ValueError, IndexError, KeyError) as e:
        _row(checks, "INNER_SHELL_READ", "PASS_WITH_LIMITS",
             f"内含壳判据异常 {type(e).__name__}: {e}（未验证）", exec="UNVERIFIED")
        return []
    if found:
        j, i, nv = found[0]
        _row(checks, "INNER_SHELL", "PASS_WITH_LIMITS",
             f"内含壳候选 {len(found)} 件（例：件 #{j}，{nv} 顶点；仅测试顶点均值是否在闭合件 #{i} 内）",
             "核对是否真的包住整件及该件用途（如内衬、眼球）；不要用本项作为删件依据")
    else:
        _row(checks, "INNER_SHELL", "PASS", "本次筛查未发现内含壳候选，不等同确认每个表面都在壳外")
    return []


def _subdivide(tris, depth):
    """三角形 4 分裂 depth 次 → 面积均分，用于把「质心要么全内要么全外」的量化误差压下去。

    不做这一步，2 面片的读数只有 0/50/100 三档（实测：横穿盒的片读成 50%，真值 33%）。
    """
    import numpy as np
    for _ in range(max(0, int(depth))):
        a, b, c = tris[:, 0], tris[:, 1], tris[:, 2]
        ab, bc, ca = (a + b) / 2, (b + c) / 2, (c + a) / 2
        tris = np.concatenate([
            np.stack([a, ab, ca], axis=1),
            np.stack([ab, b, bc], axis=1),
            np.stack([ca, bc, c], axis=1),
            np.stack([ab, bc, ca], axis=1),
        ])
    return tris


BURIED_MIN_FRAC = 0.05      # 低于此算擦边穿透，不单独列行
BURIED_MAX_SAMPLES = 600    # 每对件按面积均匀抽样的三角形上限（真实件可达万面）


def _buried_sheet_samples(triangles):
    """Return geometry-ordered sample centroids and their relative area weights."""
    import numpy as np

    # Reject exact zero-area input before midpoint rounding can create
    # spurious area. Do not introduce a minimum size for real triangles.
    x = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    triangles = triangles[(x != 0).any(axis=1)]
    if not len(triangles):
        return np.empty((0, 3)), np.empty(0), 0.0

    depth = 0
    while (len(triangles) << (2 * depth)) < BURIED_MAX_SAMPLES and depth < 4:
        depth += 1
    tris = _subdivide(triangles, depth)
    area = 0.5 * np.linalg.norm(
        np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]), axis=1)
    valid = area > 0
    tris, area = tris[valid], area[valid]
    centers = tris.mean(axis=1)
    total_area = float(area.sum())
    if len(area) <= BURIED_MAX_SAMPLES:
        return centers, area, total_area

    # Geometry order rather than OBJ face order; canonical vertices break tied centers.
    vertex_order = np.lexsort((tris[:, :, 2], tris[:, :, 1], tris[:, :, 0]), axis=1)
    canonical = np.take_along_axis(tris, vertex_order[:, :, None], axis=1).reshape(-1, 9)
    order = np.lexsort((*canonical.T[::-1], area, centers[:, 2], centers[:, 1], centers[:, 0]))
    cumulative = np.cumsum(area[order])
    total = cumulative[-1]
    steps = (np.arange(BURIED_MAX_SAMPLES) + 0.5) * (total / BURIED_MAX_SAMPLES)
    selected = np.searchsorted(cumulative, steps)
    # Every stratum represents the same area. Unit weights make hit / sample count
    # independent of model scale, including exactly 30/600 and 180/600.
    return centers[order[selected]], np.ones(BURIED_MAX_SAMPLES, dtype=np.int64), total_area


BURIED_RECHECK_MIN_FRAC = 0.03  # 诊断范围，不是门禁阈值
BURIED_RECHECK_MAX_PAIRS = 8
BURIED_RECHECK_MAX_WORK = 24_000_000  # 每模型实际送入绕数的点×目标三角形数预算
BURIED_TARGET_MAX_TRIANGLES = 2_000
BURIED_TARGET_MAX_BROAD_WORK = 250_000


def buried_sheet_rows(mesh_parts, checks, *, on_positive=None, recheck_candidates=None):
    """开放片穿进闭合件体内（含「两端都在体外、中段埋在体内」的夹墙）。

    缺口来源：自交只抓「面互相穿过」的接触对，闭合件内部的夹墙没有接触面；内含壳要求
    整件被包住，插一半的片它不管。本行按**面积占比**说这件事——片状件有多大比例的面积
    侵入发生在闭合件内，这是可测量的事实，不是「看起来像」。

    判法：开放件 j × 闭合件 i（bbox 相交）→ j 的三角形按面积抽 ≤600 个质心 → 用绕数
    判定向一致的闭壳内外 → Σ(体内面积)/Σ(抽样面积)。≥5% 才出行，≥30% 视为显著（需目检取舍：
    袖子/发片少量穿进躯干是正常的，成片的夹墙不是）。
    """
    try:
        coords, vc, parts, faces, pts = mesh_parts
        if not vc or not coords or len(parts) < 2:
            return []
        def is_closed(ci):
            p = parts[ci]
            return p.get("boundary_edges") == 0 and bool(
                p.get("volume") or p.get("flip_edges") or p.get("nonmanifold_edges"))

        def bbox_ok(b):
            return bool(b) and len(b) == 6

        def overlap(b1, b2):
            return all(b1[k] < b2[k + 1] and b2[k] < b1[k + 1] for k in range(0, 6, 2))

        rows = []
        buried_mm2 = {}
        untrusted = set()
        measured = False
        targets = [(i, pi, pi["bbox"]) for i, pi in enumerate(parts)
                   if i in pts and is_closed(i) and bbox_ok(pi.get("bbox"))]
        for j, pj in enumerate(parts):
            bj = pj.get("bbox")
            if j not in pts or not bbox_ok(bj) or is_closed(j):
                continue
            # 检测不到闭合候选件时，不扫描面表，也不生成细分样点。
            overlapping = [(i, pi, bi) for i, pi, bi in targets if overlap(bj, bi)]
            if not overlapping:
                continue
            tris_j = _part_tris(faces, coords, vc, j)
            if tris_j is None or not len(tris_j):
                continue
            cen, ar, source_area = _buried_sheet_samples(tris_j)
            tot = float(ar.sum())
            if tot <= 0:
                continue
            for i, pi, _bi in overlapping:
                if (pi.get("flip_edges") != 0 or pi.get("nonmanifold_edges") != 0
                        or not pi.get("volume")):
                    untrusted.add(i)
                    continue
                tris_i = _part_tris(faces, coords, vc, i)
                if tris_i is None or len(tris_i) < 4:
                    untrusted.add(i)
                    continue
                hit = _points_in_closed_shell(cen, tris_i)
                measured = True
                frac = float(ar[hit].sum()) / tot
                if recheck_candidates is not None and BURIED_RECHECK_MIN_FRAC <= frac < BURIED_MIN_FRAC:
                    recheck_candidates.append((frac, j, i, source_area * UNIT_MM ** 2))
                if frac >= BURIED_MIN_FRAC:
                    if on_positive is not None:
                        on_positive(j, i, cen[hit], tris_i)
                    buried_mm2[j, i] = (frac * source_area) * UNIT_MM ** 2
                    bj_ = pj.get("bbox")
                    rows.append((frac, j, i, len(tris_j),
                                 tuple(round((bj_[k] + bj_[k + 1]) / 2, 3) for k in range(0, 6, 2))))
        rows.sort(reverse=True)
    except (OSError, ValueError, IndexError, KeyError) as e:
        _row(checks, "BURIED_SHEET_READ", "PASS_WITH_LIMITS",
             f"开放片体内侵入判据异常 {type(e).__name__}: {e}（未验证）", exec="UNVERIFIED")
        return []
    if untrusted:
        shell_ids = "、".join(f"#{i}" for i in sorted(untrusted)[:3])
        _row(checks, "BURIED_SHEET_READ" if rows else "BURIED_SHEET", "PASS_WITH_LIMITS",
             f"{len(untrusted)} 个相邻闭壳绕向或拓扑不可信（例：件 {shell_ids}），未验证埋入面积",
             "先核对这些壳的法线绕向和非流形边，再复测埋入；不要按零埋入处置", exec="UNVERIFIED")
        if not rows:
            return []
    if not rows:
        detail = (f"已测件对未检出 ≥{int(BURIED_MIN_FRAC * 100)}% 的埋入面积"
                  if measured else "无可测的开放片与相邻闭壳件对，本项不判整模")
        _row(checks, "BURIED_SHEET", "PASS", detail)
        return []
    sig = [r for r in rows if r[0] >= 0.30]
    top = "；".join(f"件 #{j}（{n} 三角，@({c[0]},{c[1]},{c[2]})）{f * 100:.0f}% 面积在闭合件 #{i} 体内"
                    f"（约 {buried_mm2[j, i]:.3g} mm²）"
                    for f, j, i, n, c in rows[:3])
    _row(checks, "BURIED_SHEET", "PASS_WITH_LIMITS",
         f"{len(rows)} 对「开放片×闭合件」超线（显著 {len(sig)} 对）：{top}",
         ("按件号优先目检显著项，核对是否露穿或妨碍动作；@ 是开放片包围盒中心，不是穿入点"
          if sig else "按件号复核是否为正常搭接；不要仅按面积比例返工；@ 是开放片包围盒中心，不是穿入点"))
    return rows


def _buried_target_audit(tris):
    """Local, bounded self-intersection check for a sampled-above target shell."""
    import numpy as np
    from tools.geometry.self_intersect import check_mesh

    if not 4 <= len(tris) <= BURIED_TARGET_MAX_TRIANGLES:
        return dict(exec="UNVERIFIED", reason="target_triangle_limit", triangles=len(tris))
    try:
        verts, ix = np.unique(tris.reshape(-1, 3), axis=0, return_inverse=True)
        raw = check_mesh(verts, ix.reshape(-1, 3) + 1, max_report=0,
                         max_broad_work=BURIED_TARGET_MAX_BROAD_WORK)
    except Exception as exc:
        return dict(exec="UNVERIFIED", reason="target_audit_error", error_type=type(exc).__name__)
    zero = ("candidate_overflow", "unprocessed_pairs", "evidence_defect_count", "intersection_pairs",
            "edge_pierce_pairs", "coplanar_pairs", "contact_pairs", "degenerate_faces")
    counts = ("candidate_pairs_total", "candidate_pairs_tested", "skipped_adjacent_pairs", "skipped_aabb_pairs")
    vals = [raw.get(k) for k in counts]
    valid_counts = all(isinstance(v, int) and v >= 0 for v in vals) and vals[0] == sum(vals[1:])
    details = {k: raw[k] for k in (*zero, *counts, "broad_limit_stage") if k in raw}
    if (raw.get("status") == "PASS" and raw.get("triangles") == len(tris) and valid_counts
            and raw.get("candidate_counts_complete") is not False and raw.get("evidence_truncated") is False
            and all(raw.get(k) == 0 for k in zero)):
        return dict(exec="OK", **details)
    reason = ("target_audit_budget" if raw.get("candidate_overflow") else
              "target_self_intersection_evidence" if raw.get("status") in ("FAIL", "WARN") else
              "target_audit_incomplete")
    return dict(exec="UNVERIFIED", reason=reason, **details)


def _buried_area_recheck_report(candidates, triangles_for, base_exec):
    """Bounded opt-in sampling report, deliberately outside checks/verdict/rc."""
    from core import buried_recheck as br

    cap = BURIED_RECHECK_MAX_PAIRS
    ordered = sorted(candidates, key=lambda p: (-p[0], -p[3], p[1], p[2]))[:cap]
    rows = []
    target_audits = {}
    work_used = 0

    def reserve(cost):
        nonlocal work_used
        if cost > BURIED_RECHECK_MAX_WORK - work_used:
            raise br.BudgetExceeded()
        work_used += cost

    def occupancy(points, tris):
        return _points_in_closed_shell(points, tris, reserve=reserve)

    for frac, source, target, area in ordered:
        row = dict(source_part=source, target_shell=target, baseline_fraction=frac,
                   source_area_mm2=area, target_shell_assurance="topology_only")
        try:
            target_tris = triangles_for(target)
            if target_tris is None or not len(target_tris):
                raise ValueError("no target triangles")
            source_tris = triangles_for(source)
            if source_tris is None or not len(source_tris):
                raise ValueError("no source triangles")
            row.update(br.recheck(source_tris, target_tris, occupancy, BURIED_MIN_FRAC))
        except Exception as exc:
            # An optional readout cannot turn a usable gate result into a crash.
            row.update(status="measurement_error", error_type=type(exc).__name__)
        if row["status"] == "above":
            if target not in target_audits:
                target_audits[target] = _buried_target_audit(target_tris)
            audit = target_audits[target]
            row.update(sampling_status="above", target_audit=audit)
            if audit["exec"] == "OK":
                row["target_shell_assurance"] = "local_self_intersection_checked"
            else:
                row.update(status="target_unverified", target_shell_assurance="unverified")
        rows.append(row)

    omitted = len(candidates) - len(rows)
    budget_skipped = sum(p["status"] == "budget_skipped" for p in rows)
    incomplete = base_exec == "UNVERIFIED" or omitted or any(
        p["status"] not in ("above", "below") for p in rows)
    return dict(version=1, mode="sampling_only", source_exec=base_exec,
                exec="UNVERIFIED" if incomplete else "OK",
                baseline_range=[BURIED_RECHECK_MIN_FRAC, BURIED_MIN_FRAC],
                candidates=len(candidates), pair_budget=cap, omitted_pairs=omitted,
                budget_skipped=budget_skipped, work_used=work_used,
                work_limit=BURIED_RECHECK_MAX_WORK, target_audits=len(target_audits), pairs=rows)


def _shell_rows(pa, coords, faces, checks, *, buried_area_recheck=False):
    """The same three predicates run for OBJ and GLB."""
    dup_shell_rows(coords, faces, checks)
    mesh_parts = _mesh_parts(pa, faces)
    inner_shell_rows(mesh_parts, checks)
    if not buried_area_recheck:
        buried_sheet_rows(mesh_parts, checks)
        return None
    candidates = []
    before = len(checks)
    buried_sheet_rows(mesh_parts, checks, recheck_candidates=candidates)
    source_exec = ("UNVERIFIED" if any(c["exec"] == "UNVERIFIED" for c in checks[before:])
                   else "OK" if len(checks) > before else "NOT_APPLICABLE")
    local_coords, vc, _, index, _ = mesh_parts
    return _buried_area_recheck_report(candidates, lambda i: _part_tris(index, local_coords, vc, i),
                                      source_exec)


def gate_obj(path, intent="bind", *, buried_area_recheck=False):
    """OBJ 白模：三数 obj_peek、逐件 part_peek、岛数 uv_peek、预算 rigfit——全部既有实现。"""
    from diagnostics.probes import obj_peek
    from part import part_peek
    from mesh import mesh_topology
    checks = []
    r = {"file": repo_rel(path), "src_sha": sha256_of(path, short=16), "g1gate_rev": G1GATE_REV,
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
            # 0.5mm 距离焊预览：只改文案不改判定。WELD_STUCK 的真实语义是
            # 「独立壳 >100 且 0.1mm 量化焊无重合点可合（缝距 >0.1mm）」，不是「有重合点焊不动」。
            preview = mesh_topology.weld_components_within(topo, 0.0005)
            ro["weld_components_0p5mm"] = preview
            hint = ("（< 红线 %d：碎壳可由 0.5mm 距离焊合并，不是重合点没焊）" % S3_WELDED_OK_GATE
                    if preview <= S3_WELDED_OK_GATE else "（仍 > 红线 %d：需回生成端降件数）" % S3_WELDED_OK_GATE)
            _row(checks, "WELD_STUCK", "BLOCKED",
                 f"碎壳过多（0.1mm 量化焊不足）：连通块 {pk['components']:,}，0.1mm 量化焊后仍 {wc:,} 块"
                 f"（重合顶点 {pk['dup_verts']:,}：0.1mm 量化无点可合，缝距 >0.1mm）；"
                 f"0.5mm 距离焊预览 → {preview:,} 块{hint}",
                 "缝是拓扑不是输出端——先看 0.5mm 预览判断能否距离焊；仍 >100 再回生成端降件数/重出（docs/400/705）")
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
    pa = part_peek.analyze(path, vertex_maps=True, topo=topo, with_bowtie=False)
    parts = pa.get("parts") or []
    ro.update(parts_total=len(parts), shells=pa.get("shells"), shell_merges=pa.get("shell_merges"),
              suspect=sum(1 for p in parts if p.get("suspect")))
    # 同线分位 + top-k（只读，不改判定；见本文件 _escalate 后的注释）
    _lin, _sb = strata_block(ro)
    ro["lineage_guess"] = _lin
    if _sb:
        ro["strata"] = _sb
    r["topk"] = topk(parts, _lin)
    _suspect_rows(checks, parts)
    diag = _shell_rows(pa, topo.coords, topo.faces, checks, buried_area_recheck=buried_area_recheck)
    if diag is not None:
        r["buried_area_recheck"] = diag

    # ③ UV 闸门（岛数单源 UV_ISLAND_GATE；只管采样型取色，结构型平涂不受限 docs/106）
    if pk["uv"] == 0:
        _row(checks, "UV_ABSENT", "PASS_WITH_LIMITS", "零 vt（当前件未带 UV）",
             "G2 贴图：单网格走网页 Smart UV（G2 网页 UV，Save 后导出 UV-only 件），拆分件走拆分补全→网页贴图（G2 拆分→补全→网页贴图；g2-smart-uv/docs/730）",
             exec="SKIPPED")
    else:
        det = f"{pk['uv']:,} 条 vt"
        lvl = "PASS"
        try:
            from uv import uv_peek
            fvs, fvts, vt, vc, _m, _t = uv_peek.parse_uv(path)
            isl = uv_peek.uv_island_count(fvs, fvts, vt, vc)
            ro["uv_islands"] = isl
            det += f"；UV 岛 {isl:,}"
            _ntri = int(len(fvs))
            # 岛数 ≈ 三角数 是另一件事：UV 逐面切开（每个三角三个角互不共享 UV 角点），
            # 不是「缝多」。两者的处置完全不同——缝多可以 padding 补，逐面切开等于整张图
            # 都是接缝，采样取色会逐面漏色。实测：芳乃 2K 49,833/49,833、丛雨 2K 50,956/50,956，
            # 茉子 4K 1,568/48,895（正常 atlas）。判据只看比值，不看绝对岛数。
            if _ntri and isl / _ntri > 0.9:
                lvl = "PASS_WITH_LIMITS"
                det += f"；**UV 逐面切开**（岛 {isl:,} ≈ 三角 {_ntri:,}，比值 {isl / _ntri:.2f}）" \
                       "——接缝在每一条边上，采样取色/反投整件不可用，非 padding 能补"
            elif isl > UV_ISLAND_GATE:
                lvl = "PASS_WITH_LIMITS"
                det += f"（>{UV_ISLAND_GATE} 禁采样型取色/反投）"
        except Exception as e:
            # 岛数没算出来 ⇒ UV_GATE 未验证。原先这里 lvl 仍是 PASS，等于没检查也算通过。
            lvl, ex = "PASS_WITH_LIMITS", "UNVERIFIED"
            det += f"；岛数未验证 {type(e).__name__}（UV 岛闸门不适用，本件不得按已验证上报）"
        else:
            ex = "OK"
        _row(checks, "UV_GATE", lvl, det, exec=ex)

        # ③b 源 UV 塌陷：只读文件里的 vt，不 unwrap、不进 Blender。
        #     与 `uv_fill_audit` 的区别必须写在这里——那个工具自己 unwrap 后量「重展开的 UV」，
        #     回答的是「换一种展开方案质量如何」，不能拿来判一份已贴图件的 UV。
        try:
            from uv import uv_seam_metrics as _usm
            _P, _F2, _UV, _UVp = _usm.load_obj(path)
            _novt = int((_UV < 0).any(axis=1).sum())   # 混合件：部分面无 vt，-1 会索引到别的角，先剔
            _keep = ~(_UV < 0).any(axis=1)
            _a2 = _usm.face_areas2(_UVp, _F2[_keep], _UV[_keep])
            _a3 = _usm.face_areas3(_P, _F2[_keep])
            _col = int(((_a2 <= 1e-9) & (_a3 > 1e-6)).sum())
            _tot = int(len(_a2))
            _ratio = (_col / _tot) if _tot else 0.0
            ro["uv_degenerate"] = {"collapsed": _col, "faces": _tot, "ratio": round(_ratio, 6),
                                   "warn_at": UV_DEGENERATE_WARN, "faces_without_vt": _novt}
            if _col and _ratio > UV_DEGENERATE_WARN:
                _row(checks, "UV_DEGENERATE", "PASS_WITH_LIMITS",
                     f"源 UV 塌陷面 {_col:,}/{_tot:,}（{_ratio:.2%} >{UV_DEGENERATE_WARN:.1%}）："
                     "这些面在贴图上没有任何纹素",
                     "平涂可忍；采样型取色/反投前先修（挑面后在 UV 编辑器里重展该岛）")
            else:
                _row(checks, "UV_DEGENERATE", "PASS",
                     f"源 UV 塌陷面 {_col:,}/{_tot:,}（{_ratio:.3%}）")
        except Exception as e:
            # 算不出来 ⇒ 这一行不适用，但必须说出来；不许静默当 PASS（同 UV_GATE 的教训）。
            _row(checks, "UV_DEGENERATE", "PASS_WITH_LIMITS",
                 f"源 UV 塌陷未验证 {type(e).__name__}：{e}", exec="UNVERIFIED")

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
        # 两种「不是测量」的行必须在 exec 上说出来（2026-12-15 区分力审计）：
        #   · 判不出 —— 样本太小/判据不适用，原来记 OK，下游读起来跟"已验证"没差别；
        #   · 预测   —— 面骨比在白模阶段没有骨数，是 tri÷常数（rigfit 自己写着"预测"）。
        # 只改标签不改判定等级：这一层是"诚实"，不是"加闸"。
        _ex = "OK"
        if "判不出" in detail or "预测" in detail:
            _ex = "UNVERIFIED"
        _lv = {"OK": "PASS", "WARN": "PASS_WITH_LIMITS", "BLOCKED": "BLOCKED"}[lv]
        if title in _READOUT_ONLY:
            # 读数行：这一档判据在这个管线上不可能先于别的闸触发，或者根本没有区分力。
            #   · 面骨比：WARN 需 face/60 > 2,000（>120,000 面），BLOCKED 需 >600,000 面，
            #     而 pc 预算 80,000 —— 能触发它的件早被 TRI_BUDGET 拦了，等级是死代码。
            #   · 关节带：四版实测 worst=OK / WARN 0，且自述「圈数数不了」只判连通与密度。
            # 处理方式：保留读数（它们是有效信息），但不许它们把 verdict 推到 BLOCKED。
            _lv = "PASS" if _lv == "PASS" else "PASS_WITH_LIMITS"
            detail = f"{detail}｜读数行（不阻断）"
        if _ex == "UNVERIFIED" and _lv == "PASS":
            # 不变式：UNVERIFIED 不得配 PASS（`_row()` 会直接抛）。判不出/预测的行降到
            # PASS_WITH_LIMITS——上限是"提醒"，不是"通过"；真要当门槛仍走结构层/出口闸。
            _lv = "PASS_WITH_LIMITS"
        _row(checks, _code.get(title, title), _lv, detail, action or "", exec=_ex)

    return checks, r


def gate_glb(path, intent="bind", *, buried_area_recheck=False):
    """GLB 进门件（纯 GLB 生成源，docs/704）：几何面 part_peek、岛数 glb_uv_peek。
    glb_gate 的 FAIL 面向交付口径——未绑生成件 RIG_NO_SKIN 是预期状态，不搬进 S3 闸门；
    已绑件（有 skin）只提醒拓扑冻结，交付判定走 deliver/glb_probe。"""
    import io
    import contextlib
    import tempfile
    from part import part_peek
    checks = []
    r = {"file": repo_rel(path), "src_sha": sha256_of(path, short=16), "g1gate_rev": G1GATE_REV,
         "ext": ".glb", "readouts": {}}
    ro = r["readouts"]

    mesh = part_peek.load_mesh(path)
    _, xyz, faces = mesh
    pa = part_peek.analyze(path, vertex_maps=True, mesh=mesh)
    parts = pa.get("parts") or []
    tri = pa.get("faces", 0)  # glTF 只认三角面（docs/114），faces 即 tri 数
    ro.update(verts=pa.get("verts"), tri=tri, parts_total=len(parts),
              shells=pa.get("shells"), shell_merges=pa.get("shell_merges"),
              suspect=sum(1 for p in parts if p.get("suspect")), uv_islands=None,
              boundary_edges=sum(int(p.get("boundary_edges") or 0) for p in parts),
              nonmanifold_edges=sum(int(p.get("nonmanifold_edges") or 0) for p in parts))
    _lin, _sb = strata_block(ro)
    ro["lineage_guess"] = _lin
    if _sb:
        ro["strata"] = _sb
    r["topk"] = topk(parts, _lin)
    _suspect_rows(checks, parts)
    diag = _shell_rows(pa, list(zip(*xyz)), faces, checks, buried_area_recheck=buried_area_recheck)
    if diag is not None:
        r["buried_area_recheck"] = diag

    lv, note, act = face_pressure(tri, intent)
    _row(checks, "TRI_BUDGET", {"OK": "PASS"}.get(lv, lv),
         f"三角 {tri:,}" + (f"（{note}）" if note else ""),
         act or ("本地减面=丢 UV+贴图（docs/119 §二）" if lv != "OK" else ""))

    try:
        from glb import glb_gate
        g = glb_gate.gate(path)
        if g.get("skins") or g.get("joints"):
            _row(checks, "RIGGED_NOTE", "PASS_WITH_LIMITS",
                 f"已绑（skin {g.get('skins', 0)} / joints {g.get('joints', 0)}）",
                 "有权重禁焊/改拓扑（耀星教训）；交付判定走 deliver + glb_probe，别用 g1gate")
    except Exception as e:
        # 绑定事实（skins/joints）没读到 ⇒ 判不出「已绑则禁焊/禁改拓扑」这条约束。
        # 面数判定不受影响，所以不 BLOCKED；但必须标 UNVERIFIED，别让下游当成「确认未绑」。
        _row(checks, "GLB_GATE_READ", "PASS_WITH_LIMITS",
             f"绑定事实读取异常 {type(e).__name__}（未验证，**不得**据此判定可否焊接/改拓扑）",
             "先跑 glb_probe / deliver 拿绑定事实再决定破坏性操作", exec="UNVERIFIED")

    try:
        from glb import glb_uv_peek
        with tempfile.TemporaryDirectory(prefix="g1gate_uv_") as directory:
            tmp = os.path.join(directory, "uv.json")
            with contextlib.redirect_stdout(io.StringIO()):
                glb_uv_peek.main(path, json_out=tmp)
            rep = read_json(tmp)
        isl = rep.get("uv_islands")
        ro["uv_islands"] = isl
        if rep.get("vt", 0) == 0:
            lvl, det = "PASS_WITH_LIMITS", "零 UV（白模生成源；G2 贴图：单网格走网页展 UV（G2 网页 UV），拆分件走拆分补全→网页贴图（G2 拆分→补全→网页贴图））"
        else:
            lvl = "PASS_WITH_LIMITS" if (isl or 0) > UV_ISLAND_GATE else "PASS"
            det = f"UV 岛 {isl}（判读 {rep.get('verdict_code')}）"
        _row(checks, "UV_GATE", lvl, det)
    except Exception as e:
        _row(checks, "UV_GATE", "PASS_WITH_LIMITS", f"岛数读数异常 {type(e).__name__}: {e}",
             exec="UNVERIFIED")
    return checks, r


# ── 通用自交（P2，2026-12-13）：独立判据，可单独豁免但不能静默跳过 ─────
SELF_INTERSECT_MAX_TRI = 120_000     # 面数闸门：超过就不硬跑；如实报「未判」，不冒充 PASS
SELF_INTERSECT_MAX_CAND = 4_000_000  # 同桶候选预算：超过不报数字（11% 采样值会误导）
SELF_INTERSECT_MAX_EV = 60_000       # 深度分档要逐对深度 → 证据条数上限必须放开（四版实测 ≤9k）

# 穿透深度四档（2026-12-15）：**绝对毫米**，不是相对对角线。
# 依据（docs 验收矩阵 §六·五）：Style3D 衣物碰撞 Object Distance 2–3 mm 起步、自碰撞 1.5 mm；
# 研究级工作把接触分 >20 mm 深穿 / <5 mm 浅叠。DCC 工具本身不给阈值（Blender 只有开/关），
# 所以这里的三条线是「行业量级锚 + 本项目取值」，写进 ADR-016，不是抄来的标准。
SI_DEEP_MM = 20.0     # ≥ 此值：必修（布料/皮肤穿透到这个深度，任何姿态都会穿出来）
SI_MID_MM = 5.0       # 5–20 mm：需目检（可能是层叠，也可能被遮住）
SI_SHALLOW_MM = 2.0   # 2–5 mm：读数（比布料碰撞厚度还浅，多为缝合级）
UNIT_MM = 1000.0      # 模型单位 = 米（四版 diag 1330 mm 实测印证）
# --quick 不再用「截断扫描」——2026-12-13 实测它只覆盖模型一部分：
# 90k 件 cap=40 万只测到 y>75 的薄片（20 处），y≈74.7 那层（占一半以上）完全没碰。
# 截断按桶遍历顺序进行，等于从模型中间切一刀，不是随机抽样。
# 与其花 8s 给出「某半身体检结果」让用户误读，不如明确跳过。
QUICK_SKIP_SELF_INTERSECT = True
_QUICK = False  # --quick 时置 True；self_intersect_row 见它直接报未判


# 结构层三行：顺序即输出顺序；STRUCT_CODES 从这张表派生（严格模式/签收共用一份名单）。
# (code, detail, action, exec)
STRUCTURE_ROW_SPECS = (
    ("STRUCT_PARTS_PRESENT",
     "部件齐全（五官/耳/发饰/服饰）：无机器判据——读数只能证明「测到了什么」，"
     "证明不了「该有的件没生成」",
     "灰模正/背与参考图逐件对照（g1-white-model-check 清单 #1–#3 + viewcompare），"
     "缺肢缺件才回生成端（docs/704 §八）", "UNVERIFIED"),
    ("STRUCT_HAND_COUNT",
     "手指数：白模无 DEF-hand.* 权重，finger_count/hand_views 两件都 SKIP → 本项不可测"
     "（SKIP ≠ PASS，别当已验过）",
     "U2 绑骨后 python _rigcheck/run.py raw finger_count -- <绑定.blend> --side both；"
     "G1 出口体检阶段只能出证据不能出结论", "SKIPPED"),
    ("STRUCT_HAND_SPLIT",
     "指间分离：无机器判据（截面连通块/目视都只是旁证，判不了长短与关节）",
     "blender -b --factory-startup -P _rigcheck/hand/hand_closeup.py -- --src <件> "
     "--outdir <dir> --tag <版本> --json <dir>/hand.json；按清单 #2 记 完整/有嫌疑/不确定",
     "UNVERIFIED"),
)
STRUCT_CODES = tuple(spec[0] for spec in STRUCTURE_ROW_SPECS)


def structure_rows(checks):
    """结构层（L1）三行：人体语义完整性——白模阶段**没有任何机器判据**能判的项。

    为什么单列一层（2026-12-15，用户点名「手指数没进验收清单」）：
    本闸门此前只覆盖 L0（可读/焊接）、L2（拓扑/预算）、L3（UV），L1 结构完整性
    只活在 `g1-white-model-check` 的可勾选目检清单里，**不进退出码、不进 JSON**——
    于是「拓扑数字越来越细，结构常识没人验」：一个白模可以 TRI_BUDGET 过、蝶形 17 个、
    却没人问过它是不是五指。这一层的诚实表达只能是三态：

      SKIPPED    当前阶段不具备检测条件（白模无 DEF-hand.* 权重 → 指管数不可测）
      UNVERIFIED 应当检测，但只有人工证据（指间分离、部件齐全）

    两种都**不是 PASS**：默认给 PASS_WITH_LIMITS（不把存量资产一夜判死），
    要真当门槛就加 `--require-structure`，把它们升成 BLOCKED，或用
    `--accept-struct <code>` 逐条签收。缺省不动 = 不冒充通过，只是不拦。
    """
    for code, detail, action, ex in STRUCTURE_ROW_SPECS:
        _row(checks, code, "PASS_WITH_LIMITS", detail, action, exec=ex)


def _si_y_txt(bands):
    """深穿的高度分布：集中一处 vs 散在全身，处置完全不同，所以判词里必须给。"""
    if not bands.get("deep_y"):
        return ""
    lo, hi = bands["deep_y"]
    return f"；深穿高度 y {lo:g}–{hi:g}（中位 {bands['deep_y_med']:g}）"


def _si_event_pen_mm(e):
    """有符号真穿透深度（mm）：优先 pen_depth（扎入负侧），旧证据缺字段才回落 depth。

    `depth = max(pen, out)` 会把「凸出到对方外侧」算成穿透（2026-12-18 琴濑实测：
    常服 v3 / 蛋糕店员 v2 / 哥特裙 v3 的 ≥20mm 全是外凸，真扎入 0）。深穿分档只认 pen。
    """
    v = e.get("pen_depth")
    if v is None:
        v = e.get("depth")
    return float(v) * UNIT_MM if v is not None else 0.0


def _si_event_out_mm(e):
    v = e.get("out_depth")
    return float(v) * UNIT_MM if v is not None else 0.0


def _si_summary_spec():
    return {"scale": UNIT_MM, "limits": (SI_SHALLOW_MM, SI_MID_MM, SI_DEEP_MM)}


def _si_depth_summary(r, summarize_depth):
    return r.get("depth_summary") or summarize_depth(
        r.get("evidence") or [], **_si_summary_spec(), incomplete=bool(r.get("evidence_truncated")))


def _si_depth_bands(r):
    """按绝对毫米给真穿透分档（逐对 pen_depth，不靠分位数；外凸单列不计入深穿）。

    分位数会掩盖形状：p50 1.2 mm 的同一份资产，可能同时有 40 mm 的深穿；
    只报 p50/max 会让「37 处深穿」藏在「max 40.9mm」一个数字里。分档就是把形状说出来。
    外凸（out_depth）语义是壳层擦边/翻边鼓出，另列 `out_bulge`/`out_only`，不冒充穿透。
    """
    from tools.geometry import self_intersect as SI
    return _si_depth_summary(r, SI.summarize_depth)["bands"]


def self_intersect_row(path, checks):
    """把自交结果作为**一条独立 row** 加进 checks。

    为什么不并进别的拓扑行：穿模与"没焊干净"是两种责任（前者要重生成/改模，
    后者该焊），合成一个数字就没人能分派。也正因为它独立，出问题时可
    `SKIP_SELF_INTERSECT=1` 单独豁免——但**会留下 PASS_WITH_LIMITS 一行**，
    不会变成「没人知道它没跑」。
    """
    import os
    if globals().get("_QUICK"):
        _row(checks, "SELF_INTERSECT", "PASS_WITH_LIMITS",
             "未判：--quick 模式跳过自交",
             "去掉 --quick 重跑。截断式快扫只覆盖模型一部分（见 §31.37），本工具不提供", exec="UNVERIFIED")
        return
    if os.environ.get("SKIP_SELF_INTERSECT"):
        _row(checks, "SELF_INTERSECT", "PASS_WITH_LIMITS",
             "已豁免（SKIP_SELF_INTERSECT=1）", "豁免留痕；发布前请复查为什么豁免", exec="UNVERIFIED")
        return
    try:
        from tools.geometry import self_intersect as SI
        r = SI.check_file(path, max_candidates=SELF_INTERSECT_MAX_CAND,
                          max_report=SELF_INTERSECT_MAX_EV, depth_summary_spec=_si_summary_spec())
    except Exception as e:                      # noqa: BLE001 —— 判据崩了必须显形
        _row(checks, "SELF_INTERSECT", "PASS_WITH_LIMITS",
             f"未判：检测器异常 {type(e).__name__}: {e}", "先修检测器，不要当通过", exec="UNVERIFIED")
        return

    if r["triangles"] > SELF_INTERSECT_MAX_TRI:
        _row(checks, "SELF_INTERSECT", "PASS_WITH_LIMITS",
             f"未判：{r['triangles']} 三角面超上限 {SELF_INTERSECT_MAX_TRI}",
             "用 tools/geometry/self_intersect.py 单独跑，或提高上限后复判", exec="UNVERIFIED")
        return

    note = ""
    tip_full = ""
    if r.get("candidate_overflow"):
        # 超预算时**不报穿模数字**。
        # 报一个只测了 11% 候选得出的「22 处」，比报「未判」更容易误导：
        # 实测同件全量是 259 处，差 9.6 倍，且换枚举顺序还会变成 27。
        _row(checks, "SELF_INTERSECT", "PASS_WITH_LIMITS",
             f"未判：同桶候选 {r['candidate_pairs_total']} 对超预算（预算 {SELF_INTERSECT_MAX_CAND}）；"
             "截断按桶顺序进行，等于只查了模型的一部分（不是抽样），这个数字不能当结论",
             f"全量复判：python3 tools/geometry/self_intersect.py {path} --max-candidates=0", exec="UNVERIFIED")
        return
    if r.get("degenerate_faces"):
        note += f"（另有退化面 {r['degenerate_faces']} 个，不计入穿模）"
    depth = ""
    if r.get("pen_depth_rel_max") is not None:
        # 有符号口径（2026-12-18）：法向真穿透(pen) 与 外凸(out) 分开报；历史
        # penetration_depth_rel_* = max(pen,out) 会把外凸当最大「穿透深度」。
        depth = (f"；真穿透(pen) p50 {r['pen_depth_rel_p50']*100:.3f}% 对角线、"
                 f"max {r['pen_depth_rel_max']*100:.3f}%")
        if r.get("out_depth_rel_max") is not None:
            depth += f"（外凸 out max {r['out_depth_rel_max']*100:.3f}%）"
        if r.get("depth_rel_max") is not None:
            depth += f"（交线长 max {r['depth_rel_max']*100:.3f}%，不是深度）"
    elif r.get("penetration_depth_rel_max") is not None:
        # 旧证据无有符号字段时回落历史 max(pen,out) 口径，并明确标注
        depth = (f"；法向深度 max(pen,out) p50 {r['penetration_depth_rel_p50']*100:.3f}% 对角线、"
                 f"max {r['penetration_depth_rel_max']*100:.3f}%")
        if r.get("depth_rel_max") is not None:
            depth += f"（交线长 max {r['depth_rel_max']*100:.3f}%，不是深度）"
    # 前 5 处穿模坐标（`SI.check_file` 早就算好了，此前一直没递出来）：判词让复核者
    # 「按 evidence 定位」，没有坐标就只能空手。只放 5 条——它回答「去哪看」，
    # 不承担分布统计；要全量用 `python3 tools/geometry/self_intersect.py <file> --max-candidates=0`.
    # evidence 里先混着 DEGENERATE_GEOMETRY（face_b=None）——它不是穿模，却因为排序靠前
    # 占据了「首处位置」，照着去找只会找到一条退化棱。先挑成对的穿模记录，再退回全量。
    _all_ev = [e for e in (r.get("evidence") or []) if e.get("face_b") is not None] \
        or list(r.get("evidence") or [])
    ev = [{"face_a": e.get("face_a"), "face_b": e.get("face_b"), "type": e.get("type"),
           "position": e.get("position")} for e in _all_ev[:5]]
    ev = [e for e in ev if e["face_a"] is not None
          and e["type"] != "DEGENERATE_GEOMETRY"] or ev
    _ev_depth = {id(e): float(e.get("depth") or 0) for e in _all_ev if isinstance(e, dict)}
    _all_ev = sorted(_all_ev, key=lambda e: -_ev_depth.get(id(e), 0.0))
    if r["status"] == "FAIL":
        summary = _si_depth_summary(r, SI.summarize_depth)
        bands = summary["bands"]
        partial = (f"证据被截断（上限 {SELF_INTERSECT_MAX_EV} 条）"
                   if r.get("evidence_truncated") and not r.get("depth_summary")
                   else "部分穿透缺少深度读数")
        if summary["top"]:
            ev = summary["top"]
        band_txt = (f"真穿透 ≥{SI_DEEP_MM:g}mm {bands['deep']} 处 / "
                    f"{SI_MID_MM:g}–{SI_DEEP_MM:g}mm {bands['mid']} 处 / "
                    f"{SI_SHALLOW_MM:g}–{SI_MID_MM:g}mm {bands['shallow']} 处 / "
                    f"<{SI_SHALLOW_MM:g}mm {bands['touch']} 处")
        out_txt = ""
        if bands["out_bulge"]:
            out_txt = (f"；另有外凸 ≥{SI_DEEP_MM:g}mm {bands['out_bulge']} 处"
                       f"（其中纯外凸 {bands['out_only']} 处，最深 {bands['max_out_mm']:.1f}mm；"
                       "out_depth 不计入深穿）")
        if bands["deep"]:
            lead = (f"{partial}；至少确认深穿 {bands['deep']} 处（真扎入 pen_depth ≥{SI_DEEP_MM:g}mm，"
                    f"已见最深 {bands['max_mm']:.1f}mm）；已见分档："
                    if bands["incomplete"] else
                    f"深穿 {bands['deep']} 处（真扎入 pen_depth ≥{SI_DEEP_MM:g}mm，最深 {bands['max_mm']:.1f}mm）；分档：")
            _row(checks, "SELF_INTERSECT", "BLOCKED",
                 lead + f"{band_txt}{_si_y_txt(bands)}{out_txt}{depth}{note}"
                 + (f"；首处位置 {ev[0]['position']}（face_a={ev[0]['face_a']}）" if ev else ""),
                 f"先修深穿那 {bands['deep']} 处（evidence 已按真穿透深度排序），"
                 f"5–20mm 的 {bands['mid']} 处目检后记 known_limits" + tip_full,
                 evidence=ev)
        elif bands["incomplete"]:
            # 保留已见证据；检测器按相交类型和面编号排序，不保证最深的证据在前。
            _row(checks, "SELF_INTERSECT", "PASS_WITH_LIMITS",
                 f"{partial}：已见最深 {bands['max_mm']:.1f}mm，"
                 f"无法排除 ≥{SI_DEEP_MM:g}mm 深穿；已见分档：{band_txt}{out_txt}",
                 f"全量复判：python3 tools/geometry/self_intersect.py {path} --max-candidates=0 --max-report=0",
                 evidence=ev, exec="UNVERIFIED")
        elif bands["mid"]:
            _row(checks, "SELF_INTERSECT", "PASS_WITH_LIMITS",
                 f"无 ≥{SI_DEEP_MM:g}mm 真穿透；中档 {bands['mid']} 处需目检（{SI_MID_MM:g}–{SI_DEEP_MM:g}mm，"
                 f"最深 {bands['max_mm']:.1f}mm）；分档：{band_txt}{_si_y_txt(bands)}{out_txt}{depth}{note}",
                 "中档逐处出图目检：被遮住的记 known_limits，露在外面的修" + tip_full,
                 evidence=ev)
        elif bands["out_bulge"]:
            _row(checks, "SELF_INTERSECT", "PASS_WITH_LIMITS",
                 f"无 ≥{SI_MID_MM:g}mm 真穿透；外凸 ≥{SI_DEEP_MM:g}mm {bands['out_bulge']} 处"
                 f"（纯外凸 {bands['out_only']} 处，最深 {bands['max_out_mm']:.1f}mm）；"
                 f"分档：{band_txt}{out_txt}{depth}{note}",
                 "外凸是壳层擦边/翻边鼓出，按 out_bulge 逐处目检；不要记作穿透深穿" + tip_full,
                 evidence=ev)
        else:
            _row(checks, "SELF_INTERSECT", "PASS",
                 f"无 ≥{SI_MID_MM:g}mm 真穿透；全部 {bands['shallow'] + bands['touch']} 处 ≤{SI_MID_MM:g}mm"
                 f"（比布料碰撞厚度还浅）；分档：{band_txt}{out_txt}{depth}{note}")
    elif r["status"] == "WARN":
        _row(checks, "SELF_INTERSECT", "PASS_WITH_LIMITS",
             f"重叠/贴边 {r['edge_pierce_pairs']} 处、共面 {r['coplanar_pairs']} 处、"
             f"接触 {r['contact_pairs']} 处，无真穿模{note}",
             "通常是该焊该删的重叠薄片，不是穿模；逐件复核后决定")
    elif r["status"] == "PASS":
        if r["triangles"] < 2:
            # 检测器的单面快退不返回候选计数；不足两面不可能成对。
            tested = total = 0
        else:
            tested, total = r.get("candidate_pairs_tested"), r.get("candidate_pairs_total")
            if tested is None or total is None:
                _row(checks, "SELF_INTERSECT", "PASS_WITH_LIMITS", "未判：缺候选对统计",
                     "复查检测器输出，不要当通过", exec="UNVERIFIED")
                return
        _row(checks, "SELF_INTERSECT", "PASS",
             f"无自交（{r['triangles']} 面，候选 {tested}/{total} 对）{note}")
    else:
        _row(checks, "SELF_INTERSECT", "PASS_WITH_LIMITS", f"未判：未知检测状态 {r['status']!r}",
             "复查检测器输出，不要当通过", exec="UNVERIFIED")


def gate(path, intent="bind", *, buried_area_recheck=False):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".obj":
        checks, r = gate_obj(path, intent, buried_area_recheck=buried_area_recheck)
    elif ext in (".glb", ".gltf"):
        if ext == ".gltf":
            raise SystemExit("[g1gate] .gltf+外部分体走 Blender/convert；g1gate 吃 .obj / .glb（docs/114）")
        checks, r = gate_glb(path, intent, buried_area_recheck=buried_area_recheck)
    elif ext == ".fbx":
        raise SystemExit("[g1gate] FBX 不能直接进体检链——先 "
                         "blender -b -P _rigcheck\\tools/part/fbx_to_obj.py -- <in.fbx> <out.obj>（docs/714 §五）")
    elif ext == ".blend":
        raise SystemExit("[g1gate] blend 走 run.py audit/budget；g1gate 吃生成件 .obj / .glb")
    else:
        raise SystemExit(f"[g1gate] 不认识的类型 {ext}：吃 .obj / .glb")
    self_intersect_row(path, checks)
    structure_rows(checks)
    verdict = "PASS"
    for c in checks:
        verdict = _escalate(verdict, c["level"])
    # 未验证项单独列出：下游（交付判定 / manifest）要能一眼看出「哪几条没跑成」，
    # 而不是从 level 里反推。verdict 保持三态兼容，不引入第四态。
    r["unverified"] = [c["code"] for c in checks if c.get("exec") == "UNVERIFIED"]
    r["skipped"] = [c["code"] for c in checks if c.get("exec") == "SKIPPED"]
    r.update(verdict=verdict, rc=RC[verdict], checks=checks)
    return r


def render(r):
    lines = [f"== g1gate {r['file']}（{r['ext']}, src={r['src_sha']}, rev={r['g1gate_rev']}） =="]
    mark = {"PASS": "√", "PASS_WITH_LIMITS": "!", "BLOCKED": "×"}
    for c in r["checks"]:
        flag = "?" if c.get("exec") == "UNVERIFIED" else mark[c["level"]]
        lines.append(f" {flag} {c['code']:16s} {c['detail']}")
        if c["action"]:
            lines.append(f"     -> {c['action']}")
        if c["level"] == "BLOCKED":
            for step in HOWTO.get(c["code"], _DEFAULT_HOWTO):
                lines.append(f"        · {step}")
    n_b = sum(1 for c in r["checks"] if c["level"] == "BLOCKED")
    n_w = sum(1 for c in r["checks"] if c["level"] == "PASS_WITH_LIMITS")
    sb = r["readouts"].get("strata")
    if sb:
        m = sb.get("metrics") or {}
        seg = []
        for key, label in (("shells_per_1k", "壳"), ("bnd_per_1k", "边界"), ("nm_per_1k", "非流形")):
            v = m.get(key)
            if v and v.get("value") is not None:
                if sb.get("small_n"):
                    seg.append(f"{label}/千面 {v['value']:g}（同线 P50 {v['p50']:g} / max {v.get('max', '-')}）")
                else:
                    seg.append(f"{label}/千面 {v['value']:g}（同线 P50 {v['p50']:g} / P95 {v['p95']:g}）")
        if seg:
            tail = "；n<30，P95/P99 与 max 同义，仅报 P50/max" if sb.get("small_n") else ""
            lines.append(f" 同线 {sb['lineage']}（{sb['n_files']} 份 / {sb['n_parts']} 件，焊后口径）："
                         + "；".join(seg) + tail)
    top = r.get("topk") or []
    if top:
        lines.append(f" top{len(top)} 待核（同线分位排序，附位置；只是复核清单，不改判定）：")
        for t in top:
            bb = t.get("bbox") or []
            pos = "-" if len(bb) != 6 else (f"x{bb[0]:.2f}~{bb[1]:.2f} y{bb[2]:.2f}~{bb[3]:.2f} "
                                            f"z{bb[4]:.2f}~{bb[5]:.2f}")
            npct = "-" if t.get("nm_pct") is None else f"{t['nm_pct'] * 100:.0f}%"
            lines.append(f"     #{t['part']} 面{t.get('faces')} 非流形{t.get('nm_edges')}（同线分位 {npct}）"
                         f" 破口{t.get('hole_ratio')} 带{t.get('y_band')} {pos}"
                         f"{(' [' + t['suspect'] + ']') if t.get('suspect') else ''}")
    diag = r.get("buried_area_recheck")
    if diag is not None:
        lines.append(f" 埋入复采（只读，不改判定）：{diag['candidates']} 对候选，"
                     f"{diag['omitted_pairs']} 对超数量上限，{diag['budget_skipped']} 对超计算预算；{diag['exec']}")
        for q in diag["pairs"]:
            latest = q.get("second", q.get("first"))
            interval = f" [{latest['low']:.2%}, {latest['high']:.2%}]" if latest else ""
            assurance = q["target_shell_assurance"]
            if assurance == "local_self_intersection_checked":
                note = "目标壳局部自交检查无异常"
            elif assurance == "unverified":
                audit = q["target_audit"]
                count = audit.get("intersection_pairs")
                note = f"目标壳自交 {count} 对，未验证" if count else f"目标壳未验证：{audit['reason']}"
            else:
                note = "未单独验证目标壳自交"
            lines.append(f"     #{q['source_part']}→#{q['target_shell']}：原 {q['baseline_fraction']:.2%}，"
                         f"{q['status']}{interval}（{note}）")
    tail = {"PASS": "G1 出口成立：G2 贴图——网页 UV（G2 网页 UV）/ 拆分补全（G2 拆分→补全）二选一，不得跳过贴图直接绑定（G1 出口硬闸）",
            "PASS_WITH_LIMITS": f"{n_w} 项提醒——known_limits 记明后按出口继续",
            "BLOCKED": f"{n_b} 项阻断——先处理再重跑本命令"}[r["verdict"]]
    lines.append(f"判定 {r['verdict']}：{tail}")
    lines.append("人工出口（工具不判）：灰模正/背目视完整 + 三视角并排对照 参考图/views/ 无面桥嫌疑"
                 "（g1-inspection §对照闸；白模对照已接——离线等价物 _rigcheck/view_compare.py --mode gray，"
                 "叠加尺子 run.py overlay）")
    if r.get("structure_required"):
        lines.append("结构层严格模式（--require-structure）：STRUCT_PARTS_PRESENT / STRUCT_HAND_COUNT / "
                     "STRUCT_HAND_SPLIT 无证据即阻断；人工签字放行走 --accept-struct <code>[,<code>]")
    return "\n".join(lines)


def _escalate_structure(r, accept_struct=""):
    """`--require-structure`：把结构层里「没证据」的行升成阻断。

    SKIPPED 与 UNVERIFIED 同等对待——一个「这阶段测不了」、一个「只有人工证据」，
    对下游都是「不知道」。想放行只能逐条签收（`--accept-struct`），签收条写进
    `r["struct_accepted"]`，manifest / known_limits 才有痕；不签收就当场 BLOCKED。
    只读改写现有行，不新增判据（G1GATE_REV 3 的语义就是「同一批行、两种严格度」）。
    """
    acc = [s.strip() for s in (accept_struct or "").split(",") if s.strip()]
    unknown = [s for s in acc if s not in STRUCT_CODES]
    if unknown:
        print("（--accept-struct 忽略不认的代码：%s；只认 %s）"
              % (", ".join(unknown), "/".join(STRUCT_CODES)))
    for c in r["checks"]:
        if c["code"] in STRUCT_CODES and c.get("exec") != "OK" and c["code"] not in acc:
            c["level"] = "BLOCKED"
            c["detail"] += "（--require-structure：无证据即按未通过处理）"
    verdict = "PASS"
    for c in r["checks"]:
        verdict = _escalate(verdict, c["level"])
    r.update(verdict=verdict, rc=RC[verdict], struct_accepted=acc, structure_required=True)
    blocked = [c["code"] for c in r["checks"]
               if c["code"] in STRUCT_CODES and c["level"] == "BLOCKED"]
    if blocked:
        print("（结构层严格模式：%s 未验证即阻断；人工签字后加 --accept-struct 放行）"
              % "/".join(blocked))
    return r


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
    global _QUICK
    if "--quick" in argv:
        # 90k 件全量自交约 57s。批量筛时用 --quick 跳过自交并留一行可见——
        # 不做「只查半个模型」的假快扫（见 QUICK_SKIP_SELF_INTERSECT 处的实测）。
        argv.remove("--quick")
        _QUICK = True
    if "--json" in argv:
        i = argv.index("--json")
        if i + 1 >= len(argv):
            print("--json 需要参数值")
            return 2
        out = argv[i + 1]
        del argv[i:i + 2]
    area_recheck = "--buried-area-recheck" in argv
    if area_recheck:
        argv.remove("--buried-area-recheck")
    require_struct = "--require-structure" in argv
    if require_struct:
        argv.remove("--require-structure")
    accept_struct = ""
    if "--accept-struct" in argv:
        i = argv.index("--accept-struct")
        if i + 1 >= len(argv):
            print("--accept-struct 需要逗号分隔的 STRUCT_* 代码列表")
            return 2
        accept_struct = argv[i + 1]
        del argv[i:i + 2]
    if not argv:
        print(__doc__)
        return 2
    p = argv[0]
    if not os.path.exists(p):
        raise SystemExit(f"找不到 {p}")
    t0 = time.time()
    r = gate(p, intent, buried_area_recheck=area_recheck)
    if require_struct:
        _escalate_structure(r, accept_struct)
    print(render(r))
    print(f"（耗时 {time.time() - t0:.1f}s）")
    if out:
        d = os.path.dirname(os.path.abspath(out))
        os.makedirs(d, exist_ok=True)
        write_json(out, r, indent=1)
        print(f"json → {out}")
    return r["rc"]


if __name__ == "__main__":
    sys.exit(main())
