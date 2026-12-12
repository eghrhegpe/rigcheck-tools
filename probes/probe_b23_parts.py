"""probe_b23_parts — 批23：件分类 / 扫掠判词 / 区间解析收进 core 后逐位对数（纯 python）。

旧体一律 `rev:pose_sweep.py` 取源码注入当时全局（`probe.oldext.old_fn`），不需要 Blender。
件名语料不是编的：扫主仓所有 `.glb`（只读 JSON chunk 的 nodes/meshes 名），41 个文件 1 670 个件名。

顺带量一件事：`bind_audit.py` 里那套**内联**分类（line 213，前缀表比这里短）在同一语料上
会把这 1 670 个名字判错多少——这是"要不要并它"的唯一依据，本批不动它。
"""
import collections
import glob
import io
import json
import struct
import sys

sys.path.insert(0, ".")

import core.cli as CL
import core.partclass as PC
import core.sweep as CS
from pose import pose_sweep as PS
from probe.oldext import old_fn

BASE = "c9b2947"          # 批22 提交：分类/判词尚未动
fails, n = [], 0


def chk(tag, ok, detail=""):
    global n
    n += 1
    if not ok:
        fails.append("%s %s" % (tag, detail))


# 旧体的模块级全局：三张表也得按 HEAD 版取，不能用现在的（现在的已指向 core）
_old_src = __import__("subprocess").run(["git", "show", BASE + ":pose_sweep.py"],
                                        capture_output=True, text=True, check=True).stdout
_old_ast = __import__("ast").parse(_old_src)
_G = {"__builtins__": __builtins__}
for _n in _old_ast.body:
    if isinstance(_n, __import__("ast").Assign) and getattr(_n.targets[0], "id", None) in (
            "SKIN", "HAIR", "CONTROL"):
        _G[_n.targets[0].id] = __import__("ast").literal_eval(_n.value)

G = _G
old_klass = old_fn("pose_sweep.py", "klass", dict(G), rev=BASE)
old_worst = old_fn("pose_sweep.py", "worst_rows", dict(G), rev=BASE)
old_spike = old_fn("pose_sweep.py", "spike_max", dict(G), rev=BASE)
old_range = old_fn("pose_sweep.py", "parse_range", dict(G), rev=BASE)


# ── 1 件名语料：主仓里真实的 .glb 节点/网格名
def names_of(path):
    with open(path, "rb") as f:
        magic, _ver, _total = struct.unpack("<III", f.read(12))
        if magic != 0x46546C67:
            return []
        while True:
            h = f.read(8)
            if len(h) < 8:
                return []
            ln, ty = struct.unpack("<II", h)
            data = f.read(ln)
            if ty == 0x4E4F534A:
                d = json.loads(data.decode("utf-8"))
                out = []
                for k in ("nodes", "meshes"):
                    for it in d.get(k, []) or []:
                        if it.get("name"):
                            out.append(it["name"])
                return out


corpus = collections.Counter()
files = glob.glob("/home/user/dev/AI-3d-model-library/**/*.glb", recursive=True)
for p in files:
    try:
        for nm in names_of(p):
            corpus[nm] += 1
    except Exception as e:      # noqa: BLE001  读不出的件会让词频偏低，静默跳过等于改判据
        print("[b23] 跳过 %s：%s: %s" % (p, type(e).__name__, e), file=sys.stderr)
names = sorted(corpus)
chk("corpus.size", len(names) > 1000, "%d 个件名 / %d 个 glb" % (len(names), len(files)))

for nm in names:
    chk("klass." + nm, old_klass(nm) == PC.classify(nm),
        "%r vs %r" % (old_klass(nm), PC.classify(nm)))
    chk("delegate." + nm, PS.klass(nm) == PC.classify(nm))

