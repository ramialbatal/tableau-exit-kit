"""The answers the Tableau session is compared with (truth/answers.json)
are what the code gives now. A change to the code that changes one of them
fails here: either a bug, or the answers must be made again on purpose
(python tools/truth.py answers), and the session told."""

import json
import sys

import pytest

from conftest import ROOT

pytest.importorskip("sqlglot")
pytest.importorskip("duckdb")
sys.path.insert(0, str(ROOT / "tools"))

import truth  # noqa: E402

DATED = {"F3 Last year by month"}       # uses today's date


def test_stored_answers_are_the_code_s_answers():
    stored = json.loads((ROOT / "truth" / "answers.json").read_text())
    now, _ = truth.our_answers()
    for wb, sheets in stored.items():
        assert sorted(now[wb]) == sorted(sheets), wb
        for name, s in sheets.items():
            if name not in DATED:
                assert now[wb][name] == s, f"{wb}: {name}"


# Tableau's own numbers, exported in the session of 15 December 2026.
SESSION = ROOT / "truth" / "tableau-2026-12-15"
# P1: View Data lists every page, and ours is the page the sheet was saved
# on; it was checked by hand. F3 depends on today's date.
BY_HAND = {"P1 Pages", "F3 Last year by month"}


def test_every_migrated_sheet_matches_tableau():
    from exitkit import parity
    stored = json.loads((ROOT / "truth" / "answers.json").read_text())
    ours = {n: s for sheets in stored.values() for n, s in sheets.items()}
    seen = set()
    for f in sorted(SESSION.glob("*.csv")):
        name = truth.sheet_of(f)
        if name not in ours or name in BY_HAND:
            continue
        seen.add(name)
        got = parity.check(ours[name]["columns"], ours[name]["answer"],
                           {"kind": "export", "text": parity.decode(f.read_bytes())})
        assert got["outcome"] in ("verified", "matches_as_displayed"), (name, got)
    assert len(seen) >= 37
