#!/usr/bin/env python
"""assets_purity_gate.py — 资源区纯度闸（防「绑定产物混进 rigcheck-assets」）

背景：资源区原先只靠 .gitignore 的目录黑名单 `**/绑定成品/` 拦绑定产物，
v17/v19/v20 用一个不在黑名单里的目录名 `绑定基线/` 就绕过去了（顺带让 ADR 把错落点写成了事实）。
本闸不看目录名，直接看字节内容。

规则（只读，不依赖 Blender / 第三方库）：
    F1  `.blend` 出现在资源区            → FAIL（工程源只属成品区 rigcheck-dist）
    F2  `.glb` 里 `skins[].joints` 非空   → FAIL（带骨骼 = 绑定产物）
        **例外**：路径含 `生成源（` 的件是 Tripo 出厂直出（自带骨架+动作），属不可变输入，记 INFO
    F3  `.glb` 里 JOINTS_0 无 skin        → FAIL（结构坏件，同 glb_gate 口径）
    I1  `.obj` / 无骨 `.glb` / `.fbx`      → 只统计（生成源，允许）

用法：
    python assets_purity_gate.py [root] [--json out.json] [--quiet]
退码：有 FAIL → 1，否则 0。
"""
import argparse, json, os, struct, sys

SKIP_DIRS = {".git", "node_modules", "upstream", "__pycache__"}


def read_glb_json(path):
    with open(path, "rb") as f:
        magic, ver, total = struct.unpack("<III", f.read(12))
        if magic != 0x46546C67:
            return None
        clen, ctype = struct.unpack("<II", f.read(8))
        if ctype != 0x4E4F534A:
            return None
        return json.loads(f.read(clen).decode("utf-8"))


def scan(root):
    fails, stats = [], {"obj": 0, "glb": 0, "glb_no_skin": 0, "fbx": 0, "blend": 0}
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if d not in SKIP_DIRS]
        for fn in fns:
            p = os.path.join(dp, fn)
            rel = os.path.relpath(p, root)
            low = fn.lower()
            if low.endswith(".blend"):
                stats["blend"] += 1
                fails.append({"rule": "F1", "file": rel, "why": ".blend 不得进资源区"})
            elif low.endswith(".obj"):
                stats["obj"] += 1
            elif low.endswith(".fbx"):
                stats["fbx"] += 1
            elif low.endswith(".glb"):
                stats["glb"] += 1
                g = None
                try:
                    g = read_glb_json(p)
                except Exception as e:                       # 坏容器本身就是问题
                    fails.append({"rule": "F3", "file": rel, "why": f"GLB 解析失败: {e}"})
                    continue
                if g is None:
                    fails.append({"rule": "F3", "file": rel, "why": "非 GLB 容器"})
                    continue
                joints = sum(len(s.get("joints", [])) for s in g.get("skins", []))
                if joints and "生成源（" in rel:
                    stats.setdefault("source_with_rig", 0)
                    stats["source_with_rig"] = stats.get("source_with_rig", 0) + 1
                elif joints:
                    fails.append({"rule": "F2", "file": rel,
                                  "why": f"带骨骼（skins={len(g.get('skins', []))}, joints={joints}）"})
                else:
                    for m in g.get("meshes", []):
                        for pr in m.get("primitives", []):
                            if "JOINTS_0" in pr.get("attributes", {}):
                                fails.append({"rule": "F3", "file": rel,
                                              "why": "有 JOINTS_0 却无 skin"})
                                break
                    stats["glb_no_skin"] += 1
    return fails, stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root", nargs="?", default=os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "rigcheck-assets"))
    ap.add_argument("--json")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    fails, stats = scan(a.root)
    out = {"root": a.root, "stats": stats, "fails": fails, "ok": not fails}
    if a.json:
        json.dump(out, open(a.json, "w"), ensure_ascii=False, indent=1)
    if not a.quiet:
        print(f"资源区纯度闸 {a.root}")
        print(f"  obj {stats['obj']} | glb {stats['glb']}（无骨 {stats['glb_no_skin']}）| "
              f"fbx {stats['fbx']} | blend {stats['blend']}")
        for f in fails[:20]:
            print(f"  FAIL [{f['rule']}] {f['file']} — {f['why']}")
        if len(fails) > 20:
            print(f"  … 另有 {len(fails)-20} 条")
        print("  结论:", "FAIL" if fails else "OK")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
