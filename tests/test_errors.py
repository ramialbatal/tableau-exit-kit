import re

from exitkit import errors

from conftest import ROOT


def test_reference_file_matches_the_catalogue():
    """Regenerate with: python skill/scripts/exitkit/errors.py > skill/references/error-codes.md"""
    stored = (ROOT / "skill" / "references" / "error-codes.md").read_text(encoding="utf-8")
    assert stored == errors.render_markdown()


def test_every_code_is_well_formed():
    letters = {"stop": "S", "block": "FT", "note": "N", "bug": "B"}
    for code, c in errors.CATALOGUE.items():
        assert re.fullmatch(r"TEK-[SFTNB]\d{3}", code)
        assert code[4] in letters[c.kind]
        assert c.message.endswith(".") and c.action.endswith(".")


def test_every_code_in_the_source_is_in_the_catalogue():
    used = set()
    for path in (ROOT / "skill" / "scripts").rglob("*.py"):
        used |= set(re.findall(r"TEK-[SFTNB]\d{3}", path.read_text(encoding="utf-8")))
    assert used <= set(errors.CATALOGUE)
