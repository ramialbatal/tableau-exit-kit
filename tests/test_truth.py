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
