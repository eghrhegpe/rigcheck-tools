# AI生成
"""facing.py — 判定角色的「正面轴」（面朝哪边）与 rig 约定的朝向轴合规（facing_spec_ok）

为什么存在（2026-11-29 实锤）：
  `shot_turnaround.py` 把 front 固定成「相机在 -Y 侧」，但自家 Rigify 重绑件
  的脚趾骨（DEF-toe）指向 **+Y** → 角色实际面朝 +Y，脚本渲出来的 `*_front.png`
  是**背面**（芳乃实测：`_front.png` 是后脑勺+发簪，`_back.png` 才是正脸）。
  「导入一个模型就遇到一次朝向不对」是本项目反复出现的坑，必须有工具化判据。

判据（几何，不靠纹理/不靠目检）：
  1. 正面轴 = 脚踝→脚趾的世界位移的水平分量方向（脚趾指哪 = 面朝哪）。
     取 DEF-toe.* 相对 DEF-foot.*；没有 toe 骨就用 shin 骨兜底。
  2. rig 左右是否 canonical：Blender/Rigify 惯例是「面朝 -Y 时角色左手在 +X」。
     记 L = up × f（up=+Z，f=水平朝向向量）为解剖学左手方向；
     若 `.L` 骨落在 -L 侧 → rig 与 canonical 不一致。
     **注意**：这一条只说明「rig 约定 vs canonical」，**不能证明身体被镜像**
     （镜像要拿网格对设定图/原始网格比，那是另一条线）。
  3. 交付基准（2026-11-30 定，`docs/172`）：**facing = +Y**（Blender）= 引擎 **−Z**（VRM 0.x）。
     全仓 8 件交付件实测一致 +Y。
     朝向不对的件 = 交付后与存量件反向，必须在绑骨前定下来（偏航 180° 就够）。

**术语消歧（2026-12-02，R35-F1）**：本文件输出两个正交的量，过去都叫 canonical，
于是同一批 8 件在 `docs/125`（左右标注）标「非canonical」、在 `docs/172`（朝向轴）标
「canonical_facing=true 全绿」——读者同时读到两个相反结论。现改名：

| 字段 | 指什么 | 本仓基准 |
|---|---|---|
| `facing_spec_ok` | **朝向轴**是否合规（面朝方向对不对） | `facing == "+Y"`（= 引擎 −Z，VRM 0.x，2026-11-30 定） |
| `l_side` | **左右骨标注**是否 canonical（`.L` 落在解剖左手侧与否） | 与朝向轴无关；7/8 指针件非canonical（`docs/125` L2） |

`canonical_facing` 旧名保留为**别名**（同值），读 JSON 的旧脚本不至于当场炸；
新代码/新文档一律用 `facing_spec_ok`。

用法：
  python _rigcheck/facing.py x.glb            # 自动拉 blender 跑（人读）
  python _rigcheck/facing.py x.glb --json     # 机读
  blender -b --python _rigcheck/facing.py -- x.glb --json   # blender 内直接跑

渲染侧另有一组**纯函数**（不 import bpy，可在 CPython 侧测）：`parse_front_axis` /
`resolve_front` / `front_cam_offset` / `front_ortho_width` —— 「朝向 → 相机摆哪、取景多宽」。
第一个消费者是 `anim_render.py`（R38-F56：它原先默认硬编码 +Y，脸朝 ±X 的件渲出侧视图当正面）。

退出码：0=判得出；1=判不出（无骨架）。
"""

import os as _os, sys as _sys
_RC_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _RC_ROOT not in _sys.path:
    _sys.path.insert(0, _RC_ROOT)
from core.blender_path import blender_argv  # noqa: E402
from core.cli import payload as _argv  # noqa: E402
from proc_io import run_capture  # noqa: E402
from riglib import in_blender  # noqa: E402
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))

# 骨名前缀：Rigify 生成的是 DEF-*，也有 ARP 的 ORG-*/ctrl 命名
TOE_PATS = ("def-toe", "toe.l", "toe.r", "ball.l", "ball.r",
            "toes_01", "toe_01", "lefttoebase", "righttoebase",  # 末两项：Mixamo 命名
            "toebase")   # Tripo 口径：L_ToeBase / R_ToeBase（2026-12-11 莲实测漏判）
                                   # ARP 骨名是 toes_01.l/.r（2026-11-30 实测漏判）；
                                   # 不能用裸 "toe"：会吃到 toes_01 / toe_fk / toe_pole 一堆
