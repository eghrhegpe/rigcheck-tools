"""rig_fix_joints_sym.py — ARP 侧偏特征绑骨 bug 自动检测+修复（joints_symcheck 的检测+修一体版）

    # 只查不改（同 joints_symcheck，单资产）
    python -I _rigcheck/tools/rig/rig_fix_joints_sym.py <asset_dir>/joints.json
    # 自动分类病情并修（一级镜像 / 1a 混合，1a 需 --obj 量肘）
    python -I _rigcheck/tools/rig/rig_fix_joints_sym.py <asset_dir>/joints.json --obj <mesh.obj> --fix

背景：ARP smart_joints 被侧偏特征（马尾/大袖/发饰）挡深度检测，单侧或整链 z 崩到底
（手尖贴地），绑出 rest pose 歪斜。详见 docs/103 §侧偏特征。

病情分级（自动判别）：
  一级   右臂崩、左臂链单调降且肘明显低于肩 → 整链镜像（右=镜像左）
  一级1a 右臂崩、左腕手尖可信但左肘≈肩同高（肘本身也崩）→ 腕手尖镜像 + 双肘几何量测
  二级   左右全错/上下颠倒 → 镜像无效，转几何顶点云重建（见 build_joints_geom 类脚本）

量肘几何法：高度带内左臂最外缘（x > xmax-0.01m）顶点质心 z。测量轴 = joints.json z
（高度）对应的 mesh 轴（朝 +Y 资产 = mesh Y，不是 mesh z=前后方向）——本工具按包围盒
最大跨度轴自动定位，不手猜。
"""
import json
import os
import shutil
import sys
import os as _os, sys as _sys  # noqa: E402
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from rigcheck_util import write_json, read_json  # noqa: E402

PAIRS = [
    ("left_shoulder", "right_shoulder"),
    ("left_elbow", "right_elbow"),
    ("left_wrist", "right_wrist"),
    ("left_hand_tip", "right_hand_tip"),
    ("left_thigh", "right_thigh"),
    ("left_knee", "right_knee"),
    ("left_ankle", "right_ankle"),
]
ARM = ["shoulder", "elbow", "wrist", "hand_tip"]
X_TOL = 0.03   # 镜像和阈值 3cm
Z_TOL = 0.03   # z差阈值 3cm
NEAR_GROUND = 0.15   # 手尖/腕低于此高度(15cm) = 崩到底（按 ~1m 角色经验值）


def load(path):
    return read_json(path)


def sym_pairs(j):
    """返回 [(键名, x镜像和, z差)]"""
    out = []
    for L, R in PAIRS:
        if L not in j or R not in j:
            continue
        l, r = j[L], j[R]
        out.append((L[5:], l[0] + r[0], r[2] - l[2]))
    return out


def check(j):
    """打印对称校验，返回坏对数"""
    bad = 0
    for name, xs, zd in sym_pairs(j):
        flag = ""
        if abs(xs) > X_TOL:
            flag += " ★X镜像偏%.1fcm" % (xs * 100)
        if abs(zd) > Z_TOL:
            flag += " ★Z差%.1fcm" % (zd * 100)
        if flag:
            bad += 1
        print("  %-10s x镜像和=%+.4f z差=%+.4f%s" % (name, xs, zd, flag))
    return bad


def chain_z(j, side):
    return [j[side + "_" + k][2] for k in ARM]


def classify(j):
    """判病情级别。返回 'mirror' | 'hybrid' | 'geom'"""
    lz = chain_z(j, "left")
    rz = chain_z(j, "right")
    # 左链单调降（肩>肘>腕>手尖，给 1cm 容差）
    mono = all(lz[i] > lz[i + 1] - 0.01 for i in range(3))
    # 肘明显低于肩（≥3cm）
    elbow_clear = (lz[0] - lz[1]) >= 0.03
    # 右臂崩（腕或手尖近地，或腕远低于左腕）
    right_collapsed = (rz[2] < NEAR_GROUND or rz[3] < NEAR_GROUND
                       or rz[2] < lz[2] - 0.15)
    if not right_collapsed:
        return "none"
    if mono and elbow_clear:
        return "mirror"
    if mono and not elbow_clear:
        return "hybrid"
    return "geom"


