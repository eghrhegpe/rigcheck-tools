# -*- coding: utf-8 -*-
"""deliver_shots.py — 交付复检「现状图」：给 deliver 留一张能被审计的图

    （由 run.py deliver --shots auto 调，不单独作为入口）

为什么：图与数分工——metrics 回答「差多少毫米」，视差/现状图回答「谁在前、哪一层」。
此前图只在人记得跑 `run.py shots` 时存在，交付那一刻没有留痕，下一轮盘点又退回
「只有数字、没有图」。

三条硬要求（照 --g1gate auto / --defects auto 同款）：
1. **不拦交付**：渲染失败只落 `error.log` + 打印，返回 ok=False，退出码仍由闸门决定；
2. **不吃生产台账**：`shot.py` 的 record_hit 会往生产台账追行，
   这里用 `RIGCHECK_SPEC_HITS` 指向临时文件，渲完即弃——2026-12-09 已经踩过
   「未隔离账本多出一条指向已删目录的 bare 行」；
3. **可审计**：产物目录、contact 的 sha256、源 glb 的 sha256、epoch 全写进
   `<outdir>/deliver_shots.json`，manifest 再把它冻结成 `checks.shots`；没有它，
   这张图就是无血缘图，view_signature 无从认领。
"""
from __future__ import annotations

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from proc_io import write_json, run_capture, py_argv  # noqa: E402
from paths_hash import sha256_file as _sha256_file, REPO_ROOT, TOOL_REPO_ROOT  # noqa: E402  文件摘要唯一实现

REPO = TOOL_REPO_ROOT   # 工具仓根（_rigcheck）
ROOT = REPO_ROOT                              # 资产库根
OUT_NAME = "交付现状"


def _epoch() -> str:
    """与截图栈同一个 epoch：manifest 里两边不同代就没法并读。"""
    try:
        from core import shot_root as S
        return getattr(S, "CURRENT_EPOCH", "") or ""
    except Exception:
        return ""


def outdir_for(asset_json: Path, sub: str = OUT_NAME) -> Path:
    """交付件目录下 `体检图/<sub>/`：跟件走，不跟工作区走（换机也不丢）。"""
    return Path(asset_json).resolve().parent / "体检图" / sub


def _persist(row: dict, outdir: Path) -> dict:
    """无论成败都落 deliver_shots.json：失败时它本身就是「这轮没留图」的证据。"""
    outdir.mkdir(parents=True, exist_ok=True)
    write_json(outdir / "deliver_shots.json", row, indent=1)
    return row


def render(glb: Path, outdir: Path, size: int = 512, front_axis: str = "",
           timeout: int = 900) -> dict:
    """跑一次四视图（legacy shot_turnaround，产 contact_sheet + pose_sidecar）。

    → {"ok", "rc", "dir", "contact", "contact_sha256", "sidecar", "views", "elapsed_s", ...}
    失败也返回 dict（ok=False + 最后 400 字 stderr），让调用方只负责打印与落 error.log。
    """
    glb = Path(glb)
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    t0 = datetime.now()
    err_log = outdir / "deliver_shots_error.log"
    row = {"ok": False, "rc": None, "dir": str(outdir), "size": int(size),
           "source": str(glb), "front_axis": front_axis, "epoch": _epoch(),
           "taken_at": t0.isoformat(timespec="seconds")}
    if not glb.exists():
        row["error"] = f"找不到 {glb}"
        return _persist(row, outdir)
    row["source_sha256"] = _sha256_file(glb)
    # 临时账本：渲完即弃，生产台账一行都不加（文件名故意不带台账名，A1 唯一入口不吃旁路）
    with tempfile.NamedTemporaryFile(prefix="deliver_shots_hits_", suffix=".jsonl",
                                     delete=False) as tf:
        ledger = tf.name
    env = dict(os.environ, RIGCHECK_SPEC_HITS=ledger)
    argv = py_argv(REPO / "run.py", "shots", "--glb", glb, "--size", int(size), "--outdir", outdir)
    if front_axis:
        argv.append(f"--front-axis={front_axis}")
    try:
        p = run_capture(argv, errors="replace", env=env, timeout=timeout)
        out, err = p.stdout or "", p.stderr or ""
        row["rc"] = p.returncode
    except subprocess.TimeoutExpired:
        row.update(rc=-1, error=f"渲染超时（{timeout}s）")
        return _persist(row, outdir)
    except OSError as e:
        row["error"] = f"{type(e).__name__}: {e}"
        return _persist(row, outdir)
    finally:
        try:
            os.unlink(ledger)
        except OSError:
            pass
    ends = [ln for ln in out.splitlines() if ln.startswith(("SPEC_HIT", "SPEC_BARE", "POSE_MODE", "FRONT"))]
    if ends:
        row["notes"] = ends[-4:]
    contact = outdir / "contact_sheet.png"
    row["contact"] = str(contact)
    row["sidecar"] = (outdir / "pose_sidecar.json").exists()
    # palette_panel.png 是配色标尺，不是视角：只数方向图，别把「5 张」当成「五视图」
    _DIR = ("front", "back", "left", "right", "side", "q34")
    row["views"] = sorted(p.name for p in outdir.glob("*.png")
                         if p.name != "contact_sheet.png"
                         and any(p.stem.endswith("_" + d) for d in _DIR))
    if contact.exists():
        row["contact_sha256"] = _sha256_file(contact)
    row["elapsed_s"] = round((datetime.now() - t0).total_seconds(), 1)
    row["ok"] = p.returncode == 0 and contact.exists()
    if not row["ok"]:
        row["error"] = f"rc={p.returncode}，contact_sheet.png {'缺失' if not contact.exists() else '在'}"
        err_log.write_text(f"# deliver_shots 失败\n# glb: {glb}\n# argv: {argv}\n"
                           f"# rc: {p.returncode}\n\n## stdout（末 1200 字）\n{out[-1200:]}\n"
                           f"\n## stderr（末 1200 字）\n{err[-1200:]}\n", encoding="utf-8")
        row["error_log"] = str(err_log)
    elif err_log.exists():
        err_log.unlink()        # 上一轮的失败日志已过时，别让旧坑冒充新坑
    return _persist(row, outdir)


def block(row: dict) -> dict:
    """deliver_shots.json → manifest checks.shots（只留判据/血缘字段，不留时间戳噪声）。"""
    return {
        "ok": bool(row.get("ok")),
        "dir": row.get("dir"),
        "contact": os.path.basename(str(row.get("contact") or "")) or None,
        "contact_sha256": row.get("contact_sha256"),
        "source_sha256": row.get("source_sha256"),
        "epoch": row.get("epoch"),
        "size": row.get("size"),
        "sidecar": bool(row.get("sidecar")),
        "views": len(row.get("views") or []),
        "taken_at": row.get("taken_at"),
    }