FOOT_PATS = ("def-foot", "foot.l", "foot.r", "leftfoot", "rightfoot",   # 末两项：Mixamo
             "l_foot", "r_foot")   # Tripo 口径：L_Foot / R_Foot
SHIN_PATS = ("def-shin", "shin.l", "shin.r", "lowerleg", "calf")

AXIS_LABEL = {(1, 0): "+X", (-1, 0): "-X", (0, 1): "+Y", (0, -1): "-Y"}


def _find_bone(arm, pats):
    """按小写片段找骨；命中多个时取名字最短的（避免 DEF-toe.L.001 盖掉 DEF-toe.L）。"""
    hits = []
    for b in arm.data.bones:
        n = b.name.lower()
        for p in pats:
            if p in n:
                hits.append((len(b.name), b))
                break
    if not hits:
        return None
    hits.sort(key=lambda t: t[0])
    return hits[0][1]



def front_frame(arm, default=(0.0, -1.0, 0.0)):
    """骨架 → (front, side, back, source, info)；判不出/判据抛异常都干净回退 default。

    3 个渲染脚本（hilite_render / pose_render / view_compare）各抄过一遍
    「try detect_facing → if ok: front/side/back + rig(...)」，这里给唯一实现。
    `source` 是打印用的来源串；`info` 原样带回来，调用方要打印失败原因时直接用。
    """
    try:
        info = detect_facing(arm)
    except Exception as e:                      # 判据自己炸了也不能让渲染挂掉
        info = {"ok": False, "reason": f"判据异常: {e}"}
    if info.get("ok"):
        f = info["facing_vec"]
        front = (float(f[0]), float(f[1]), 0.0)
        src = f"rig({info['facing']} via {info['toe_bone']})"
    else:
        front = tuple(default)
        src = f"default({AXIS_LABEL.get((int(round(default[0])), int(round(default[1]))), 'custom')})"
    side = (-front[1], front[0], 0.0)
    back = (-front[0], -front[1], 0.0)
    return front, side, back, src, info

