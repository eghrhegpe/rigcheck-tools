"""weight_hist_probe.py — 逐顶点影响数直方图（纯 Python 直读 GLB，不开 Blender）

量「单骨硬挂 vs 软过渡」：每个顶点有 1/2/3/4 个非零权重（glTF 上限 4）。
「BDEF1 等价占比」= 单影响顶点占比，可直接和 PMX 的 BDEF1 比例对照（`docs/1085`）。

    python _rigcheck/weight_hist_probe.py x.glb [--json out.json]
    python _rigcheck/weight_hist_probe.py --scan "rigcheck-dist/**/*.glb" --json out.json

读法：
  single_pct 高 = 硬挂多（关节处没有过渡带）；
  top_w>=0.95 占比 = 连 2 影响里也有一根占绝对主导（等效单骨）；
  second_med = 有 2+ 影响时「第二权重」的中位（软过渡的宽度）。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rigcheck_util import exit_cli  # noqa: E402
import argparse
import json
import struct
import sys
from pathlib import Path

COMP = {5120: ("b", 1), 5121: ("B", 1), 5122: ("h", 2), 5123: ("H", 2), 5125: ("I", 4), 5126: ("f", 4)}
NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def read_glb(path):
    b = Path(path).read_bytes()
    magic, ver, length = struct.unpack("<III", b[:12])
    if magic != 0x46546C67:
        raise ValueError("not a GLB")
    off, js, bin_ = 12, None, b""
    while off < len(b):
        clen, ctype = struct.unpack("<II", b[off:off + 8])
        data = b[off + 8:off + 8 + clen]
        off += 8 + clen
        if ctype == 0x4E4F534A:
            js = json.loads(data.decode("utf-8"))
        elif ctype == 0x004E4942:
            bin_ = data
    return js, bin_


def accessor_bytes(js, bin_, idx):
    a = js["accessors"][idx]
    bv = js["bufferViews"][a["bufferView"]]
    fmt, size = COMP[a["componentType"]]
    n = NCOMP[a["type"]]
    stride = bv.get("byteStride") or size * n
    base = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
    out = []
    for i in range(a["count"]):
        o = base + i * stride
        vals = struct.unpack_from("<" + fmt * n, bin_, o)
        out.append(vals)
    return out, a


def norm_weights(vals, comp_type):
    if comp_type == 5126:
        return vals
    if comp_type == 5123:
        return tuple(v / 65535.0 for v in vals)
    if comp_type == 5121:
        return tuple(v / 255.0 for v in vals)
    return vals


def probe(path, eps=1e-4):
    js, bin_ = read_glb(path)
    hist = {0: 0, 1: 0, 2: 0, 3: 0, 4: 0}
    top_hi = 0
    second = []
    total = 0
    for mesh in js.get("meshes", []):
        for prim in mesh.get("primitives", []):
            attrs = prim.get("attributes", {})
            if "WEIGHTS_0" not in attrs:
                continue
            w, acc = accessor_bytes(js, bin_, attrs["WEIGHTS_0"])
            for row in w:
                vals = norm_weights(row, acc["componentType"])
                nz = sorted((v for v in vals if v > eps), reverse=True)
                n = len(nz)
                hist[min(n, 4)] += 1
                total += 1
                if nz and nz[0] >= 0.95:
                    top_hi += 1
                if n >= 2:
                    second.append(nz[1])
    second.sort()
    med = second[len(second) // 2] if second else None
    return {
        "glb": str(path), "verts": total, "hist": hist,
        "single_pct": round(100 * hist[1] / max(total, 1), 1),
        "two_plus_pct": round(100 * (total - hist[0] - hist[1]) / max(total, 1), 1),
        "top_w_ge_095_pct": round(100 * top_hi / max(total, 1), 1),
        "second_w_median": round(med, 3) if med is not None else None,
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("glb", nargs="?")
    ap.add_argument("--scan", help="glob 模式（相对仓库根或绝对）")
    ap.add_argument("--json", help="落盘路径")
    ap.add_argument("--out", help="同 --json（兼容旧习惯）")
    a = ap.parse_args(argv)
    out = a.json or a.out
    rows = []
    if a.scan:
        from glob import glob
        root = Path(__file__).resolve().parents[1]
        pat = a.scan if Path(a.scan).is_absolute() else str(root / a.scan)
        for p in sorted(glob(pat, recursive=True)):
            rows.append(probe(Path(p)))
    elif a.glb:
        rows.append(probe(a.glb))
    else:
        ap.error("need glb or --scan")
    for r in rows:
        print(json.dumps(r, ensure_ascii=False))
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(exit_cli(main))
