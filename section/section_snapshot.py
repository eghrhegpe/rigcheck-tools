# -*- coding: utf-8 -*-
"""section_snapshot.py — 切面出图的现状快照（改口径前先钉一张基线）

    blender -b x.blend --python section_snapshot.py -- \
        --part body --bone DEF-spine.002 --deg 70 --out D --tag base [--px 560]

输出 `<out>/snap_<tag>.png` 与 `<out>/snap_<tag>.json`：
- mean / p10 / p90：整图亮度分位（换引擎或换底，这三个会先变）；
- red_frac：切面封口（红）占比，切丢了或封口没补上会掉；
- ink_frac：与四角底色差异 > 2% 的像素占比（主体有没有铺满画幅）；
- sig：量化像素的 sha1（同一 blend 同参数两次跑应当一致）。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import write_json  # noqa: E402
from paths_hash import bytes_digest  # noqa: E402  摘要唯一实现
import json
import sys
from pathlib import Path

import bpy
import numpy as np

import section_compare as sc  # noqa: E402
from rigcheck_util import parse_kv_argv  # noqa: E402


def stats(png):
    img = bpy.data.images.load(str(png), check_existing=False)
    w, h = img.size
    buf = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(buf)
    a = buf.reshape(h, w, 4)[:, :, :3]
    q = (a * 255).round().astype(np.uint8)
    bg = np.median(np.stack([q[0, 0], q[0, -1], q[-1, 0], q[-1, -1]]), axis=0)
    ink = (np.abs(q.astype(np.int16) - bg.astype(np.int16)).max(axis=2) > 5)
    red = (q[:, :, 0] > 140) & (q[:, :, 1] < 100) & (q[:, :, 2] < 100)
    bpy.data.images.remove(img)
    return {"px": [w, h], "bg": bg.tolist(),
            "mean": round(float(a.mean()), 4),
            "p10": round(float(np.percentile(a, 10)), 4),
            "p90": round(float(np.percentile(a, 90)), 4),
            "red_frac": round(float(red.mean()), 4),
            "ink_frac": round(float(ink.mean()), 4),
            "sig": bytes_digest(q.tobytes(), "sha1", short=16)}


def main():
    o = parse_kv_argv()
    part, bone = str(o.get("part", "body")), str(o.get("bone", ""))
    deg, out = float(o.get("deg", 0.0)), Path(str(o.get("out", "")))
    tag = str(o.get("tag", "snap"))
    px = int(o.get("px", 560))
    if not str(out):
        print("需要 --out", file=sys.stderr)
        return 2
    out.mkdir(parents=True, exist_ok=True)
    from core import pose_sweep as ps
    from core import pose_state
    arm = sc._main_armature()
    png = out / ("snap_%s.png" % tag)
    if arm is not None:
        with pose_state.preserve_rotation_modes(arm, clear=ps._clear, flush=ps._flush):
            z, n_hot = sc.hottest_z(part, bone, deg)
            if z is None:
                print("SNAPSHOT 找不到 %s/%s" % (part, bone), file=sys.stderr)
                return 2
            sc.render_slice(part, z, str(png), px=px, scale=float(o.get("scale", 0.34)),
                            hot=("nohot" not in o))
    else:
        z, n_hot = sc.hottest_z(part, bone, deg)
        if z is None:
            print("SNAPSHOT 找不到 %s/%s" % (part, bone), file=sys.stderr)
            return 2
        sc.render_slice(part, z, str(png), px=px, scale=float(o.get("scale", 0.34)),
                        hot=("nohot" not in o))
    d = stats(png)
    d.update({"part": part, "bone": bone, "deg": deg, "z": round(z, 4), "hot_edges": n_hot})
    js = out / ("snap_%s.json" % tag)
    write_json(js, d, indent=2)
    print("SNAPSHOT %s %s %+.0f° z=%.3f -> %s" % (tag, part, deg, z, js))
    print(json.dumps(d, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
