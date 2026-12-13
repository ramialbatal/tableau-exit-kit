#!/usr/bin/env python3
"""Package the skill as a zip that can be uploaded to Claude.

    python tools/build_skill.py [--out dist]

Writes dist/tableau-exit-kit.zip. Claude expects the skill's folder at the top
of the zip, named like the skill, with SKILL.md inside it.

The zip is the same byte for byte on every build of the same files.
"""

from __future__ import annotations

import argparse
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL_NAME = "tableau-exit-kit"
SKIP_DIRS = {"__pycache__", ".pytest_cache"}
FIXED_TIME = (2020, 1, 1, 0, 0, 0)


def skill_files() -> list:
    """(path in the zip, file on disk), sorted."""
    files = []
    for path in sorted((ROOT / "skill").rglob("*")):
        if path.is_file() and not (set(path.parts) & SKIP_DIRS) and path.suffix != ".pyc":
            files.append((f"{SKILL_NAME}/{path.relative_to(ROOT / 'skill').as_posix()}", path))
    files.append((f"{SKILL_NAME}/LICENSE", ROOT / "LICENSE"))
    return sorted(files)


def build(out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{SKILL_NAME}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, path in skill_files():
            info = zipfile.ZipInfo(name, date_time=FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, path.read_bytes())
    return target


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=ROOT / "dist")
    args = ap.parse_args(argv)
    target = build(args.out)
    print(f"{target}  ({target.stat().st_size} bytes, {len(skill_files())} files)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
