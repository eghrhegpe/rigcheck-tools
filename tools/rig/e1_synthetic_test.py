"""tools/rig/e1_synthetic_test.py — 合成极端案例轰炸 part_peek：已知缺陷造出来，看闸门抓不抓得住

    python _rigcheck\\tools/rig/e1_synthetic_test.py          # 生成 OBJ + 跑 part_peek + 出战况表
    python _rigcheck\\tools/rig/e1_synthetic_test.py --keep   # 只生成不测

放 _rigcheck/（脚本纪律），产物落 _rigcheck/reports/synthetic/。
每个案例是「一个已知的答案」：生成时就知道缺什么/坏什么，part_peek 的判定对答案。
"""
# path bootstrap: repo root + script dir (moved into tools/rig)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.abspath(__file__)))  # noqa: E402
from proc_io import run_capture, py_argv  # noqa: E402

import os
import subprocess
import sys
import registry

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rigcheck_util  # noqa: E402  （显式入 path 兼容隔离模式：UTF-8 stdio 兜底）
from paths_hash import reports_root  # noqa: E402  报告根唯一事实源

rigcheck_util.ensure_utf8_stdio()

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(str(reports_root()), "synthetic")


# ---------- OBJ 构造积木 ----------

class Mesh:
    def __init__(self):
        self.v = []   # (x,y,z)
        self.f = []   # [i,j,k,...] 1-based

    def box(self, cx, cy, cz, sx, sy, sz):
        """加一个长方体，返回其顶点基址（1-based）。"""
        b = len(self.v)
        for dx in (-1, 1):
            for dy in (-1, 1):
                for dz in (-1, 1):
                    self.v.append((cx + dx * sx / 2, cy + dy * sy / 2, cz + dz * sz / 2))
        # 立方体 8 顶点布局: idx = b + (dx>0)*4 + (dy>0)*2 + (dz>0) + 1
        q = [b + i + 1 for i in range(8)]
        faces = [
            [q[0], q[1], q[3], q[2]],  # y-
            [q[4], q[6], q[7], q[5]],  # y+
            [q[0], q[4], q[5], q[1]],  # x-
            [q[2], q[3], q[7], q[6]],  # x+
            [q[0], q[2], q[6], q[4]],  # z-
            [q[1], q[5], q[7], q[3]],  # z+
        ]
        self.f.extend(faces)
        return q

    def open_box(self, cx, cy, cz, sx, sy, sz):
        """无盖盒（5 面）→ 大边界边。"""
        b = len(self.v)
        for dx in (-1, 1):
            for dy in (-1, 1):
                for dz in (-1, 1):
                    self.v.append((cx + dx * sx / 2, cy + dy * sy / 2, cz + dz * sz / 2))
        q = [b + i + 1 for i in range(8)]
        self.f.extend([
            [q[0], q[1], q[3], q[2]],
            [q[0], q[4], q[5], q[1]],
            [q[2], q[3], q[7], q[6]],
            [q[0], q[2], q[6], q[4]],
            [q[1], q[5], q[7], q[3]],
        ])

    def tube(self, cx, cy, cz, sx, sy, sz):
        """两端开口的方管（4 面，缺 x−/x+）→ 2 条独立边界环（b=2，χ=0）。"""
        b = len(self.v)
        for dx in (-1, 1):
            for dy in (-1, 1):
                for dz in (-1, 1):
                    self.v.append((cx + dx * sx / 2, cy + dy * sy / 2, cz + dz * sz / 2))
        q = [b + i + 1 for i in range(8)]
        self.f.extend([
            [q[0], q[1], q[3], q[2]],  # y-
            [q[4], q[6], q[7], q[5]],  # y+
            [q[0], q[2], q[6], q[4]],  # z-
            [q[1], q[5], q[7], q[3]],  # z+
        ])

    def open_corner(self, cx, cy, cz, sx, sy, sz):
        """只留三个相邻面（缺 y+/x+/z+）→ 多开口，b≥3（判「碎/开壳」的样本）。"""
        b = len(self.v)
        for dx in (-1, 1):
            for dy in (-1, 1):
                for dz in (-1, 1):
                    self.v.append((cx + dx * sx / 2, cy + dy * sy / 2, cz + dz * sz / 2))
        q = [b + i + 1 for i in range(8)]
        self.f.extend([
            [q[0], q[1], q[3], q[2]],  # y-
            [q[0], q[4], q[5], q[1]],  # x-
            [q[0], q[2], q[6], q[4]],  # z-
        ])

    def plane(self, cx, cy, cz, sx, sy):
        """零体积薄片。"""
        b = len(self.v) + 1
        self.v.extend([(cx - sx / 2, cy - sy / 2, cz), (cx + sx / 2, cy - sy / 2, cz),
                       (cx + sx / 2, cy + sy / 2, cz), (cx - sx / 2, cy + sy / 2, cz)])
        self.f.append([b, b + 1, b + 2, b + 3])

    def flip_last_boxes(self, n_boxes):
        """把最后 n_boxes 个四边面的绕向反转让法线朝内 → 负体积。box() 一盒 6 面全反。"""
        nf = len(self.f)
        for i in range(nf - 6 * n_boxes, nf):
            self.f[i].reverse()

    def write(self, path, prec=4):
        fmt = "{:." + str(prec) + "f}"
        with open(path, "w", encoding="utf-8") as fh:
            for x, y, z in self.v:
                fh.write(f"v {fmt.format(x)} {fmt.format(y)} {fmt.format(z)}\n")
            for face in self.f:
                fh.write("f " + " ".join(str(i) for i in face) + "\n")


