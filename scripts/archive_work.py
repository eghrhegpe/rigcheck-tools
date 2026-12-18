"""把绑定区的 .work 中间件整体归档出工作树（§二十.150）。

为什么不是 rm：
  * `.work` 里混着源件（`00_src*`）、贴图迁移结果（`*tex*`/`*refit*`/`*obj8k*`）、
    以及被 5 个 T-pose 件引用的中间态——直接删会把不可再生的东西一起毁掉。
  * 目标只是"让管线看不见它们"，归档即可达成，且可逆。

保护规则（任一命中则留在原地）：
  P1 路径含当前 T-pose 候选 parts23（`congyu_tpose_rigbuild*`）
  P2 basename 以 `00_src` 开头
  P3 basename 含 obj8k / refit / final / atlas / tex / 贴图
  P4 位于 _quarantine_apose

用法:
  python3 archive_work.py            # dry-run，只出表
  python3 archive_work.py --apply    # 执行（移动 + 写 MANIFEST）
"""

import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402
import os, sys, json, hashlib, shutil, time

ROOT = "/home/user/dev/AI-3d-model-library"
DEST = os.path.join(ROOT, "_archive", "work-2026-12-10")
PROTECT_SUB = ("parts23/congyu_tpose_rigbuild",)
PROTECT_PREFIX = ("00_src",)
PROTECT_IN = ("obj8k", "refit", "final", "atlas", "tex", "贴图", "_quarantine_apose")


def sha(p, ext=""):
    if ext in (".png", ".jpg", ".jpeg", ".exr", ".tga"):
        return "skipped_large_binary"
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def protected(p):
    rel = os.path.relpath(p, ROOT).replace("\\", "/")
    b = os.path.basename(p)
    if any(s in rel for s in PROTECT_SUB):
        return "P1_tpose_candidate"
    if b.startswith(PROTECT_PREFIX):
        return "P2_source"
    low = b.lower()           # 只看文件名，不看目录名（否则名为 *final* 的目录会保护整棵子树）
    if any(k in low for k in PROTECT_IN):
        return "P3_irreplaceable"
    if "obj8k" in rel.lower():
        return "P3_obj8k_tree"
    return None


def restore():
    """--restore：按 MANIFEST 原路搬回。"""
    m = read_json(os.path.join(DEST, "MANIFEST.json"))
    n = 0
    for f in m["files"]:
        src = os.path.join(DEST, f["path"])
        dst = os.path.join(ROOT, f["path"])
        if not os.path.exists(src):
            continue
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.exists(dst):
            continue
        shutil.move(src, dst)
        n += 1
    print("ARC RESTORED %d files" % n)


def main():
    if "--restore" in sys.argv:
        restore()
        return
    apply = "--apply" in sys.argv
    items, keep = [], []
    for dp, dn, fn in os.walk(ROOT):
        if "/.git" in dp or "/_archive" in dp:
            continue
        if ".work" not in dp.split(os.sep):
            continue
        for f in fn:
            ext = os.path.splitext(f)[1].lower()
            if ext not in (".blend", ".blend1", ".glb", ".fbx", ".obj", ".png", ".jpg",
                           ".jpeg", ".exr", ".tga", ".json", ".md", ".log", ".txt", ".mtl", ".py"):
                continue
            if ext == ".json" and any(k in f.lower() for k in ("mask", "freeze", "manifest", "snapshot")):
                keep.append((os.path.relpath(p, ROOT), "P4_state_json", os.path.getsize(p)))
                continue
            p = os.path.join(dp, f)
            r = protected(p)
            if r:
                keep.append((os.path.relpath(p, ROOT), r, os.path.getsize(p)))
            else:
                items.append((p, os.path.getsize(p)))
    tot = sum(s for _, s in items)
    print("ARC 待归档 %d 个文件  %.2f GB" % (len(items), tot / 1e9))
    print("ARC 保护留原地 %d 个  %.2f GB" % (len(keep), sum(k[2] for k in keep) / 1e9))
    for r, why, s in sorted(keep)[:20]:
        print("ARC   KEEP %-10s %s" % (why, r))
    if not apply:
        print("ARC  dry-run；加 --apply 执行")
        return
    os.makedirs(DEST, exist_ok=True)
    man = []
    for p, s in items:
        rel = os.path.relpath(p, ROOT)
        dst = os.path.join(DEST, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        d = sha(p, os.path.splitext(p)[1].lower())
        shutil.move(p, dst)
        man.append(dict(path=rel, bytes=s, sha256=d,
                        mtime=time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(os.path.getmtime(dst)))))
    json.dump(dict(archived_at="2026-12-10", reason="§二十.150 绑定区清空：A-pose 时代中间件整体移出工作树",
                   count=len(man), bytes=sum(m["bytes"] for m in man),
                   files=man, kept=keep),
              open(os.path.join(DEST, "MANIFEST.json"), "w"), ensure_ascii=False, indent=1)
    print("ARC MOVED %d files -> %s" % (len(man), DEST))


if __name__ == "__main__":
    main()
