"""原子写的三条性质（2026-12-11，census §十七 校准后补的回归钉）。

别再指望「用 os.replace 就等于安全」，这里把三件事分开验：
  ① **读侧看不到半截**：并发写同一个路径时，读到的每一版都必须是完整 JSON；
  ② **不留临时件**：写完目录里只剩目标件（`.tmp.<pid>.<uuid>` 必须被清掉）；
  ③ **行尾保真**：`newline=""` 时 CRLF 原样落盘（manifest 靠这个）。

掉电持久（fsync 之后的第 ④ 条）本机验不了——那需要真断电，这里只验「代码确实调了
flush + fsync」，用打桩计数，避免以后有人图快把它删掉。

用法: python3 tests/test_atomic_write.py
"""
import json
import os
import sys
import tempfile
import threading
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import rigcheck_util as U

fails = []


def check(cond, msg):
    if not cond:
        fails.append(msg)


# ① 并发写：读到的每一版都完整
with tempfile.TemporaryDirectory() as td:
    dst = os.path.join(td, "a.json")
    stop = threading.Event()
    bad = []

    def reader():
        while not stop.is_set():
            try:
                with open(dst, encoding="utf-8") as f:
                    json.load(f)
            except FileNotFoundError:
                pass
            except ValueError as e:
                bad.append(str(e))

    th = threading.Thread(target=reader)
    th.start()
    for i in range(120):
        U.write_json(dst, {"i": i, "pad": "x" * 3000})
    stop.set()
    th.join(timeout=5)
    check(not bad, "并发读到了半截 JSON：%r" % (bad[:2],))

    # ② 不留临时件
    leftovers = [n for n in os.listdir(td) if ".tmp." in n]
    check(not leftovers, "临时件没清干净：%r" % (leftovers,))

# ③ 行尾保真
with tempfile.TemporaryDirectory() as td:
    dst = os.path.join(td, "crlf.txt")
    U.atomic_write_text(dst, "a\r\nb\r\n", newline="")
    raw = Path(dst).read_bytes()
    check(raw == b"a\r\nb\r\n", "newline='' 没保住 CRLF：%r" % (raw,))

# ④ 确实调了 fsync（打桩计数；掉电行为本身验不了，但"有没有调"能验）
calls = []
real_fsync = os.fsync


def counting_fsync(fd):
    calls.append(fd)
    return real_fsync(fd)


os.fsync = counting_fsync
try:
    with tempfile.TemporaryDirectory() as td:
        U.write_json(os.path.join(td, "x.json"), {"k": 1})
        U.atomic_write_text(os.path.join(td, "x.txt"), "hi\n")
finally:
    os.fsync = real_fsync
check(len(calls) >= 2, "write_json / atomic_write_text 没有调 os.fsync（calls=%d）" % len(calls))

# ⑤ 二进制原子写：字节原样（不走文本翻译）+ 不留临时件
with tempfile.TemporaryDirectory() as td:
    dst = os.path.join(td, "b.bin")
    payload = b"\x00\r\n\xff\xfe"
    U.atomic_write_bytes(dst, payload)
    check(Path(dst).read_bytes() == payload, "atomic_write_bytes 字节没原样落盘")
    check(not [n for n in os.listdir(td) if ".tmp." in n], "atomic_write_bytes 留了临时件")

print("tests/test_atomic_write.py: %s" % ("FAIL %d" % len(fails) if fails else "OK"))
for f in fails:
    print("  - " + f)
raise SystemExit(1 if fails else 0)
