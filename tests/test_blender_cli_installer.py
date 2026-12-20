"""原生 Blender 缓存：冷取、热校验、损坏拒绝，使用无网络夹具。"""
import hashlib
import io
import os
import platform
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from proc_io import run_capture


@unittest.skipUnless(sys.platform == "linux" and platform.machine() == "x86_64",
                     "Blender 安装器只支持 Linux x86_64")
class TestBlenderArchive(unittest.TestCase):
    def test_cold_warm_and_corrupt_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            top = "blender-5.2.5-linux-x64"
            source = root / "fixture.tar.xz"
            with tarfile.open(source, "w:xz") as arc:
                exe = tarfile.TarInfo(top+"/blender")  # noqa: B2  tar 归档成员路径夹具，不是安装位
                data = b"#!/bin/sh\nexit 0\n"
                exe.size, exe.mode = len(data), 0o755
                arc.addfile(exe, io.BytesIO(data))
            lock = root / "runtime.lock"
            lock.write_text(f"5.2.5 {hashlib.sha256(source.read_bytes()).hexdigest()}\n")
            fake = root / "curl"
            fake.write_text('''#!/bin/sh
set -eu
while [ "$1" != --output ]; do shift; done
case "$3" in
  https://download.blender.org/release/Blender5.2/blender-5.2.5-linux-x64.tar.xz) ;;
  *) exit 10 ;;
esac
printf '.\\n' >> "$FETCHES"
cp -- "$SOURCE" "$2"
''')
            fake.chmod(0o755)
            calls = root / "calls.txt"
            cache = root / "cache"
            work = root / "work"
            env = {**os.environ, "PATH": f"{root}{os.pathsep}{os.environ['PATH']}",
                   "SOURCE": str(source), "FETCHES": str(calls)}
            argv = ["bash", str(ROOT / "infrastructure/ci/install_blender_cli.sh"),
                    str(lock), str(cache), str(work)]
            for message in ("verified official download", "verified cache hit"):
                p = run_capture(argv, env=env, timeout=30)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertIn(message, p.stderr)
                self.assertTrue(os.access(Path(p.stdout.strip()), os.X_OK))
                self.assertEqual(calls.read_text().splitlines(), ["."])
            (cache / f"{top}.tar.xz").write_bytes(b"altered")
            stage_names = sorted(work.iterdir())
            p = run_capture(argv, env=env, timeout=30)
            self.assertNotEqual(p.returncode, 0)
            self.assertIn("cache SHA256 mismatch", p.stderr)
            self.assertEqual(p.stdout, "")
            self.assertEqual(sorted(work.iterdir()), stage_names)
            self.assertEqual(calls.read_text().splitlines(), ["."])


if __name__ == "__main__":
    unittest.main()