def detect_facing(arm):
    """arm: bpy.types.Object（ARMATURE）。返回判据 dict。"""
    mw = arm.matrix_world
    head = lambda b: np.array(mw @ b.head_local, float)[:3]   # 骨头静止位（rest pose）世界坐标

    toe = _find_bone(arm, TOE_PATS)
    base = _find_bone(arm, FOOT_PATS) or _find_bone(arm, SHIN_PATS)
    tail = lambda b: np.array(mw @ b.tail_local, float)[:3]
    d = None
    if toe is None:
        # 文档承诺过「没有 toe 骨就用 shin 兜底」，实现里一直没做（2026-12-11 莲 v19 实测：
        # 这件只有 DEF-foot/DEF-shin，无趾骨 → 直接 refused，朝向无从判）。兜底口径：
        # 取**脚骨自身指向**（踝→趾尖）当 toe 向量；它同时含向下分量，只取水平投影即可。
        fb = _find_bone(arm, FOOT_PATS)
        if fb is None:
            return {"ok": False, "reason": "找不到脚趾/脚掌骨（DEF-toe.* / Foot.*），也无脚骨可兜底"}
        d = tail(fb) - head(fb)
        toe, base = fb, fb
    if base is None:
        return {"ok": False, "reason": "找不到脚/小腿骨"}
    if d is None:
        d = head(toe) - head(base)
    horiz = np.array([d[0], d[1]])
    if np.linalg.norm(horiz) < 1e-6:
        return {"ok": False, "reason": "脚趾与脚踝同高，方向退化"}
    axis = int(np.argmax(np.abs(horiz)))
    sign = 1 if horiz[axis] > 0 else -1
    f = np.zeros(2)
    f[axis] = sign
    facing = AXIS_LABEL[(int(f[0]), int(f[1]))]

    # 解剖左手方向 L = up × f = (-f.y, f.x)
    Ldir = np.array([-f[1], f[0]])

    # 左右骨标注是否 canonical（`.L` 是否落在解剖左手侧）——与 `facing_spec_ok` 正交，
    # 两个量过去都叫 canonical（2026-12-02 R35-F1 消歧改名）。
    lside = "未知"
    thL = _find_bone(arm, ("def-thigh.l", "thigh.l", "upleg.l"))
    thR = _find_bone(arm, ("def-thigh.r", "thigh.r", "upleg.r"))
    if thL is not None and thR is not None:
        mid = (head(thL)[:2] + head(thR)[:2]) / 2.0
        v = head(thL)[:2] - mid
        if np.linalg.norm(v) > 1e-6:
            lside = "canonical(.L 在解剖左手侧)" if np.dot(v, Ldir) > 0 else \
                    "非canonical(.L 落在解剖右手侧 → rig 左右与标准相反)"
    facing_spec_ok = (facing == "+Y")
    return {
        "ok": True,
        "armature": arm.name,
        "facing": facing,
        "facing_vec": [float(f[0]), float(f[1])],
        "toe_bone": toe.name if toe is not None else None,
        "base_bone": base.name,
        "toe_minus_base": [round(float(x), 4) for x in d],
        "l_side": lside,
        # 朝向轴是否合规（R35-F1：与 l_side 的左右 canonical 正交，旧名 canonical_facing 保留为别名）
        "facing_spec_ok": facing_spec_ok,
        "canonical_facing": facing_spec_ok,
        "note": "front 相机应放在 facing 一侧；本仓基准 = facing +Y（= 引擎 −Z，VRM 0.x，2026-11-30 定，见 docs/172）。"
                "facing_spec_ok=朝向轴是否合规；l_side=左右骨标注是否 canonical（两量正交，勿混读，见 R35-F1）",
    }


# ── 朝向 → 相机摆放（R38-F56）──────────────────────────────────────────────
# 动因：`anim_render.py` 把正面轴默认写死 +Y，脸朝 ±X 的资产（`docs/103` 小春当时实测
# 脸朝 ±X）不带 `--axis` 就跑 → 相机在 +Y 侧，等于从侧方拍「正面」，而 `pose_render` /
# `shot_turnaround` 早已走 detect_facing。把「显式覆盖 → 骨架判据 → 交付基准回退」的优先级
# 与相机位移一并收在这里，免得下一个渲染脚本再各写一遍（写死一次就复现一次 `docs/125` 的渲反）。
FRONT_AXES = {"+X": (1.0, 0.0), "-X": (-1.0, 0.0), "+Y": (0.0, 1.0), "-Y": (0.0, -1.0)}
FRONT_FALLBACK = (0.0, 1.0)   # 本仓交付基准 = facing +Y（`docs/172`：Blender +Y = 引擎 −Z）


def parse_front_axis(value):
    """`--axis` 值 → (水平单位向量, 规范化标签)；非法 → (None, 原因)。

    只认水平四向：±Z 是上下，不是「脸朝哪边」——front=±Z 时 side/back 向量会退化成零向量，
    相机落包围盒中心、视线零向量，静默渲废图（R38-F51 在 shot_turnaround 实锤过）。
    裸写 `X` / `y` 按正方向理解（历史命令行只有单字母）。
    """
    s = (value or "").strip().upper()
    if not s:
        return None, "空值"
    if s[0] not in "+-":
        s = "+" + s
    if s in FRONT_AXES:
        return FRONT_AXES[s], s
    return None, f"{value!r} 不是水平正面轴（只认 {'/'.join(FRONT_AXES)}）"


