"""Maps: place names, the check in stage 5, the map's chart spec and the files the page loads."""

import json

import pytest

from exitkit import build, checks, geo


# --- names ---------------------------------------------------------------------------

@pytest.mark.parametrize("name,key", [
    ("United States", "USA"), ("USA", "USA"), ("U.S.A.", "USA"), ("United Kingdom", "GBR"), ("UK", "GBR"),
    ("Côte d'Ivoire", "CIV"), ("Ivory Coast", "CIV"), ("DR Congo", "COD"), ("Congo", "COG"),
    ("The Netherlands", "NLD"), ("Trinidad & Tobago", "TTO"), ("Türkiye", "TUR"), ("Czechia", "CZE"),
    ("DE", "DEU"), ("DEU", "DEU"), ("Singapore", "SGP"), ("Eswatini", "SWZ"), ("Palestine", "PSX"),
])
def test_country_names(name, key):
    assert geo.match("country", [name]) == ({name: key}, [])


@pytest.mark.parametrize("name,key", [("California", "CA"), ("ca", "CA"), ("Washington DC", "DC"),
                                      ("District of Columbia", "DC"), ("Puerto Rico", "PR")])
def test_us_state_names(name, key):
    assert geo.match("us_state", [name]) == ({name: key}, [])


def test_names_that_are_not_places():
    assert geo.match("country", ["England", "Atlantis", None]) == ({}, ["England", "Atlantis", None])
    assert geo.match("us_state", ["Ontario"]) == ({}, ["Ontario"])


def test_every_outline_has_a_place_and_every_place_a_position():
    for level in ("country", "us_state"):
        g = geo.load(level)
        shapes = len(g["topology"]["objects"][g["object"]]["geometries"])
        used = sorted(p["shape"] for p in g["places"].values() if p["shape"] is not None)
        assert used == list(range(shapes)), level
        assert all(p["shape"] is not None or p["c"] for p in g["places"].values()), level
        assert set(g["aliases"].values()) <= set(g["places"]), level


def test_the_page_files_fit_in_a_document():
    for level in ("country", "us_state"):
        doc = {"text": build.geo_file(level)}
        assert len(json.dumps(doc, separators=(",", ":")).encode()) < 250_000, level


# --- the check in stage 5 ---------------------------------------------------------------

def answer(values, total=None):
    rows = [{"f": [{"v": v}]} for v in values]
    return {"jobComplete": True, "totalRows": str(len(rows) if total is None else total), "rows": rows}


def plan_with(level, extra=None):
    controls = [{"blank": "map:W:state", "map": {"worksheet": "W", "alias": "state", "level": level},
                 "values_sql": "SELECT 1"}]
    if extra:
        controls.append({"blank": "map:W:country", "map": {"worksheet": "W", "alias": "country", "level": extra},
                         "values_sql": "SELECT 1"})
    return {"controls": controls}


def test_a_map_with_its_places_passes_and_names_the_rest():
    states = ["California", "Texas", "New York", "Ohio", "Florida", "Iowa", "Utah", "Maine", "Idaho", "Ontario"]
    out = checks.judge_maps(plan_with("us_state"), {"map:W:state": answer(states)})
    assert out == {"W": {"unmatched": ["Ontario"]}}


def test_a_map_of_other_places_is_not_drawn():
    out = checks.judge_maps(plan_with("us_state"), {"map:W:state": answer(["Kerala", "Goa", "Punjab", "Texas"])})
    assert out["W"]["reason"]["code"] == "TEK-T208" and "3 of 4" in out["W"]["reason"]["detail"]


def test_states_of_another_country_are_not_drawn():
    out = checks.judge_maps(plan_with("us_state", "country_usa"),
                            {"map:W:state": answer(["Texas"]), "map:W:country": answer(["United States", "Canada"])})
    assert "Canada" in out["W"]["reason"]["detail"]


def test_names_not_read_in_full_are_not_drawn():
    out = checks.judge_maps(plan_with("country"), {"map:W:state": answer(["France"], total=5)})
    assert out["W"]["reason"]["code"] == "TEK-T208"


# --- the chart spec ---------------------------------------------------------------------

def ws(mark, encodings):
    return {"name": "W", "title": None, "rows": {"fields": []}, "cols": {"fields": []},
            "panes": [{"mark": mark, "encodings": [{"channel": c, "field": {"datasource": "d", "name": f}}
                                                    for c, f in encodings]}]}


COLS = [{"alias": "state", "field": "none:state:nk", "role": "dimension", "type": "string", "label": "State"},
        {"alias": "sales", "field": "sum:sales:qk", "role": "measure", "type": "real", "label": "Sales"},
        {"alias": "profit", "field": "sum:profit:qk", "role": "measure", "type": "real", "label": "Profit"}]
MAP = {"kind": "places", "level": "us_state", "geo": [{"alias": "state", "level": "us_state"}], "mark": None}


@pytest.mark.parametrize("mark,encodings,style", [
    ("Multipolygon", [("lod", "none:state:nk")], "filled"),
    ("Automatic", [("lod", "none:state:nk"), ("color", "sum:sales:qk")], "filled"),
    ("Automatic", [("lod", "none:state:nk")], "points"),
    ("Automatic", [("lod", "none:state:nk"), ("size", "sum:sales:qk"), ("color", "sum:sales:qk")], "points"),
    ("Circle", [("lod", "none:state:nk"), ("color", "sum:sales:qk")], "points"),
])
def test_filled_or_points_as_tableau_draws(mark, encodings, style):
    spec = build.map_spec(ws(mark, encodings), {"columns": COLS, "map": dict(MAP, mark=mark)})
    assert spec["style"] == style and spec["kind"] == "map"


def test_the_tooltip_shows_the_other_columns():
    spec = build.map_spec(ws("Multipolygon", [("color", "sum:sales:qk")]), {"columns": COLS, "map": dict(MAP, mark="Multipolygon")})
    assert spec["color"] == "sales" and spec["colorType"] == "number"
    assert [t["name"] for t in spec["tips"]] == ["sales", "profit"]
