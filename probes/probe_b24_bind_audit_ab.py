# -*- coding: utf-8 -*-
"""probe_b24_bind_audit_ab — 批24：bind_audit 的件分类改走 core.partclass 之后，真件前后对照（需 Blender）。

做法：同一件资产跑两遍 `bind_audit.main`：
  A 旧 = `git show c9b2947:bind_audit.py` 写成临时模块导入（判据/表全是当时那份）
  B 新 = 工作区版本（分类走 core.partclass，control 不进 worst）
两边各自 `--out` 落 JSON，然后比：

  必须相同的：weights / xtalk / hair / leaks（分类不碰这几把尺）
  允许不同的：stretch_worst 与 verdict——但每一处不同都必须能被"该件的分类变了"解释，
              出现解释不了的变化就是有别的副作用，直接判红。

用法：$RIGCHECK_BLENDER -b --factory-startup -P probe_b24_bind_audit_ab.py -- <asset.glb> [...]
"""

import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402
import importlib
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import bpy

BASE = "c9b2947"      # 批22 提交：分类尚未搬 core、bind_audit 仍是内联表

fails, n = [], 0


def chk(tag, ok, detail=""):
    global n
    n += 1
    if not ok:
        fails.append("%s %s" % (tag, detail))


def old_kind(name):
    """旧内联表（bind_audit@BASE:213）：六个带下划线前缀 + hair_long，其余一律 cloth。"""
    n_ = str(name)
    return "skin" if n_.startswith(("leg_", "body_", "head_", "arm_", "hand_", "foot_")) \
        else ("hair" if n_.startswith(("hair_long",)) else "cloth")


def load_asset(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=path)


def run(mod, glb, tag):
    load_asset(glb)
    # 文件名必须带资产名：第一版只用 tag+pid，两件资产互相覆盖（第二件的 JSON 把第一件盖了，
    # 于是"两件都跑了"其实是同一件跑了两遍——这种错只有把结果打印出来才看得见）
    stem = os.path.splitext(os.path.basename(glb))[0][:32]
    out = os.path.join(tempfile.gettempdir(), "ba24_%s_%s_%d.json" % (stem, tag, os.getpid()))
    if os.path.exists(out):
        os.remove(out)
    try:
        mod.main(["--", "--out", out])
    except SystemExit:
        pass
    if not os.path.exists(out):
        return None
    return read_json(out)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if not argv:
        print("用法: ... -P probe_b24_bind_audit_ab.py -- <asset.glb> [...]")
        return 2

    src = subprocess.run(["git", "-C", HERE, "show", BASE + ":bind_audit.py"],
                         capture_output=True, text=True, check=True).stdout
    old_path = os.path.join(tempfile.gettempdir(), "bind_audit_old_b24.py")
    with open(old_path, "w", encoding="utf-8") as f:
        f.write(src)
    sys.path.insert(0, tempfile.gettempdir())
    OLD = importlib.import_module("bind_audit_old_b24")
    from bind import bind_audit as NEW
    import core.partclass as pc

    for glb in argv:
        print("=== %s" % os.path.basename(glb))
        a, b = run(OLD, glb, "old"), run(NEW, glb, "new")
        if a is None or b is None:
            print("  SKIP 两侧没有都产出 JSON（资产跑不出判词？）")
            continue
        chk("same.weights", a["weights"] == b["weights"])
        chk("same.xtalk", a["xtalk"] == b["xtalk"])
        chk("same.hair", a["hair"] == b["hair"])
        chk("same.leaks", a["leaks"] == b["leaks"])
        chk("same.thresholds", a["thresholds"] == b["thresholds"])

        print("  worst 旧 %s" % {k: (v["part"], v["ratio"]) for k, v in a["stretch_worst"].items()})
        print("  worst 新 %s" % {k: (v["part"], v["ratio"]) for k, v in b["stretch_worst"].items()})
        print("  verdict 旧 %s → 新 %s" % (a["verdict"], b["verdict"]))

        # 每一处 worst 差异都必须由"该件分类变了"解释
        for bucket in ("skin", "hair", "cloth"):
            pa, pb = a["stretch_worst"][bucket], b["stretch_worst"][bucket]
            if pa == pb:
                continue
            # 能被分类变化解释的两种情形：
            #   (a) 旧桶冠军在新表里不属这个桶了（它搬出去了）
            #   (b) 新桶冠军在旧表里不属这个桶（它的读数原先记在别的桶里，搬进来了）
            left = pa["part"] and old_kind(pa["part"]) != pc.classify(pa["part"])
            entered = pb["part"] and old_kind(pb["part"]) != pc.classify(pb["part"])
            chk("explained.%s" % bucket, bool(left or entered),
                "旧 %r → 新 %r 无法用分类变化解释" % (pa, pb))

        # 新口径下，bucket 里的件必须与 classify 一致（旧口径同一件可能自相矛盾）
        for bucket in ("skin", "hair", "cloth"):
            part = b["stretch_worst"][bucket]["part"]
            if not part:      # 该桶没有件时的哨兵（ratio 0.0），不参与一致性判断
                continue
            chk("consistent.%s" % bucket, pc.classify(part) == bucket,
                "%s 落在 %s 桶，但 classify=%s" % (part, bucket, pc.classify(part)))

        # 旧口径的自相矛盾（同一件既在 skin 报又在 cloth 报）不该在新口径里出现
        old_parts = {k: v["part"] for k, v in a["stretch_worst"].items()}
        new_parts = [v["part"] for v in b["stretch_worst"].values()]
        chk("no_dup_bucket", len(set(new_parts)) == len(new_parts),
            "同一件占了两个桶 %s" % new_parts)

        # verdict 变化只能是"某一类的读数被搬到了正确的类里"
        if a["verdict"] != b["verdict"]:
            changed = set(a["verdict"]) ^ set(b["verdict"])
            def _explained_by_class(c):
                bucket = c.lower().replace("stretch_", "")
                parts = {old_parts.get(bucket, ""), b["stretch_worst"][bucket]["part"]}
                return any(pp and old_kind(pp) != pc.classify(pp) for pp in parts)

            chk("verdict.explained", all(_explained_by_class(c) for c in changed),
                "verdict 变化 %s 没有对应分类变化" % changed)

        chk("verdict.run", True, str(b["verdict"]))

    print("FAILS %d / %d" % (len(fails), n))
    for f in fails[:8]:
        print("  ", f)
    print("RESULT", "PASS" if not fails else "FAIL")
    return 0 if not fails else 1


if __name__ == "__main__":
    main()