def resolve_front(arm, override=None):
    """正面朝向：显式覆盖优先 → 骨架脚趾骨判据 → 交付基准 +Y 回退。

    返回 `(front2d, source, note)`。source 是来源标签（写进日志，事后能分辨「自动判的」
    还是「人指定的」）；note 非空表示走了回退，值是原因。
    """
    if override:
        vec, detail = parse_front_axis(override)
        if vec is not None:
            return vec, f"override({detail})", ""
        return FRONT_FALLBACK, "fallback(+Y)", f"--axis {detail}，回退 +Y"
    try:
        info = detect_facing(arm)
    except Exception as e:                       # noqa: BLE001 —— 判据崩了不该让整次渲染失败
        info = {"ok": False, "reason": f"判据异常: {e}"}
    if info.get("ok"):
        f = info["facing_vec"]
        return (float(f[0]), float(f[1])), f"rig({info['facing']} via {info['toe_bone']})", ""
    return FRONT_FALLBACK, "fallback(+Y)", str(info.get("reason") or "判不出朝向")


def front_cam_offset(front, dist, back=False):
    """相机相对取景中心的水平位移：从 front 侧看过来；back=True 换到对面。"""
    s = -1.0 if back else 1.0
    return (front[0] * s * dist, front[1] * s * dist, 0.0)


def front_ortho_width(size, front):
    """正交相机横向取景宽度 = 垂直于视线的那个水平轴跨度。

    脸朝 ±X 时画面横轴是 Y —— 仍按 `max(size.x, size.z)` 取景会把 Y 方向的肩宽裁掉。
    """
    return size[1] if abs(front[0]) > 0.5 else size[0]


def analyze_scene():
    """在 Blender 内跑：对场景里的骨架做判据。"""
    import bpy
    arms = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"]
    if not arms:
        return {"ok": False, "reason": "场景里没有骨架（无 rig 资产判不出朝向）"}
    if len(arms) > 1:
        arms.sort(key=lambda o: len(o.data.bones), reverse=True)
    r = detect_facing(arms[0])
    r["armature_count"] = len(arms)
    return r


def _find_blender():
    """Blender 发现已收敛到 blender_path（R9-F4）。保留本函数名与 None 语义。"""
    from core.blender_path import try_find
    return try_find()


_OPP = {"+X": "-X", "-X": "+X", "+Y": "-Y", "-Y": "+Y"}


def _h_axis(lbl):
    lbl = str(lbl or "").upper()
    return f"{lbl[1:]}{lbl[0]}" if lbl[:1] in ("+", "-") and len(lbl) == 2 else lbl


def plain_rig_lines(r):
    """把骨架朝向读数翻成人话：脚尖=正面、相机站哪看哪、交付基准与左右标定。"""
    f = str(r.get("facing"))
    b = _OPP.get(f, f)
    fh, bh = _h_axis(f), _h_axis(b)
    vec = r.get("toe_minus_base") or []
    xy = f"[{vec[0]}, {vec[1]}]" if len(vec) >= 2 else "—"
    out = [
        f"人话 1 · 本骨架脚本认为：角色（脚尖朝向）正面朝 {fh}（{f}，Blender 世界坐标下角色正脸向外的方向）。",
    ]
    if r.get("toe_bone") and r.get("toe_bone") == r.get("base_bone"):
        out.append(f"  怎么判的：骨架里没有单独脚趾骨，这里用脚掌骨自身指向（骨 {r['base_bone']} 从脚跟到脚尖的方向）"
                   f"代替脚尖方向，水平投影 {xy}，忽略上下分量。")
    else:
        out.append(f"  怎么判的：拿脚趾骨（{r.get('toe_bone')}）减去脚/踝骨（{r.get('base_bone')}）的位置差，"
                   f"水平分量 {xy} 指向哪边，脚就往哪伸、人就面朝哪边。")
    out.append(f"  相机怎么摆：拍正面（front）时，相机站在角色面朝那一侧，即相机放在 {fh} 侧、镜头朝 {bh} 看；拍背面换到对面。")
    if r.get("facing_spec_ok"):
        out.append(f"  交付朝向检查：当前正面朝 {fh}，符合本仓交付基准（+Y）——Blender 的 +Y 前方对应引擎/VRM 的 -Z 前方。")
    else:
        out.append(f"  交付朝向检查：当前朝 {fh}，不是默认的 +Y（本仓交付基准 = 角色正面朝 +Y，对应引擎/VRM 的 -Z 前方）。"
                   f"如果有下游脚本把正面写死成 +Y 且不带自动朝向，先旋转模型摆正，或显式给它传 --axis {f}。")
    ls = str(r.get("l_side") or "")
    if "非canonical" in ls:
        out.append("  左右骨检查：要注意！名字叫 .L 的腿/手骨实际落在解剖右手侧（跟标准相反）——"
                   "摆左右动作、做镜像权重或按 .L/.R 猜左右前，先修正骨架左右标定。")
    elif "canonical" in ls:
        out.append("  左右骨检查：名字叫 .L 的骨确实在角色的解剖左手侧（角色自己的左手边），左右命名与身体一致。")
    else:
        out.append("  左右骨检查：未判定（没找到成对大腿左右骨），不建议只凭骨名后缀猜左右。")
    return out


