"""test_atomic_stress.py — 对 write_json 的「原子」承诺做压力攻击（2026-12-12）。

规则 27 声称：`write_json` 走 tmp + fsync + rename，读者永远看不到半截 JSON。
本文件不信任这句文档，用三种手段打：

1. 并发写：8 个进程 × 200 次写同一路径，另一进程持续读，任何一次读到半个 JSON 即失败；
2. 杀进程：子进程写 8MB payload 时被 SIGKILL，目标文件必须仍是**上一次完整内容**；
3. 多线程唯一 tmp：同进程 8 线程并发写（ThreadingHTTPServer 场景），不得互相抢临时文件。
"""
from __future__ import annotations

import json
import multiprocessing as mp
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from rigcheck_util import write_json, read_json


def _writer(path: str, n: int, tag: int):
    for i in range(n):
        write_json(path, {"tag": tag, "i": i, "pad": "x" * 500})


class AtomicStress(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.dir = Path(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def test_concurrent_writers_never_expose_half_json(self):
        target = str(self.dir / "hot.json")
        write_json(target, {"init": True})
        procs = [mp.Process(target=_writer, args=(target, 120, k)) for k in range(8)]
        for p in procs:
            p.start()
        bad = []
        deadline = time.time() + 20
        reads = 0
        while time.time() < deadline and any(p.is_alive() for p in procs):
            try:
                with open(target, "rb") as f:
                    raw = f.read()
                if raw:
                    json.loads(raw.decode("utf-8"))
                    reads += 1
            except Exception as e:                       # 半个 JSON / 解码失败都算暴露
                bad.append(repr(e))
            if bad:
                break
        for p in procs:
            p.join()
        self.assertEqual(bad, [], f"并发读暴露了半截文件：{bad[:3]}")
        self.assertGreater(reads, 50, "读取次数太少，测试没跑起来")

    def test_sigkill_keeps_previous_content(self):
        target = self.dir / "victim.json"
        write_json(target, {"generation": 1})
        before = target.read_text(encoding="utf-8")

        code = (
            "import sys; sys.path.insert(0, %r)\n"
            "from rigcheck_util import write_json\n"
            "write_json(%r, {'generation': 2, 'pad': 'y' * 8_000_000})\n"
        ) % (str(HERE), str(target))
        p = subprocess.Popen([sys.executable, "-c", code])
        # 等临时文件出现（说明已开始写大 payload），再杀
        deadline = time.time() + 10
        while time.time() < deadline:
            if any(target.parent.glob(target.name + ".tmp.*")):
                break
            time.sleep(0.01)
        p.send_signal(signal.SIGKILL)
        p.wait()

        after = target.read_text(encoding="utf-8")
        self.assertEqual(after, before, "SIGKILL 之后目标文件被改了 —— rename 不是原子的？")
        self.assertEqual(json.loads(after), {"generation": 1})

    def test_thread_level_tmp_isolation(self):
        target = self.dir / "threads.json"
        errs = []

        def run(tag):
            try:
                for i in range(60):
                    write_json(target, {"tag": tag, "i": i})
            except Exception as e:
                errs.append(repr(e))

        ts = [threading.Thread(target=run, args=(k,)) for k in range(8)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(errs, [])
        read_json(target)                                  # 最终必须仍是合法 JSON
        leftovers = list(self.dir.glob("threads.json.tmp.*"))
        self.assertEqual(leftovers, [], f"残留临时文件：{leftovers}")


if __name__ == "__main__":
    unittest.main()
