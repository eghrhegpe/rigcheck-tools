"""P1 跨件一致性（骨长台账 + 污染嫌疑骨分诊）。

用法:
  blender -b -P _rigcheck/bone_ledger.py -- --all
  blender -b -P _rigcheck/bone_ledger.py -- <a.blend> <b.blend> ...

分组：按 rigcheck-dist/<角色>/ 首层目录名分组；组内 <2 件只出台账不判。
输出：reports/bone_ledger.json（含 sha256、文件清单、逐件台账、偏差）
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, sys, os, json, glob
from bone_geom import pick_armature  # noqa: E402  （第四轮：族内唯一选骨架口径）
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rigcheck_util as _ru  # noqa: E402  （原子写：崩溃/断电不留半截 JSON）
from paths_hash import file_digest  # noqa: E402
from core.proportions import ledger, group_deviations, severity

def _default_root():
    """资产池默认位置：环境变量 RIGCHECK_DIST，否则仓库同级的 ../rigcheck-dist。

    2026-12-19 第三轮：原来硬编码了一台开发机上的绝对路径（rigcheck-dist 资产池的位置），
    换机/换 worktree 后 --all 静默 glob 到空表（看起来像「全组没有问题」）。
    现在 --root 可覆盖，池不存在时 --all 直接 rc=2 说清楚。
    """
    env = os.environ.get("RIGCHECK_DIST", "").strip()
    if env:
        return os.path.abspath(env)
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.normpath(os.path.join(repo, "..", "rigcheck-dist"))


def _argv():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    root, rest, i = None, [], 0
    while i < len(a):
        if a[i] == "--root" and i + 1 < len(a):
            root = a[i + 1]; i += 2; continue
        rest.append(a[i]); i += 1
    return root, rest


_ROOT_ARG, A = _argv()
ROOT = os.path.abspath(_ROOT_ARG) if _ROOT_ARG else _default_root()
ALL = "--all" in A
FILES = [x for x in A if x.endswith(".blend")]
if ALL:
    if not os.path.isdir(ROOT):
        print("NO_ROOT %s（用 --root 或环境变量 RIGCHECK_DIST 指定资产池）" % ROOT, file=sys.stderr)
        from core.verdict import emit
        raise SystemExit(emit("untested", reason="no_root", root=ROOT))
    FILES = sorted(f for f in glob.glob(ROOT + "/**/*.blend", recursive=True)
                   if "/.work/" not in f)


def _pid(path):
    ap = os.path.abspath(path)
    rel = os.path.relpath(ap, ROOT)
    return os.path.basename(ap) if rel.startswith("..") else rel


def role_of(path):
    ap = os.path.abspath(path)
    rel = os.path.relpath(ap, ROOT)
    if rel.startswith(".."):          # 显式传入的池外文件：按所在目录名分组
        return os.path.basename(os.path.dirname(ap)) or "misc"
    return rel.split(os.sep)[0]


def scan(path):
    try:
        bpy.ops.wm.open_mainfile(filepath=path)
    except Exception as e:
        return None, "open_fail:%s" % e
    rig = pick_armature(default=None)   # 第六轮：不再自排「骨数最多」，与其他工具同口径
    if rig is None:
        return None, "no_armature"
    L = ledger(rig)
    if not L:
        return None, "no_deform_bones"
    h = file_digest(path, "sha256", short=16) if os.path.getsize(path) < 400 * 1024 * 1024 else "skip"
    return dict(bones={k: round(v, 3) for k, v in L.items()}, nbones=len(rig.data.bones),
                ndeform=len(L), sha256=h), None


ledgers, meta, skipped = {}, {}, {}
# 2026-12-19：原来这里把脚本自动执行打开了，批量打开不可信 .blend 时会执行资产内嵌
# 脚本。只读骨名台账不需要执行脚本，明确关掉。
bpy.context.preferences.filepaths.use_scripts_auto_execute = False
for f in FILES:
    r, err = scan(f)
    if err:
        print("BL SKIP %-46s %s" % (os.path.basename(f)[:46], err))
        skipped[_pid(f)] = err
        continue
    pid = _pid(f)
    ledgers[pid] = r["bones"]
    meta[pid] = dict(role=role_of(f), nbones=r["nbones"], ndeform=r["ndeform"], sha256=r["sha256"],
                     hash_skipped=(r["sha256"] == "skip"))
    print("BL OK   %-46s bones=%d deform=%d" % (os.path.basename(f)[:46], r["nbones"], r["ndeform"]))

groups = {}
for pid, m in meta.items():
    groups.setdefault(m["role"], []).append(pid)

report = dict(groups={}, tol=0.05)
print("\nP1 group|n|common_bones|CRIT|HIGH|MED|verdict")
for role, members in sorted(groups.items()):
    sub = {p: ledgers[p] for p in members}
    d = group_deviations(sub, tol=0.05)
    sev = {p: severity(v) for p, v in d["per_piece"].items()}
    crit = sum(1 for p in sev for v in sev[p].values() if v == "CRIT")
    high = sum(1 for p in sev for v in sev[p].values() if v == "HIGH")
    med = sum(1 for p in sev for v in sev[p].values() if v == "MED")
    if "why" in d:
        verdict = "NO_JUDGE"
    elif crit:
        verdict = "RIG_CONTAMINATED"
    elif high:
        verdict = "RIG_SUSPECT"
    elif med:
        verdict = "RIG_MINOR"
    else:
        verdict = "RIG_CONSISTENT"
    print("P1 %-26s %d %-4d %-4d %-4d %-4d %s" % (role[:26], len(members), d["common_bones"], crit, high, med, verdict))
    for p in sorted(sev, key=lambda x: -sum(1 for v in sev[x].values() if v == "CRIT")):
        bad = d["per_piece"][p]
        if not bad:
            continue
        top = sorted(bad.items(), key=lambda kv: -abs(kv[1][2]))[:6]
        print("   - %-40s %s" % (os.path.basename(p)[:40],
              " ".join("%s:%+.0f%%(%s)" % (b.replace("DEF-", ""), v[2] * 100, sev[p][b]) for b, v in top)))
    report["groups"][role] = dict(n=len(members), members=sorted(members), common_bones=d["common_bones"],
                                 names_only=d.get("names_only", {}), why=d.get("why"),
                                 verdict=verdict, per_piece=d["per_piece"], severity=sev)

report["meta"] = meta
report["ledger"] = ledgers
report["skipped"] = skipped          # 失败资产也进台账（原来只打印，最终 JSON 里看不见）
os.makedirs(os.path.join(HERE, "reports"), exist_ok=True)
_ru.write_json(os.path.join(HERE, "reports", "bone_ledger.json"), report, indent=1)
print("\nP1 WROTE reports/bone_ledger.json  pieces=%d groups=%d skipped=%d"
      % (len(ledgers), len(groups), len(skipped)))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）
raise SystemExit(emit_rc(0, pieces=len(ledgers), groups=len(groups), skipped=len(skipped)))
