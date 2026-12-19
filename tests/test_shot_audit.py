# -*- coding: utf-8 -*-
"""test_shot_audit.py — 出图清单体检与两轮比对（系统 python 直接跑，不开 Blender）

钉住四件：
  覆盖：png 无清单条目 = 硬错；清单 sha 与盘不符 = 硬错（图被改过）；
  比对：清单与盘都不动 → same；
  **stale**：图被改过但清单没更新 → 不许报 same（2026-12-07 实测：两边清单里的 pix
  还是同一个旧值，旧实现因此说「没变」）；
  changed_geometry：blend/机位/姿势都同、清单也同步更新了、画面确实变了 → 才归这一类。
"""
import hashlib
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from shot import shot_audit as A

FAIL, N = [], [0]


def sha_of(p):
    """测试自带：sha256 前 16 位（shot_audit.sha_of 薄封装已收，改由 paths_hash.file_digest 直算）。"""
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()[:16]


def ok(name, cond, extra=""):
    N[0] += 1
    if not cond:
        FAIL.append(f"{name}{('：' + extra) if extra else ''}")


def mk_shot(dir_path, name, data, pix, cam_z=1.0, blend_sha="b1", view="front"):
    dir_path.mkdir(parents=True, exist_ok=True)
    fp = dir_path / name
    fp.write_bytes(data)
    return {"file": name, "sha": sha_of(fp), "pix": pix,
            "view": view, "pose": "as-saved",
            "blend": {"path": str(BLEND), "sha": blend_sha},
            "cam": {"ortho_scale": 1.0, "loc": [0.0, 0.0, cam_z], "rot": [0.0, 0.0, 0.0]}}


with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    BLEND = td / "x.blend"
    BLEND.write_bytes(b"blend-v1")

    # 1) 合规目录：0 硬错
    d1 = td / "ok"
    e = mk_shot(d1, "a_front.png", b"PNG-1", "p1")
    (d1 / "manifest.json").write_text(json.dumps({"entries": [e]}), encoding="utf-8")
    r = A.audit(d1)
    ok("clean audit no errors", r["errors"] == [], r["errors"])

    # 2) png 无清单条目 = 硬错
    (d1 / "b_side.png").write_bytes(b"PNG-2")
    r = A.audit(d1)
    ok("missing entry is error", any("无清单条目" in x for x in r["errors"]), r["errors"])

    # 3) 清单 sha 与盘不符 = 硬错
    (d1 / "b_side.png").unlink()
    (d1 / "a_front.png").write_bytes(b"PNG-TAMPER")
    r = A.audit(d1)
    ok("sha mismatch is error", any("指纹不符" in x for x in r["errors"]), r["errors"])
    (d1 / "a_front.png").write_bytes(b"PNG-1")     # 还原

    # 4) 两目录都不动 → same
    d0 = td / "old"
    d2 = td / "new"
    e0 = mk_shot(d0, "a_front.png", b"PNG-1", "p1")
    e2 = mk_shot(d2, "a_front.png", b"PNG-1", "p1")
    (d0 / "manifest.json").write_text(json.dumps({"entries": [e0]}), encoding="utf-8")
    (d2 / "manifest.json").write_text(json.dumps({"entries": [e2]}), encoding="utf-8")
    c = A.compare(d0, d2)
    ok("unchanged -> same", c["same"] == ["a_front.png"] and c["stale"] == [], c)

    # 5) stale：图被改过、清单没更新（两边 pix 还是同一个旧值）
    (d2 / "a_front.png").write_bytes(b"PNG-EDITED")
    c = A.compare(d0, d2)
    ok("edited without restamp -> stale", c["stale"] == ["a_front.png"], c)
    ok("stale not counted as same", "a_front.png" not in c["same"], c["same"])

    # 6) changed_geometry：清单同步更新（sha/pix 都随盘），blend/机位不变
    e3 = mk_shot(d2, "a_front.png", b"PNG-1", "p3")     # 同一像素值写入，保证 sha 一致
    (d2 / "manifest.json").write_text(json.dumps({"entries": [e3]}), encoding="utf-8")
    c = A.compare(d0, d2)
    ok("restamped + new pix -> changed_geometry",
       c["changed_geometry"] == ["a_front.png"] and c["stale"] == [], c)

    # 7) 机位变了 → changed_camera（不是几何变化）
    e4 = mk_shot(d2, "a_front.png", b"PNG-1", "p3", cam_z=1.2)
    (d2 / "manifest.json").write_text(json.dumps({"entries": [e4]}), encoding="utf-8")
    c = A.compare(d0, d2)
    ok("cam changed -> changed_camera", c["changed_camera"] == ["a_front.png"], c)

    # 8) 派生图（拼图）有 derived_from、无机位 → 不报缺机位
    d3 = td / "derived"
    d3.mkdir();
    (d3 / "sheet.png").write_bytes(b"PNG-SHEET")
    ed = {"file": "sheet.png", "sha": sha_of(d3 / "sheet.png"), "pix": "p",
          "blend": None, "cam": None, "extra": {"derived_from": ["x.png"]}}
    (d3 / "manifest.json").write_text(json.dumps({"entries": [ed]}), encoding="utf-8")
    r = A.audit(d3)
    ok("derived sheet without cam is not warned",
       not any("缺机位" in x for x in r["warns"]), r["warns"])

for f in FAIL:
    print("FAIL " + f)
print("%d/%d" % (N[0] - len(FAIL), N[0]))
raise SystemExit(1 if FAIL else 0)