def humanoid(mesh, hand="fingers", feet=True):
    """块状小人：躯干+头+双臂+双腿。hand='fingers' 手部带 5 指小盒；'ball' 无指球桩。"""
    mesh.box(0, 0, 0.55, 0.30, 0.18, 0.35)          # 躯干
    mesh.box(0, 0, 0.80, 0.16, 0.16, 0.14)          # 头
    for s in (-1, 1):
        mesh.box(s * 0.22, 0, 0.62, 0.08, 0.08, 0.25)   # 臂
        hx = s * 0.26
        if hand == "fingers":
            mesh.box(hx, 0, 0.47, 0.06, 0.10, 0.05)     # 掌
            for k in range(5):                           # 5 指小盒
                mesh.box(hx + s * 0.01, -0.04 + k * 0.02, 0.435, 0.03, 0.012, 0.05)
        else:
            mesh.box(hx, 0, 0.47, 0.07, 0.12, 0.07)      # 无指球桩
        mesh.box(s * 0.09, 0, 0.20, 0.10, 0.10, 0.40)    # 腿
        if feet:
            mesh.box(s * 0.09, 0.05, 0.02, 0.10, 0.12, 0.05)  # 脚
    return mesh


# ---------- 案例清单（答案写死在注释里）----------

def case_baseline():
    m = humanoid(Mesh())
    return m, "全件健康（对照）", None


def case_no_feet():
    m = humanoid(Mesh(), feet=False)
    return m, "缺双脚", "feat:缺件——part_peek 测不出「件没生成」，预期漏检 ⚠️"


def case_no_fingers():
    m = humanoid(Mesh(), hand="ball")
    return m, "缺手指（球桩手）", "feat:缺件——预期漏检 ⚠️"


