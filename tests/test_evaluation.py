"""The evaluation set (evaluation/): every workbook is the file its manifest
names, with its licence alongside, and stage 2 reads each one without a bug."""

import hashlib
import json

import pytest

from exitkit import loader, parse
from exitkit.errors import StopError
from conftest import ROOT

EVAL = ROOT / "evaluation"
MANIFEST = json.loads((EVAL / "manifest.json").read_text(encoding="utf-8"))


def test_the_manifest_matches_the_files():
    on_disk = sorted(p.relative_to(EVAL).as_posix() for p in (EVAL / "workbooks").rglob("*.twb"))
    assert on_disk == sorted(m["file"] for m in MANIFEST)
    for m in MANIFEST:
        assert hashlib.sha256((EVAL / m["file"]).read_bytes()).hexdigest() == m["sha256"], m["id"]
        assert m["licence"] in ("MIT", "Apache-2.0", "BSD"), m["id"]
        assert (EVAL / m["licence_file"]).is_file(), m["id"]
        assert m["source"].startswith("https://github.com/") and "/blob/" in m["source"], m["id"]


@pytest.mark.parametrize("m", MANIFEST, ids=[m["id"] for m in MANIFEST])
def test_every_workbook_is_read(m):
    try:
        inv = parse.build_inventory(loader.load(EVAL / m["file"]))
    except StopError:
        return              # a file the skill refuses, with its reason: not a bug
    parse.validate_inventory(inv)


# What would migrate today, if the data were in BigQuery (tools/coverage.py).
# A change that lowers one of these is a regression; raise them as coverage grows.
FLOOR = {"github": 403, "expert": 316, "bigquery": 53, "tableau": 20}


@pytest.mark.parametrize("name", sorted(FLOOR))
def test_coverage_does_not_fall(name):
    import subprocess
    import sys
    files = sorted(str(p) for p in (EVAL / "workbooks" / name).glob("*.twb"))
    done = subprocess.run([sys.executable, str(ROOT / "tools" / "coverage.py"),
                           str(ROOT / "skill" / "scripts"), name, *files],
                          capture_output=True, text=True, check=True)
    got = json.loads(done.stdout)["worksheets"]["would migrate"]
    assert got >= FLOOR[name], f"{name}: {got} sheets would migrate, down from {FLOOR[name]}"