# ── 2 判词：行集合穷举
rowsets = []
buckets = ("skin", "hair", "cloth")
for p999 in (1.0, 1.5, 2.0, 3.5):
    for ratio in (2.0, 9.0):
        for sp in (0.0, 0.004, 0.02):
            for b in buckets:
                rowsets.append([{"part": "p_%s" % b, "class": b, "p999": p999,
                                 "ratio": ratio, "spike_rate": sp}])
# 每类多件、含同类两行（考"按 p999 取最坏"而不是按 ratio）
rowsets.append([{"part": "a_skin", "class": "skin", "p999": 2.4, "ratio": 9.0, "spike_rate": 0.0},
                {"part": "b_skin", "class": "skin", "p999": 3.2, "ratio": 3.2, "spike_rate": 0.0}])
rowsets.append([{"part": "a_skin", "class": "skin", "p999": 1.2, "ratio": 1.2, "spike_rate": 0.09},
                {"part": "b_cloth", "class": "cloth", "p999": 2.0, "ratio": 2.0, "spike_rate": 0.0}])
rowsets.append([])

lim = {"skin": 2.0, "hair": 3.0, "cloth": 3.0}
lims = [lim, {"skin": 1.0, "hair": 1.0, "cloth": 1.0}]
splims = [None, {}, {"cloth": 0.005}, {"skin": 0.005, "cloth": 0.005}]
for rows in rowsets:
    for L in lims:
        for S in splims:
            a, b = old_worst(rows, "p999", 1, "skin"), CS.worst_rows(rows, key="p999", k=1, klass_filter="skin")
            chk("worst", [x["part"] for x in a] == [x["part"] for x in b])
            for c in buckets:
                chk("spike." + c, old_spike(rows, c) == CS.spike_max(rows, c))
            w0, v0 = old_fn("pose_sweep.py", "verdict", dict(G, worst_rows=old_worst, spike_max=old_spike),
                            rev=BASE)(rows, L, S)
            w1, v1 = CS.verdict(rows, L, S)
            chk("verdict.text", v0 == v1, "%r vs %r" % (v0, v1))
            chk("verdict.worst", {k: (v["part"] if v else None) for k, v in w0.items()} ==
                {k: (v["part"] if v else None) for k, v in w1.items()})
            chk("via_ps", PS.verdict(rows, L, S)[1] == v1)

# ── 3 区间解析：正常/坏值/边界
cases = ["-60,60,30", "-90,90,30", "0,0,30", "-30,30,0", "30,-30,10", "", "a,b,c", "1,2", "1,2,3,4",
         "-60,60,60", " -5 , 5 , 2.5 ", "0,100,7", "-1,1,0.25"]
for s in cases:
    for d in ((-60, 60, 30), (-1, 1, 1), (0, 0, 1)):
        a, b = old_range(s, d), CL.parse_range(s, d)
        chk("range.%r.%r" % (s, d), a == b, "%r vs %r" % (a, b))
        chk("range.delegate.%r" % s, PS.parse_range(s, d) == b)

# ── 4 bind_audit 内联表 vs core.classify：差异量化（不改它，只记数）
BA_SKIN = ("leg_", "body_", "head_", "arm_", "hand_", "foot_")
BA_HAIR = ("hair_long",)


def bind_audit_kind(nm):
    nm = nm.lower()
    return "skin" if nm.startswith(BA_SKIN) else ("hair" if nm.startswith(BA_HAIR) else "cloth")


diff = collections.Counter()
ex = collections.defaultdict(list)
for nm in names:
    a, b = PC.classify(nm), bind_audit_kind(nm)
    if a != b:
        diff[(b, a)] += 1
        if len(ex[(b, a)]) < 4:
            ex[(b, a)].append(nm)
for k, c in diff.most_common():
    print("  bind_audit=%-6s → core=%-6s : %4d  例 %s" % (k[0], k[1], c, ex[k]))
print("两套表判定不同的件名：%d / %d" % (sum(diff.values()), len(names)))

print("FAILS %d / %d" % (len(fails), n))
for f in fails[:8]:
    print("  ", f)
print("RESULT", "PASS" if not fails else "FAIL")
