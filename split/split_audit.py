# -*- coding: utf-8 -*-
"""split_audit.py — `splitgate` 的读数视图（薄封装，不再自带判据）

    blender -b asset.blend --python split_audit.py -- [--out r.json] [--strict]

docs/793 收敛：本文件曾自带一套 parts/materials/max_shell_share 判据（SPLIT_OK/PARTIAL/
MONOLITH），与 `split_gate.py` 的六条 G1–G6 重复且阈值不同（4 件/3 材质/0.40 vs 8 件/3 材质/0.45）。
同一资产两个结论，是最坏的一种「标准零散」。现在判据只有一处：`split_gate.judge()`；
本文件只负责把它包成 JSON 给 `status` 读，外加一个 `named_parts` 计数（split_gate 不算这个）。

输出字段：
  verdict        split_gate 的 SPLIT_PASS / SPLIT_FAIL
  parts/materials/max_shell_share   取自 split_gate.stats
  named_parts    名字含部位词的件数（本文件额外算，供人读，不参与判定）
  codes          split_gate 的 G1–G6 明细
"""
import json
import re
import sys
from pathlib import Path

try:
    import bpy  # noqa: F401
except ModuleNotFoundError:  # pragma: no cover
    bpy = None

sys.path.insert(0, str(Path(__file__).resolve().parent))
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rigcheck_util import parse_kv_argv, repo_rel, sha256_of  # noqa: E402

AUDIT_REV = 2
PART_WORDS = ("body", "head", "face", "hair", "brow", "eye", "mouth", "ear",
              "skirt", "dress", "cloth", "shirt", "coat", "cape", "sleeve",
              "shoe", "boot", "sock", "stocking", "glove", "hat", "ribbon",
              "arm", "hand", "leg", "foot", "tail", "weapon", "sword")


def named_part(name):
    low = name.lower()
    return any(re.search(r"(^|[_\-.])" + w, low) or low.startswith(w) for w in PART_WORDS)


def audit(strict=False):
    import split_gate as sg
    r = sg.probe_blend(strict=strict)
    objs = [o for o in bpy.data.objects if o.type == "MESH" and not sg.is_aux(o.name)]
    st = r["stats"]
    return {
        "tool_rev": AUDIT_REV,
        "source": "split_gate",
        "gate_rev": sg.SPLIT_GATE_REV,
        # 被测件归属（docs/1108 §八）：只按资产名索引的读数会被当成另一套服装的判词
        "file": repo_rel(bpy.data.filepath),
        "src_sha": sha256_of(bpy.data.filepath, short=16),
        "verdict": r["verdict"],                    # SPLIT_PASS / SPLIT_FAIL
        "parts": st["parts"],
        "materials": st["materials"],
        "max_part_share": st["max_vert_share"],   # 最大「件」占比，不是连通壳占比
        "max_tri_share": st["max_tri_share"],
        "unbound": st["unbound"],
        "named_parts": sum(1 for o in objs if named_part(o.name)),
        "codes": r["codes"],
    }


def main(argv=None):
    o = parse_kv_argv(argv) if argv is not None else parse_kv_argv()
    if bpy is None:
        print("SPLIT need_blender")
        return 2
    d = audit(strict="strict" in o)
    errs = [c["code"] for c in d["codes"] if c.get("level") == "ERROR"]
    print(f"SPLIT parts={d['parts']} materials={d['materials']} "
          f"max_part={d['max_part_share']} named={d['named_parts']} "
          f"→ {d['verdict']} {errs}")
    if "quiet" not in o:
        for c in d["codes"]:
            print(f"  [{c['level']}] {c['code']} {c['msg']}")
    if o.get("out"):
        p = Path(o["out"])
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"json → {p}")
    return 0 if d["verdict"] == "SPLIT_PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
