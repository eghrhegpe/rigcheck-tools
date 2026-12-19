# -*- coding: utf-8 -*-
"""test_sha256_of.py — 分块 sha 与整读等价（含空文件、1MB 边界、块大小无关）

为什么要有：`sha256_of` 从"整块读内存"改成分块后，成了全仓指纹（blend/glb/读数
归属）的唯一实现。1MB 分块恰好切在边界上时会不会少读/多读一个字节，只有拿
`hashlib` 整块算一遍对照才看得出来；块大小以后被人调小/调大也不该改变结果。
"""
import hashlib
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from paths_hash import bytes_digest, file_digest, md5_of, sha1_of, sha16_file, sha256_file, text_digest  # noqa: E402
from rigcheck_util import sha256_of  # noqa: E402

FAILS = []


def check(name, got, want):
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


def ref(data):
    return hashlib.sha256(data).hexdigest()


tmp = Path(tempfile.mkdtemp(prefix="sha_"))


def write(name, data):
    p = tmp / name
    p.write_bytes(data)
    return p


try:
    # 空文件：流式更新 0 次也必须是空串 digest，不能返回 None
    p = write("empty.bin", b"")
    check("空文件", sha256_of(p), ref(b""))

    # 1MB 边界：恰好一块、一块多 1 字节
    one_mb = b"\xab" * (1 << 20)
    check("恰好 1MB", sha256_of(write("mb.bin", one_mb)), ref(one_mb))
    one_mb1 = one_mb + b"\x01"
    check("1MB+1", sha256_of(write("mb1.bin", one_mb1)), ref(one_mb1))

    # 块大小无关：同一份小文件，1/7/4096/1MB 四种块都等于整读
    data = bytes((i * 37) % 256 for i in range(10241))
    p = write("mix.bin", data)
    for cs in (1, 7, 4096, 1 << 20):
        check("chunk=%d" % cs, sha256_of(p, chunk_size=cs), ref(data))

    # full=True 与 full=False 数值一致；short 截断
    check("full=True 等价", sha256_of(p, full=True), ref(data))
    check("short=12", sha256_of(p, short=12), ref(data)[:12])

    # 缺件返回 None（调用方据此降级）
    check("缺件 None", sha256_of(tmp / "nope.bin"), None)
    check("sha16_file", sha16_file(p), ref(data)[:16])
    check("sha256_file", sha256_file(p), ref(data))
    check("sha256_file chunk=7", sha256_file(p, chunk_size=7), ref(data))
    check("file_digest md5", file_digest(p, "md5", short=10), hashlib.md5(data).hexdigest()[:10])
    check("md5_of", md5_of(p, short=10), hashlib.md5(data).hexdigest()[:10])
    check("sha1_of", sha1_of(p, short=12), hashlib.sha1(data).hexdigest()[:12])
    check("bytes_digest", bytes_digest(data), ref(data))
    check("bytes_digest md5 short", bytes_digest(data, "md5", short=10), hashlib.md5(data).hexdigest()[:10])
    check("bytes_digest sha1 short", bytes_digest(bytearray(data), "sha1", short=12), hashlib.sha1(data).hexdigest()[:12])
    check("text_digest utf8", text_digest("中文-abc"), ref("中文-abc".encode("utf-8")))
    check("text_digest short/errors", text_digest("a\udcffb", "sha1", short=12, errors="replace"),
          hashlib.sha1("a\udcffb".encode("utf-8", "replace")).hexdigest()[:12])
    check("md5_of 缺件 None", md5_of(tmp / "nope.bin"), None)
    check("sha1_of 缺件 None", sha1_of(tmp / "nope.bin"), None)
    try:
        file_digest(tmp / "nope.bin")
        check("file_digest 缺件抛错", "no raise", "FileNotFoundError")
    except FileNotFoundError:
        check("file_digest 缺件抛错", "raise", "raise")
    try:
        sha16_file(tmp / "nope.bin")
        check("sha16_file 缺件抛错", "no raise", "FileNotFoundError")
    except FileNotFoundError:
        check("sha16_file 缺件抛错", "raise", "raise")
    try:
        sha256_file(tmp / "nope.bin")
        check("sha256_file 缺件抛错", "no raise", "FileNotFoundError")
    except FileNotFoundError:
        check("sha256_file 缺件抛错", "raise", "raise")
finally:
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)

if FAILS:
    print("FAIL %d 项：" % len(FAILS))
    for f in FAILS:
        print("  -", f)
    sys.exit(1)
print("OK 全部项（sha256/sha1/md5 分块/整读等价 + 边界）")
