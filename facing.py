# AI生成
"""facing.py — 判定角色的「正面轴」（面朝哪边）与 rig 约定是否 canonical

为什么存在（2026-11-29 实锤）：
  `shot_turnaround.py` 把 front 固定成「相机在 -Y 侧」，但自家 Rigify 重绑件
  的脚趾骨（DEF-toe）指向 **+Y** → 角色实际面朝 +Y，脚本渲出来的 `*_front.png`
  是**背面**（芳乃实测：`_front.png` 是后脑勺+发簪，`_back.png` 才是正脸）。
  「导入一个模型就遇到一次朝向不对」是本项目反复出现的坑，必须有工具化判据。

判据（几何，不靠纹理/不靠目检）：
  1. 正面轴 = 脚踝→脚趾的世界位移的水平分量方向（脚趾指哪 = 面朝哪）。
     取 DEF-toe.* 相对 DEF-foot.*；没有 toe 骨就用 shin 骨兜底。
  2. rig 约定是否 canonical：Blender/Rigify 惯例是「面朝 -Y 时角色左手在 +X」。
     记 L = up × f（up=+Z，f=水平朝向向量）为解剖学左手方向；
     若 `.L` 骨落在 -L 侧 → rig 与 canonical 不一致。
     **注意**：这一条只说明「rig 约定 vs canonical」，**不能证明身体被镜像**
     （镜像要拿网格对设定图/原始网格比，那是另一条线）。
  3. 交付基准（2026-11-30 定，`docs/172`）：**facing = +Y**（Blender）= 引擎 **−Z**（VRM 0.x）。
     全仓 8 件交付件实测一致 +Y；`canonical_facing` 字段按此判定，不再按 Blender 惯例 −Y。
     朝向不对的件 = 交付后与存量件反向，必须在绑骨前定下来（偏航 180° 就够）。

用法：
  python _rigcheck/facing.py x.glb            # 自动拉 blender 跑（人读）
  python _rigcheck/facing.py x.glb --json     # 机读
  blender -b --python _rigcheck/facing.py -- x.glb --json   # blender 内直接跑

退出码：0=判得出；1=判不出（无骨架）。
"""
import json
import os
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))

# 骨名前缀：Rigify 生成的是 DEF-*，也有 ARP 的 ORG-*/ctrl 命名
TOE_PATS = ("def-toe", "toe.l", "toe.r", "ball.l", "ball.r",
            "toes_01", "toe_01")   # ARP 骨名是 toes_01.l/.r（2026-11-30 实测漏判）；
                                   # 不能用裸 "toe"：会吃到 toes_01 / toe_fk / toe_pole 一堆
FOOT_PATS = ("def-foot", "foot.l", "foot.r")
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


def detect_facing(arm):
    """arm: bpy.types.Object（ARMATURE）。返回判据 dict。"""
    mw = arm.matrix_world
    head = lambda b: np.array(mw @ b.head_local, float)[:3]   # 骨头静止位（rest pose）世界坐标

    toe = _find_bone(arm, TOE_PATS)
    if toe is None:
        return {"ok": False, "reason": "找不到脚趾/脚掌骨（DEF-toe.* / Foot.*）"}
    base = _find_bone(arm, FOOT_PATS) or _find_bone(arm, SHIN_PATS)
    if base is None:
        return {"ok": False, "reason": "找不到脚/小腿骨"}
    d = head(toe) - head(base)
    horiz = np.array([d[0], d[1]])
    if np.linalg.norm(horiz) < 1e-6:
        return {"ok": False, "reason": "脚趾与脚踝同高，方向退化"}
    axis = int(np.argmax(np.abs(horiz)))
    sign = 1 if horiz[axis] > 0 else -1
    f = np.zeros(2)
    f[axis] = sign
    facing = AXIS_LABEL[(int(f[0]), int(f[1]))]

    # rig 约定 vs canonical：解剖左手方向 L = up × f = (-f.y, f.x)
    Ldir = np.array([-f[1], f[0]])
    lside = "未知"
    thL = _find_bone(arm, ("def-thigh.l", "thigh.l", "upleg.l"))
    thR = _find_bone(arm, ("def-thigh.r", "thigh.r", "upleg.r"))
    if thL is not None and thR is not None:
        mid = (head(thL)[:2] + head(thR)[:2]) / 2.0
        v = head(thL)[:2] - mid
        if np.linalg.norm(v) > 1e-6:
            lside = "canonical(.L 在解剖左手侧)" if np.dot(v, Ldir) > 0 else \
                    "非canonical(.L 落在解剖右手侧 → rig 左右与标准相反)"
    return {
        "ok": True,
        "armature": arm.name,
        "facing": facing,
        "facing_vec": [float(f[0]), float(f[1])],
        "toe_bone": toe.name,
        "base_bone": base.name,
        "toe_minus_base": [round(float(x), 4) for x in d],
        "l_side": lside,
        "canonical_facing": (facing == "+Y"),
        "note": "front 相机应放在 facing 一侧；本仓基准 = facing +Y（= 引擎 −Z，VRM 0.x，2026-11-30 定，见 docs/172）",
    }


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


def _in_blender():
    try:
        import bpy  # noqa: F401
        return True
    except ImportError:
        return False


def _find_blender():
    """Blender 发现已收敛到 blender_path（R9-F4）。保留本函数名与 None 语义。"""
    from blender_path import try_find
    return try_find()


def main(argv):
    if _in_blender():
        # Blender 里 sys.argv 含 blender 自身参数，只取 "--" 之后的部分
        argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else argv
    args = [a for a in argv if not a.startswith("--")]
    as_json = "--json" in argv
    if len(args) != 1:
        print("用法: python _rigcheck/facing.py <glb|blend|obj> [--json]")
        return 2
    src = os.path.abspath(args[0])
    if not os.path.isfile(src):
        print(f"文件不存在: {src}")
        return 2

    if _in_blender():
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
        cmd = [bl, "--factory-startup", "-b", "--python", os.path.join(HERE, "facing.py"),
               "--", src, "--json"]
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           text=True, encoding="utf-8", errors="replace", timeout=600)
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
        else:
            print(f"文件      : {os.path.basename(src)}")
            print(f"角色面朝  : {r['facing']}   ({r['toe_bone']} - {r['base_bone']} = {r['toe_minus_base']})")
            print(f"rig 左右  : {r['l_side']}")
            print(f"骨架      : {r['armature']}（场景内 {r.get('armature_count')} 根骨架）")
    return 0 if r.get("ok") else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
