"""Inventory local PMX references or verify a portable subset by relative path."""
import argparse
import hashlib
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from pmx_peek import PmxError, parse


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inspect(item):
    root, path = item
    row = {"path": path.relative_to(root).as_posix()}
    try:
        model = parse(path, material_detail=True)
        stats = model["tex_stats"]
        row.update(sha256=digest(path), tris=model["tris"], islands=stats["uv_islands_total"],
                   materials=model["material_detail"], textures=stats["textures_used_unique"],
                   missing=len(stats["textures_missing"]), invalid=stats["material_texture_invalid"])
    except (PmxError, OSError, ValueError, RuntimeError, IndexError, KeyError, OverflowError) as error:
        row["error"] = type(error).__name__
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--scan", type=Path)
    mode.add_argument("--verify", type=Path)
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    if not root.is_dir():
        parser.error("reference root must be a directory")
    if args.scan:
        paths = sorted(path for path in root.glob("**/*") if path.suffix.lower() == ".pmx" and path.is_file())
        if not paths:
            parser.error("no PMX files")
        with ProcessPoolExecutor(max_workers=4) as pool:
            rows = list(pool.map(inspect, ((root, path) for path in paths)))
        with args.scan.open("x", encoding="utf-8") as stream:
            json.dump(rows, stream, ensure_ascii=False, indent=2)
        print(len(rows), "files,", sum("error" in row for row in rows), "errors")
    else:
        failed = False
        for row in json.loads(args.verify.read_text(encoding="utf-8")):
            path = (root / row["path"]).resolve()
            if not path.is_relative_to(root):
                parser.error("path outside reference root")
            if not path.is_file():
                status = "missing"
            elif digest(path) != row.get("sha256"):
                status = "different PMX"
            else:
                actual = inspect((root, path))
                status = actual.get("error") or ("check textures" if actual["missing"] or actual["invalid"] else "OK")
            print(status, row["path"])
            failed |= status != "OK"
        return int(failed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
