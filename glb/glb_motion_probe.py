"""glb 动作/蒙皮探针（§二十.160）：只读 JSON chunk，不起 Blender。

为什么必须查：带真动画曲线的文件不得进入 rest/权重统计（ADR §二十.150 红线）。
fbx 已经数过 FbxAnimStack；glb 侧一直没有对应判据，只靠文件名里的"_带动作"猜。

判据：
  animations[]  数组长度 = 动作条数；channels 数 = 实际曲线量级
  skins[]       数组长度 > 0 ⇒ 自带绑定，导入即带骨架，不能当 rest 源
  nodes[]       总数（参考）

用法: python3 glb_motion_probe.py <filelist.txt|glob> [--json out.json]
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import sys, os, json, struct
from rigcheck_util import write_json  # noqa: E402  （读数落盘唯一写法：tmp+fsync+replace）

A = sys.argv[1:]
src = A[0]
jout = A[A.index("--json") + 1] if "--json" in A else None

if os.path.isfile(src):
    paths = [l.strip() for l in open(src, encoding="utf-8") if l.strip()]
else:
    import glob
    paths = sorted(glob.glob(src, recursive=True))


def read_json_chunk(path):
    with open(path, "rb") as f:
        magic, ver, total = struct.unpack("<4sII", f.read(12))
        if magic != b"glTF":
            raise ValueError("not glb")
        off = 12
        while off < total:
            ln, ct = struct.unpack("<II", f.read(8))
            data = f.read(ln)
            if ct == 0x4E4F534A:  # 'JSON'
                return json.loads(data.decode("utf-8"))
            off += 8 + ln
    raise ValueError("no json chunk")


rows = []
print("%-46s %6s %5s %6s %5s  %s" % ("file", "verts", "anims", "chans", "skins", "names"))
for p in paths:
    try:
        j = read_json_chunk(p)
        an = j.get("animations") or []
        chans = sum(len(a.get("channels") or []) for a in an)
        skins = j.get("skins") or []
        nodes = j.get("nodes") or []
        meshes = j.get("meshes") or []
        nvert = 0
        for m in meshes:
            for pr in m.get("primitives", []):
                acc = (j.get("accessors") or [])[pr["attributes"]["POSITION"]]
                nvert += acc.get("count", 0)
        names = [a.get("name") or "?" for a in an]
        rows.append(dict(file=p, verts=nvert, anims=len(an), channels=chans,
                         skins=len(skins), nodes=len(nodes), names=names))
        print("%-46s %6d %5d %6d %5d  %s" % (
            os.path.basename(p)[-46:], nvert, len(an), chans, len(skins),
            ("," .join(names)[:40] + ("" if len(",".join(names)) <= 40 else "…")) if names else "-"))
    except Exception as e:
        rows.append(dict(file=p, error="%s: %s" % (type(e).__name__, str(e)[:60])))
        print("%-46s ERROR %s" % (os.path.basename(p)[-46:], str(e)[:40]))

moved = [r for r in rows if r.get("anims", 0) > 0]
print("\nPROBE glb=%d 带动作=%d 带蒙皮=%d" % (
    len(rows), len(moved), len([r for r in rows if r.get("skins", 0) > 0])))
for r in moved:
    print("  MOVED %-40s anims=%d chans=%d names=%s" % (
        os.path.basename(r["file"])[-40:], r["anims"], r["channels"], ",".join(r["names"])[:50]))

if jout:
    write_json(jout, rows, indent=1)
    print("PROBE json " + jout)
