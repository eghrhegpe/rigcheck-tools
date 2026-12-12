"""uv_iris_px.py — 量「眼睛在贴图里到底占多少像素」：用虹膜绿做掩膜，统计连通块面积。

用法: python -I eye_px.py <obj> <basecolor图> --out out.json
输出: 每个绿连通块的 bbox/面积（像素），以及合计。
动机: 脸糊不糊容易看，眼睛糊不糊要看「虹膜在图集里只有多少像素」。
"""


import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import os, sys
import sys, os, json, hashlib
import numpy as np
from PIL import Image
import os, sys
from rigcheck_util import write_json  # noqa: E402  （读数落盘唯一写法：tmp+fsync+replace）
from riglib import sha256_file

argv = sys.argv[1:]
obj = argv[0]; tex = argv[1]
out = argv[argv.index("--out") + 1]


def sha16(p):
    return sha256_file(p, 16)   # 唯一实现：riglib.sha256_file


im = Image.open(tex).convert("RGB")
a = np.asarray(im).astype(np.int16)
H, W, _ = a.shape
r, g, b = a[..., 0], a[..., 1], a[..., 2]
mode = argv[argv.index("--mask") + 1] if "--mask" in argv else "green"
if mode == "green":
    mask = (g > r + 18) & (g > b + 18) & (g > 40)   # 虹膜绿：绿明显高于红蓝
elif mode == "blue":
    mask = (b > r + 18) & (b > g + 8) & (b > 40)
elif mode == "chroma":
    # 高饱和、非肤色（去掉橙红肤色与金发低饱和区）→ 蓝/绿/紫虹膜候选
    mx = a.max(axis=2); mn = a.min(axis=2)
    sat = (mx - mn) / np.maximum(mx, 1)
    mask = (sat > 0.22) & (r < g + 40) & (g > 40)
else:
    raise SystemExit("unknown mask mode")
mask = mask.astype(np.uint8)

# 连通块（4 邻域 BFS，纯 numpy/python）
lab = np.zeros_like(mask, dtype=np.int32)
comps = []
for y in range(H):
    row = mask[y]
    idx = np.nonzero(row)[0]
    for x in idx:
        if lab[y, x]:
            continue
        stack = [(y, x)]
        lab[y, x] = 1
        n = 0
        x0 = x1 = x; y0 = y1 = y
        while stack:
            cy, cx = stack.pop()
            n += 1
            x0 = min(x0, cx); x1 = max(x1, cx)
            y0 = min(y0, cy); y1 = max(y1, cy)
            for ny, nx in ((cy-1, cx), (cy+1, cx), (cy, cx-1), (cy, cx+1)):
                if 0 <= ny < H and 0 <= nx < W and mask[ny, nx] and not lab[ny, nx]:
                    lab[ny, nx] = 1
                    stack.append((ny, nx))
        comps.append({"px": n, "bbox": [int(x0), int(y0), int(x1), int(y1)],
                      "w": int(x1 - x0 + 1), "h": int(y1 - y0 + 1)})

comps.sort(key=lambda c: -c["px"])
big = [c for c in comps if c["px"] >= 8]
res = {"tool": "eye_px.py", "rev": 2,
       "src_sha": sha16(obj), "tex_sha": sha16(tex),
       "tex": os.path.basename(tex), "tex_size": [W, H], "mask_mode": mode,
       "green_total_px": int(mask.sum()),
       "n_green_components": len(comps),
       "components_ge8px": big,
       "note": "连通块 = 虹膜候选（mask 依 --mask 模式）；一个连通块可能含双眼或多张脸（Tripo 会在图集里画多张脸）"}
write_json(out, res, indent=1)
print(json.dumps({k: v for k, v in res.items() if k != "components_ge8px"}, ensure_ascii=False))
for c in big[:12]:
    print(c)
