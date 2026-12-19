#!/usr/bin/env python3
"""salvage_triage 的桩：三档判定必须各自可复现，且在合成样本上不串档。

样本全部现搓到临时目录，不走绑定区（那批正在被清空）。
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from tools.uv import salvage_triage as T
def write(d, name, body):
    p = os.path.join(d, name)
    open(p, "w", encoding="utf-8").write(body)
    return p


def main():
    d = tempfile.mkdtemp(prefix="triage_")
    # 1) 已上图：与共享区同名
    write(d, "body_meter.py", '"""dup"""\nprint(1)\n')
    # 2) 一次性：写死资产名
    write(d, "fix_koharu_skirt.py",
          '"""fix 茉子 skirt"""\nimport bpy\nfor i in range(3):\n    bpy.ops.mesh.delete()\n'
          'bpy.ops.wm.save_as_mainfile(filepath="x.blend")\n' * 3)
    # 3) 一次性：短探针（<60 行、defs<=2、无 CLI）
    write(d, "probe_z.py", '"""probe"""\nimport bpy\nprint("z")\n')
    # 4) 待抽：通用、多函数、无写死
    # 能力词刻意用共享区台账里不出现的（flange/gusset/kerf），否则会被判 PROMOTED——
    # 那不是误判，是它真的被现有工具覆盖了（本轮第一版桩就是这么被自己的样例打脸的）
    big = '"""generic helper for flange gusset kerf tables"""\nimport numpy as np\n\n'
    big += "".join("def f%d(a):\n    return a + %d\n\n" % (i, i) for i in range(6))
    big += "def main():\n    print('flange gusset kerf')\n"
    big += "x = [1,2,3]\n" * 30
    write(d, "island_audit_generic.py", big)

    # 台账与共享区都以**仓库根**为准（rigcheck_tools.py 在根；共享区 = 根级 + 各族目录）。
    # 分层布局前本模块在根级，用 T.__file__ 的 dirname 恰好等于根；迁到 tools/uv/ 后
    # 那里没有台账，必须显式指根。
    ledger = T.ledger_purposes(os.path.join(HERE, "rigcheck_tools.py"))
    assert ledger, "台账读不到"
    shared = T.shared_stems(HERE)
    got = {}
    for f in sorted(os.listdir(d)):
        rec = T.scan(os.path.join(d, f))
        v, why = T.classify(rec, ledger, shared)
        got[f] = (v, why)
    print("PASS 判定：")
    for k, v in got.items():
        print("   %-28s → %-9s %s" % (k, v[0], v[1]))
    assert got["body_meter.py"][0] == "PROMOTED", got["body_meter.py"]
    assert got["fix_koharu_skirt.py"][0] == "ONESHOT", got["fix_koharu_skirt.py"]
    assert "写死资产名" in got["fix_koharu_skirt.py"][1]
    assert got["probe_z.py"][0] == "ONESHOT", got["probe_z.py"]
    assert got["island_audit_generic.py"][0] == "CANDIDATE", got["island_audit_generic.py"]
    print("PASS 共 4 桩")


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio

    ensure_utf8_stdio()      # 直跑打印 ✓⚠→，不兜底会撞 cp936（docs/143 修复 #6）
    raise SystemExit(main())
