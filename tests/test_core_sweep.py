# -*- coding: utf-8 -*-
"""test_core_sweep.py — core.partclass / core.sweep / core.cli.parse_range 的已知答案测试。

纯 python，无 bpy：这正是批23 把它们搬出 `pose_sweep` 的理由——`pose_sweep` 顶层拉 bpy，
那个模块里的纯函数判断在 CI 里一个都测不到。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core.cli as cli  # noqa: E402
import core.partclass as pc  # noqa: E402
import core.sweep as cs  # noqa: E402

FAIL = []


def check(tag, ok):
    print("%s %s" % ("PASS" if ok else "FAIL", tag))
    if not ok:
        FAIL.append(tag)


# ── 件分类：两条踩出来的判据
check("裸名 head 算皮肤（拆件后的件名）", pc.classify("head") == "skin")
check("head_ 前缀算皮肤", pc.classify("head_01") == "skin")
check("裸名 body 算皮肤（小春 body 含腿脚）", pc.classify("body") == "skin")
check("Body 大小写不敏感", pc.classify("Body.002") == "skin")
check("控点算 control，不稀释 cloth", pc.classify("WGT-RIG-Koharu_chest") == "control")
check("hair_bun / hair_cap / hair_tail 都算 hair",
      all(pc.classify(n) == "hair" for n in ("hair_bun_L", "hair_cap", "hair_tail_L")))
check("iris / glint / lash 算皮肤（脸部件）",
      all(pc.classify(n) == "skin" for n in ("iris_L", "glint_L", "lash_L")))
check("普通布料算 cloth", pc.classify("cloth_top_03") == "cloth")
check("四类齐全", pc.classes_ok() if hasattr(pc, "classes_ok") else
      set(map(pc.classify, ("head", "hair_cap", "cloth_top_03", "ctrl_x"))) == set(pc.CLASSES))

# ── 判词：三条坑
_rows = lambda c, p, r, s=0.0: {"part": "p_" + c, "class": c, "p999": p, "ratio": r, "spike_rate": s}
_lim = {"skin": 2.0, "hair": 3.0, "cloth": 3.0}
check("单边最大值 9× 但 p99.9 1.0 → OK（判词看 p99.9）",
      cs.verdict([_rows("skin", 1.0, 9.0)], _lim)[1] == "OK")
check("p99.9 5× → FAIL SKIN", cs.verdict([_rows("skin", 5.0, 5.0)], _lim)[1] == "FAIL SKIN")
check("取最坏行按 p999 不按 ratio",
      cs.verdict([_rows("skin", 2.4, 9.0), _rows("skin", 3.2, 3.2)], _lim)[0]["skin"]["p999"] == 3.2)
check("尖刺看该类全部行（p99.9 不是最坏的那件也要被看见）",
      cs.verdict([_rows("skin", 1.2, 1.2, 0.09), _rows("cloth", 2.0, 2.0)],
                 _lim, {"skin": 0.005})[1].startswith("FAIL SKIN"))
check("不传 spike_limits → 老行为", cs.verdict([_rows("skin", 1.2, 1.2, 0.09)], _lim)[1] == "OK")
check("两档都超 → 并列点名", cs.verdict([_rows("skin", 5, 5), _rows("cloth", 5, 5)], _lim)[1] == "FAIL SKIN+CLOTH")
check("空行集 → OK", cs.verdict([], _lim)[1] == "OK")
check("worst_rows 同类按 p999 取 k 件",
      [r["part"] for r in cs.worst_rows([_rows("skin", 1, 1), _rows("skin", 3, 3)], "p999", 1, "skin")] == ["p_skin"])
check("spike_max 取该类最大值",
      cs.spike_max([_rows("skin", 1, 1, 0.002), _rows("skin", 1, 1, 0.01), _rows("cloth", 1, 1, 0.5)], "skin") == 0.01)

# ── 区间解析
check("常规", cli.parse_range("-60,60,30", (-1, 1, 1)) == [-60, -30, 0, 30, 60])
check("含 0", 0.0 in cli.parse_range("-90,90,30", (-1, 1, 1)))
check("空串退默认", cli.parse_range("", (-30, 30, 30)) == [-30, 0, 30])
check("step=0 退默认", cli.parse_range("-30,30,0", (-30, 30, 30)) == [-30, 0, 30])
check("反向退默认", cli.parse_range("30,-30,10", (-30, 30, 30)) == [-30, 0, 30])
check("两段坏值退默认", cli.parse_range("1,2", (-5, 5, 5)) == [-5, 0, 5])

print("FAILED %d" % len(FAIL))
sys.exit(1 if FAIL else 0)