def plain_rig_refusal(r):
    """骨架朝向判不出时的白话建议（退出码 2 保持原义：没判，不是朝向违规）。"""
    reason = str(r.get("reason") or "")
    if "没有骨架" in reason:
        why = ("原因：这份模型还没绑骨（场景里找不到骨架），所以读不到脚尖。骨架朝向判据对它不适用，"
               "但网格几何还在——可以用几何版 objface 判朝向。")
    elif "找不到脚趾" in reason or "找不到脚/小腿骨" in reason:
        why = ("原因：骨架里没匹配到常见命名的脚趾/脚掌骨（支持 toe / ToeBase / Foot / ball 等命名）。"
               "若用了自定义骨名，判据认不出来。")
    elif "同高" in reason or "退化" in reason:
        why = "原因：脚趾相对脚踝几乎只有上下位移、水平投影太短，脚尖指哪边算不出来（比如脚垂直朝下）。"
    else:
        why = "原因：本次骨架朝向没能形成有效判断（退出码 2 表示没判，不代表朝向不合格）。"
    return why + " 怎么办：改跑几何版 run.py objface \"<模型.obj/glb>\"（可加 --render 出两张正反图看脸认方向），两条口径互相印证。"


def main(argv):
    if in_blender():
        # Blender 里 sys.argv 含 blender 自身参数，只取 "--" 之后的部分
        argv = _argv() if "--" in sys.argv else argv
    args = [a for a in argv if not a.startswith("--")]
    as_json = "--json" in argv
    if len(args) != 1:
        print("用法: python _rigcheck/facing.py <glb|blend|obj> [--json]")
        return 2
    src = os.path.abspath(args[0])
    if not os.path.isfile(src):
        print(f"文件不存在: {src}")
        return 2

    if in_blender():
        import bpy
        if src.lower().endswith(".blend"):
            bpy.ops.wm.open_mainfile(filepath=src)
        else:
            bpy.ops.wm.read_factory_settings(use_empty=True)
            if src.lower().endswith(".glb") or src.lower().endswith(".gltf"):
                bpy.ops.import_scene.gltf(filepath=src)
            else:
                bpy.ops.wm.obj_import(filepath=src)
        r = analyze_scene()
    else:
        bl = _find_blender()
        if not bl:
            print("找不到 blender.exe（设 RIGCHECK_BLENDER 环境变量）")
            return 2
        cmd = blender_argv(bl, os.path.join(HERE, "facing.py"), src, "--json",
                           factory_startup=True, exit_code="1", python_flag="--python")
        p = run_capture(cmd, timeout=600)
        out = p.stdout or ""
        line = ""
        for ln in out.splitlines():
            if ln.strip().startswith("{"):
                line = ln.strip()
        if not line:
            print("blender 未产出结果:\n" + "\n".join(out.splitlines()[-15:]))
            return 2
        r = json.loads(line)

    if as_json:
        print(json.dumps(r, ensure_ascii=False))
    else:
        if not r.get("ok"):
            print(f"判不出: {r.get('reason')}")
            print(plain_rig_refusal(r))
        else:
            print(f"文件      : {os.path.basename(src)}")
            print(f"角色面朝  : {r['facing']}   ({r['toe_bone']} - {r['base_bone']} = {r['toe_minus_base']})")
            print(f"rig 左右  : {r['l_side']}")
            print(f"骨架      : {r['armature']}（场景内 {r.get('armature_count')} 根骨架）")
            for ln in plain_rig_lines(r):
                print(ln)
    return 0 if r.get("ok") else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