def case_shattered():
    m = Mesh()
    for i in range(60):  # 躯干碎成 60 个不相连小块
        m.box((i % 10) * 0.04 - 0.18, (i // 10 % 2) * 0.04, 0.55 + (i // 20) * 0.04,
              0.03, 0.03, 0.03)
    return m, "碎成60块", "feat:件数异常（60件）+ 每件微小，可疑件应为 0（小块不触发比例阈值）——看件数"


def case_gear():
    m = humanoid(Mesh())
    g = Mesh()  # 齿轮虹膜：一圈小盒互相重叠 → 焊后非流形边密集
    import math
    for k in range(24):
        a = k / 24 * 2 * math.pi
        g.box(0 + 0.03 * math.cos(a), 0 + 0.03 * math.sin(a), 0.80, 0.02, 0.02, 0.01)
    m.v.extend(g.v)
    base = len(m.v) - len(g.v)
    m.f.extend([[i + base for i in face] for face in g.f])
    return m, "齿轮虹膜（重叠盒）", "feat:非流形件——预期标 非流形/碎"


def case_hollow():
    m = humanoid(Mesh())
    m.open_box(0, 0, 0.80, 0.14, 0.14, 0.12)  # 头换成无盖空壳
    return m, "空腔壳（无盖盒头）", "feat:开放薄面 b=1 χ=1 → 只记 topo=disc，不进 suspect（docs/712 落地）"


def case_negvol():
    m = humanoid(Mesh())
    m.flip_last_boxes(1)  # 头盒绕向反转
    return m, "负体积（法线内翻）", "feat:负体积标记"


def case_negvol_open():
    """开壳（缺一面）+ 全体翻面：体积符号无定义（docs/709）。
    改后预期：不报「负体积」（边界边>0），该件记 vol_na=体积判据不适用。"""
    m = humanoid(Mesh())
    b = len(m.f)
    m.open_box(0, 0, 0.88, 0.12, 0.12, 0.10)   # 另挂一个无盖壳，避开原头盒重叠
    for i in range(b, len(m.f)):
        m.f[i].reverse()
    return m, "开壳 + 翻面（负体积前提）", "feat:开壳件体积符号无定义 → 不报负体积，记 vol_na"


def case_sheet():
    m = humanoid(Mesh())
    m.plane(0, 0.10, 0.80, 0.12, 0.12)  # 脸前挂一片零体积面片
    return m, "零体积薄片", "feat:单片 topo=disc；开放薄面不计可疑件（docs/712 落地）"


def case_two_loops():
    """方管（两端开口）→ 2 条独立边界环：b=2 / χ=0（V8−E12+F4）。
    与「一条破口」（hollow，b=1 / χ=1）对照——这是 b 的唯一用途：分开口的个数，不是开口大小。"""
    m = humanoid(Mesh())
    m.tube(0, 0.20, 0.55, 0.10, 0.10, 0.10)
    return m, "方管（两个开口）", "feat:b=2 χ=0 → topo=tube（袖筒/裙摆），不进 suspect"


def case_multi_open():
    """缺三面的角块：**仍是 b=1**（三条外边界经共享顶点 q0 连成一条环）。
    这条案例的价值是反证「b 不等于缺面数」——盒类构造造不出 multi，
    真 multi 样本只能来自存量件（docs/712：511v 件 b=3、71v 件 b=2 χ=2）。
    新口径下它被判「薄壳」（disc），与 docs/712 抽查一致：开放薄面不送补面。"""
    m = humanoid(Mesh())
    m.open_corner(0, 0.20, 0.55, 0.10, 0.10, 0.10)
    return m, "缺三面的角块（b 仍=1）", "feat:反证 b≠缺面数；b=1 → topo=disc，不进 suspect"


def case_welded_shells():
    """两块立方体角对角相距 1e-7：坐标不同 = 两块壳，但落进同一个 0.1 mm 量化格 → 焊成一件。
    这是 `shells` / `shell_merges` 的合成样本——存量 26 份源件里只有拆件版命中 4 处，
    素体全为 0，不造合成就等于没有正样本（docs/712 §落地四）。需要 7 位小数才写得出这个差。"""
    m = humanoid(Mesh())
    m.prec = 7
    m.box(0, 0, 1.00, 0.06, 0.06, 0.06)                      # 第一块，对角顶点 (0.03,0.03,1.03)
    m.box(0.06 + 1e-7, 0.06 + 1e-7, 1.06 + 1e-7, 0.06, 0.06, 0.06)   # 第二块，其 (−−−) 角与之差 1e-7
    return m, "两块壳被 0.1mm 焊并（角对角差 1e-7）", \
        "feat:该件 shells=2、汇总 shell_merges=1 / shell_merged_parts=1（只读数，不进 suspect）"


CASES = [case_baseline, case_no_feet, case_no_fingers, case_shattered,
         case_gear, case_hollow, case_negvol, case_negvol_open, case_sheet,
         case_two_loops, case_multi_open, case_welded_shells]


def main():
    argv = list(sys.argv[1:])
    # `--json <path>`：这个脚本是多案例批跑，结论散在 stdout 的行里（"件数 / 可疑件 / ⚠"）。
    # 落盘把「每个案例跑了哪条、退出码多少、命中了哪几行」变成一条记录——
    # 它本身没有 PASS/FAIL 判定（是诊断批跑，不是闸门），所以 JSON 里也不编一个。
    json_out = None
    if "--json" in argv:
        i = argv.index("--json")
        json_out = argv[i + 1] if len(argv) > i + 1 else "e1_synthetic_test.json"
        del argv[i:i + 2]
    keep = "--keep" in argv
    os.makedirs(OUT, exist_ok=True)
    rows = []
    for fn in CASES:
        m, name, expect = fn()
        path = os.path.join(OUT, f"{fn.__name__[5:]}.obj")
        m.write(path, getattr(m, "prec", 4))
        rows.append((fn.__name__[5:], name, expect, path))

    if keep:
        for _, _, _, p in rows:
            print(p)
        return

    records = []
    for stem, name, expect, path in rows:
        print(f"\n{'=' * 60}\n案例: {name}  ({stem}.obj)")
        print(f"预期: {expect}")
        r = run_capture(py_argv(registry.find_script(HERE, "part_peek.py"), path), encoding="utf-8", errors="replace", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        out = r.stdout or ""
        hit = []
        if r.returncode:
            print(f"  ⚠ part_peek 退出码 {r.returncode}：{(r.stderr or '').strip()[:200]}")
        # 只打关键行：件数、可疑件、表尾件清单
        for line in out.splitlines():
            if any(k in line for k in ("件数", "可疑件", "⚠", "零容差壳", "焊并")):
                hit.append(line.strip())
                print("  " + line.strip())
        # 可疑件明细
        tail = [l for l in out.splitlines() if l.strip().startswith("#")]
        if tail:
            print("  件清单（前 6 行）:")
            for l in tail[:6]:
                print("   " + l)
        records.append({"stem": stem, "case": name, "expect": expect, "rc": r.returncode,
                        "lines": hit, "parts_listed": len(tail)})

    if json_out:
        rigcheck_util.emit_json({"case_count": len(records), "cases": records},
                                json_out, echo=False)


if __name__ == "__main__":
    main()