def read_obj_verts(path):
    vs = []
    with open(path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            if line.startswith("v "):
                t = line.split()
                vs.append((float(t[1]), float(t[2]), float(t[3])))
    return vs


def measure_elbow_z(obj_path, shoulder_z, wrist_z):
    """几何量测左肘高度（健壮版，全在 OBJ 帧内测，返回 OBJ 帧高度值）。

    旧版三个硬编码假设会翻车（丛雨实测）：
      1. lateral 轴="更散那条" → 侧偏特征让某轴假性更散
      2. 左=lateral>0 → 丛雨 x>0 堆马尾，量到马尾
      3. 高度带用 joints 绝对值过滤 → joints 帧(ARP)与 OBJ 帧不同源，丛雨 joints 用 z
         但 OBJ 帧高度轴是 y，拿 z 值过滤 y 轴顶点 = 高度带空

    健壮版：
      - 高度轴 = OBJ 跨度最大（自动，不猜）
      - 对称轴 = 镜像最近邻 median 最小的 lateral（侧偏只抬高 max，median 干净）
      - 高度带 = OBJ 帧身高比例 55%~72%（不混 joints 绝对值）
      - 手臂侧 = 对称两侧中外缘顶点更丰满的那侧（侧偏特征侧外缘稀疏）
      - 返回多候选供人工目检验证
    """
    import numpy as np
    vs = read_obj_verts(obj_path)
    if not vs:
        raise RuntimeError("OBJ 无顶点: " + obj_path)
    V = np.array(vs)
    # 高度轴 = 跨度最大
    spans = {a: float(np.ptp(V[:, a])) for a in range(3)}
    hax = max(spans, key=spans.get)
    lat = [a for a in range(3) if a != hax]
    print("    高度轴自动检测: " + " ".join("%s=%.3f" % ("xyz"[a], spans[a]) for a in range(3))
          + "  → 选 %s" % "xyz"[hax])
    # 对称轴 = 镜像最近邻 median 最小（子采样加速）
    rng = np.random.RandomState(0)
    sub = V[rng.choice(len(V), min(len(V), 3000), replace=False)]
    sym_scores = {}
    for ax in lat:
        mirror = sub.copy(); mirror[:, ax] = -mirror[:, ax]
        d = np.sqrt(((V[None, :, :] - mirror[:, None, :]) ** 2).sum(axis=2)).min(axis=1)
        sym_scores[ax] = float(np.median(d))
    sym_axis = min(sym_scores, key=sym_scores.get)
    print("    对称轴评分(median镜像距): "
          + " ".join("%s=%.4f" % ("xyz"[a], sym_scores[a]) for a in lat)
          + "  → 选 %s" % "xyz"[sym_axis])
    # 高度带 = OBJ 帧身高比例 55%~72%（肘段）
    hmin, hmax = V[:, hax].min(), V[:, hax].max()
    hspan = hmax - hmin
    hlo, hhi = hmin + 0.55 * hspan, hmin + 0.72 * hspan
    band = V[(V[:, hax] > hlo) & (V[:, hax] < hhi)]
    if len(band) == 0:
        raise RuntimeError("肘高度带空 [%f, %f]（高度轴 %s）" % (hlo, hhi, "xyz"[hax]))
    # 对称两侧各量外缘，手臂侧 = 外缘顶点更丰满（侧偏特征侧外缘稀疏）
    sides = {}
    for sgn, sname in [(+1, "正"), (-1, "负")]:
        arm = band[band[:, sym_axis] * sgn > 0.02]
        if len(arm) == 0:
            continue
        xmax = arm[:, sym_axis].max()
        outer = arm[arm[:, sym_axis] > xmax - 0.01]
        sides[sname] = (len(outer), float(outer[:, hax].mean()))
    if not sides:
        raise RuntimeError("对称两侧均无外缘顶点")
    # 选外缘顶点最多的侧 = 真手臂
    arm_side = max(sides, key=lambda s: sides[s][0])
    ez = sides[arm_side][1]
    print("    几何量测左肘: 高度轴=%s 对称轴=%s" % ("xyz"[hax], "xyz"[sym_axis]))
    for s in ("正", "负"):
        if s in sides:
            tag = " ←真手臂" if s == arm_side else " ←侧偏特征"
            print("      对称轴%s侧: 外缘n=%d 高度=%.4f%s" % (s, sides[s][0], sides[s][1], tag))
    return ez


def fix_mirror(j):
    """整链镜像：右臂 = 镜像左臂（x 取反，y/z 用左值）"""
    for k in ARM:
        L, R = "left_" + k, "right_" + k
        old = j[R][:]
        lft = j[L]
        j[R] = [-lft[0], lft[1], lft[2]]
        print("  %s: %s -> %s (镜像自 %s)" % (R, [round(v, 4) for v in old],
                                              [round(v, 4) for v in j[R]], L))


def fix_hybrid(j, obj_path):
    """混合：腕/手尖镜像左，双肘几何量测 z（x 保留各自原值）"""
    for k in ("wrist", "hand_tip"):
        L, R = "left_" + k, "right_" + k
        old = j[R][:]
        lft = j[L]
        j[R] = [-lft[0], lft[1], lft[2]]
        print("  %s: %s -> %s (镜像自 %s)" % (R, [round(v, 4) for v in old],
                                              [round(v, 4) for v in j[R]], L))
    ez = measure_elbow_z(obj_path, j["left_shoulder"][2], j["left_wrist"][2])
    for name in ("left_elbow", "right_elbow"):
        old = j[name][:]
        j[name][2] = ez
        print("  %s: %s -> z=%.4f (几何量测)" % (name, [round(v, 4) for v in old], ez))


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    path = os.path.abspath(sys.argv[1])
    args = sys.argv[2:]
    fix = "--fix" in args
    obj = args[args.index("--obj") + 1] if "--obj" in args else None

    d = load(path)
    j = d["joints"]
    print("=== 对称校验（前） ===")
    bad = check(j)
    if not bad:
        print("  全部对称 PASS，无需修")
        return 0

    level = classify(j)
    print("\n=== 病情判别: %s ===" % level)
    lz = chain_z(j, "left")
    rz = chain_z(j, "right")
    print("  左臂链 z: " + "->".join("%.3f" % v for v in lz))
    print("  右臂链 z: " + "->".join("%.3f" % v for v in rz))

    if level == "none":
        print("  右臂未崩（对称偏差在镜像可修范围外），人工复核")
        return 1
    if level == "geom":
        print("  左右全错/整体失败，镜像法无效。转几何顶点云重建")
        print("  （参考 千恋万花-鞍马小春/.work/tripo_redo/build_joints_geom.py）")
        return 1
    if not fix:
        print("\n（--fix 未给，仅诊断。一级/1a 可自动修）")
        return 0

    shutil.copy(path, path + ".pre_symfix.bak")
    print("已备份 -> joints.json.pre_symfix.bak")

    if level == "mirror":
        print("\n=== 整链镜像修 ===")
        fix_mirror(j)
    elif level == "hybrid":
        print("\n=== 混合修（腕手尖镜像 + 双肘几何量测）===")
        if not obj:
            print("1a 病情需 --obj <mesh.obj> 量肘，缺参中止")
            return 2
        fix_hybrid(j, obj)

    write_json(path, d, indent=2)
    print("\n=== 对称校验（后） ===")
    bad2 = check(j)
    print("\n修后坏对: %d（前 %d）" % (bad2, bad))
    return 0


if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    sys.exit(main())
