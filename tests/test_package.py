"""The zip a user uploads to Claude."""

import importlib.util
import json
import subprocess
import sys
import zipfile

from conftest import ROOT, WORKBOOKS

spec = importlib.util.spec_from_file_location("build_skill", ROOT / "tools" / "build_skill.py")
build_skill = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_skill)


def test_zip_layout(tmp_path):
    target = build_skill.build(tmp_path)
    names = zipfile.ZipFile(target).namelist()
    # Claude looks for <skill name>/SKILL.md at the top of the zip.
    assert "tableau-exit-kit/SKILL.md" in names
    assert all(n.startswith("tableau-exit-kit/") for n in names)
    assert "tableau-exit-kit/scripts/inventory.py" in names
    assert "tableau-exit-kit/scripts/translate.py" in names
    assert "tableau-exit-kit/scripts/exitkit/parse.py" in names
    assert "tableau-exit-kit/references/error-codes.md" in names
    assert "tableau-exit-kit/LICENSE" in names
    assert not [n for n in names if "__pycache__" in n or n.endswith(".pyc")]


def test_skill_name_matches_the_folder():
    text = (ROOT / "skill" / "SKILL.md").read_text(encoding="utf-8")
    assert text.startswith("---\n")
    front = text.split("---\n")[1]
    assert f"name: {build_skill.SKILL_NAME}\n" in front
    assert "description: " in front


def test_same_files_same_zip(tmp_path):
    a = build_skill.build(tmp_path / "a").read_bytes()
    b = build_skill.build(tmp_path / "b").read_bytes()
    assert a == b


def test_the_unpacked_skill_runs_with_nothing_installed(tmp_path):
    """As Claude would run it: unpacked somewhere else, plain Python, no
    packages from this project's environment (-I -S)."""
    zipfile.ZipFile(build_skill.build(tmp_path)).extractall(tmp_path / "skills")
    script = tmp_path / "skills" / "tableau-exit-kit" / "scripts" / "inventory.py"
    done = subprocess.run(
        [sys.executable, "-I", "-S", str(script), str(WORKBOOKS / "demo_sales.twb"),
         "--out", str(tmp_path / "out")],
        capture_output=True, text=True, cwd=tmp_path, timeout=120)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["status"] == "ok"
    assert (tmp_path / "out" / "inventory.json").exists()
