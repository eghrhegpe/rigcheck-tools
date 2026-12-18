"""按锚点白名单收紧 .work 残留（§二十.150 修订：废除字面词保护）。

第一版用 `final / tex / atlas` 这类**字面词**做保护，结果把 `final2…final17` 迭代输出、
`seam_relax/p0.1…p0.6` 参数扫、`__linked.glb` 导出件全保护住了——60 多个可重跑的东西冒充不可再生。

改为**锚点白名单**：只有下列具名模式留在工作树，其余一律归档。

用法:
  python3 tighten_work.py            # dry-run
  python3 tighten_work.py --apply
"""

import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402
import os, sys, json, hashlib, shutil, time

ROOT = "/home/user/dev/AI-3d-model-library"
DEST = os.path.join(ROOT, "_archive", "work-2026-12-10")
EXTS = (".blend", ".blend1", ".glb", ".vrm", ".fbx", ".obj")

# 锚点白名单（basename 匹配；大小写不敏感）
ANCHOR_SUBSTR = (
    "00_src",            # Tripo 源件（生成是随机的，没有第二份）
    "before_",           # 修前快照（审计痕迹）
    "refit_ws_",         # 8K 贴图三向校正结果
    "_wc.blend",         # 权重清理后的结果件
    "ikfk1.blend",       # IK/FK 切换件
    "k8_final.blend",    # 8K 稠密化网格
    "refit_bind.blend",  # refit 绑定基线
    "congyu_tpose_rigbuild",  # 当前唯一 T-pose 候选
)
DENY = ("__linked",)     # 导出件：即使在锚点目录也不留


def anchored(p):
    b = os.path.basename(p).lower()
    if b.endswith(".blend1"):     # 自动备份，不算锚点
        return None
    if any(d in b for d in DENY):
        return None
    for k in ANCHOR_SUBSTR:
        if k in b:
            return k
    return None


def main():
    apply = "--apply" in sys.argv
    keep, move = [], []
    for dp, dn, fn in os.walk(ROOT):
        if "/.git" in dp or "/_archive" in dp:
            continue
        if ".work" not in dp.split(os.sep):
            continue
        for f in fn:
            if not f.endswith(EXTS):
                continue
            p = os.path.join(dp, f)
            a = anchored(p)
            (keep if a else move).append((p, a, os.path.getsize(p)))

    print("TIGHT 锚点保留 %d 个  %.1f MB" % (len(keep), sum(k[2] for k in keep) / 1e6))
    for p, a, s in sorted(keep):
        print("TIGHT   KEEP %-14s %s" % (a, os.path.relpath(p, ROOT)))
    print("TIGHT 待归档 %d 个  %.1f MB" % (len(move), sum(m[2] for m in move) / 1e6))
    for p, _, s in sorted(move)[:8]:
        print("TIGHT   MOVE %s" % os.path.relpath(p, ROOT))
    if not move:
        print("TIGHT 已无待归档文件")
        return
    if not apply:
        print("TIGHT dry-run；加 --apply 执行")
        return
    n = 0
    for p, _, s in move:
        rel = os.path.relpath(p, ROOT)
        dst = os.path.join(DEST, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.exists(dst):
            stem, ext = os.path.splitext(dst)
            i = 1
            while os.path.exists("%s.dup%d%s" % (stem, i, ext)):
                i += 1
            dst = "%s.dup%d%s" % (stem, i, ext)
        shutil.move(p, dst)
        n += 1
    print("TIGHT MOVED %d" % n)
    # 重建 MANIFEST（以归档树为准，保留已有 sha256）
    mf = os.path.join(DEST, "MANIFEST.json")
    old = read_json(mf) if os.path.exists(mf) else {"files": [], "kept": []}
    idx = {m["path"]: m for m in old.get("files", [])}
    files = []
    for dp, dn, fn in os.walk(DEST):
        for f in fn:
            if f == "MANIFEST.json":
                continue
            p = os.path.join(dp, f)
            rel = os.path.relpath(p, DEST)
            e = dict(path=rel, bytes=os.path.getsize(p),
                     mtime=time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(os.path.getmtime(p))))
            if rel in idx and "sha256" in idx[rel]:
                e["sha256"] = idx[rel]["sha256"]
            files.append(e)
    json.dump(dict(archived_at="2026-12-10",
                   note="锚点白名单版（§二十.150 修订）：废除 final/tex/atlas 字面词保护",
                   count=len(files), bytes=sum(f["bytes"] for f in files),
                   sha256_covered=sum(1 for f in files if "sha256" in f),
                   files=files, kept=[k[0].replace(ROOT + "/", "") for k in keep]),
              open(mf, "w"), ensure_ascii=False, indent=1)
    print("TIGHT MANIFEST %d 个 / %.2f GB" % (len(files), sum(f["bytes"] for f in files) / 1e9))


if __name__ == "__main__":
    main()
