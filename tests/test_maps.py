"""Maps: place names, the check in stage 5, the map's chart spec and the files the page loads."""

import json

import pytest

from exitkit import build, checks, geo, mapdraw, maps
from exitkit.build import _axis_col, _words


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
    for level, only in (("country", None), ("us_state", None), ("county", None), ("zip", "0123456789"),
                        ("city", {"USA", "GBR", "DEU", "FRA", "CHN", "IND", "BRA"})):
        for name, text in maps.geo_files(level, only).items():
            assert len(json.dumps({"text": text}, separators=(",", ":"), ensure_ascii=False).encode()) < 250_000, name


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

def map_spec(ws, q):
    return mapdraw.spec_of(ws, q, q["columns"], [], _axis_col, lambda one: _words(one, q["columns"]))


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
    spec = map_spec(ws(mark, encodings), {"columns": COLS, "map": dict(MAP, mark=mark)})
    assert spec["style"] == style and spec["kind"] == "map"


def test_the_tooltip_shows_the_other_columns():
    spec = map_spec(ws("Multipolygon", [("color", "sum:sales:qk")]), {"columns": COLS, "map": dict(MAP, mark="Multipolygon")})
    assert spec["color"] == "sales" and spec["colorType"] == "number"
    assert [t["name"] for t in spec["tips"]] == ["sales", "profit"]


# --- cities ------------------------------------------------------------------------------

# As Tableau answered in the 2026-12-16 session (truth/README.md): a name
# that places in two regions share is drawn nowhere, even when one is much
# larger, unless a state says which.
@pytest.mark.parametrize("name,country,state,want", [
    ("London", None, None, None),                        # London, Ontario too
    ("London", "GBR", None, ("London", "GBR")),
    ("London", "CAN", None, ("London", "CAN")),
    ("London", "USA", "MA", None),                       # no London in Massachusetts
    ("Springfield", None, None, None),
    ("Springfield", "USA", "IL", ("Springfield", "USA")),
    ("New York", "USA", None, ("New York City", "USA")),  # GeoNames' "... City"
    ("Seattle", "USA", None, ("Seattle", "USA")),
    ("Atlanta", "USA", None, None),                      # small Atlantas in Texas and elsewhere
    ("Atlanta", "USA", "GA", ("Atlanta", "USA")),
    ("San Juan", "USA", "PR", ("San Juan", "USA")),      # Puerto Rico counts as a state
    ("Sao Paulo", "BRA", None, ("São Paulo", "BRA")),
    ("Saint Louis", "USA", "MO", ("St. Louis", "USA")),
    ("Atlantis", "ZAF", None, ("Atlantis", "ZAF")),      # a real town in South Africa
    ("Narnia", None, None, None),
])
def test_city_names(name, country, state, want):
    k = geo.city(name, country, state)
    got = (geo.load("city")["places"][k]["name"], geo.load("city")["places"][k]["cc"]) if k else None
    assert got == want


def test_every_city_is_in_a_country_on_the_map():
    world = geo.load("country")["places"]
    places = geo.load("city")["places"]
    assert all(p["cc"] in world and len(p["c"]) == 2 for p in places.values())
    assert all(k in places for keys in geo.load("city")["aliases"].values() for k in keys)


def test_a_city_map_passes_with_the_countries_its_names_are_in():
    plan = {"controls": [{"blank": "map:W:city", "map": {"worksheet": "W", "alias": "city", "level": "city"},
                          "values_sql": "SELECT 1"}]}
    names = ["London", "Paris", "Madrid", "Berlin", "Rome", "Lisbon", "Dublin", "Vienna", "Prague", "Narnia"]
    out = checks.judge_maps(plan, {"map:W:city": answer(names)})
    assert out["W"]["unmatched"] == ["Narnia"]
    assert {"GBR", "FRA", "ESP", "DEU", "ITA", "PRT", "IRL", "AUT", "CZE", "CAN", "USA"} <= set(out["W"]["countries"])


def test_the_page_holds_only_the_cities_of_its_countries():
    text = "".join(maps.geo_files("city", {"IRL"}).values())
    assert "Dublin" in text and "Springfield" not in text and "GeoNames" in text
    assert len(text.encode()) < 100_000


def test_a_city_map_is_points_with_its_country_and_state_as_context():
    ws = {"rows": {"fields": []}, "cols": {"fields": []}, "title": None, "panes": [{"mark": "Automatic", "encodings": []}]}
    q = {"map": {"kind": "places", "level": "city", "mark": "Automatic", "checks": [],
                 "defaults": {"country": "USA", "us_state": None},
                 "geo": [{"alias": "city", "level": "city"}, {"alias": "state", "level": "us_state"}]},
         "columns": [{"field": "c", "alias": "city", "label": "City", "type": "string", "role": "dimension"},
                     {"field": "s", "alias": "state", "label": "State", "type": "string", "role": "dimension"}]}
    spec = map_spec(ws, q)
    assert spec["style"] == "points" and spec["context"] == {"us_state": "state"}
    assert spec["defaults"] == {"country": "USA", "us_state": None}


def test_a_measure_against_a_measure_is_a_scatter_plot():
    inv = {"name": "W", "title": None, "rows": {"fields": [{"datasource": "d", "name": "sum:profit:qk"}]},
           "cols": {"fields": [{"datasource": "d", "name": "sum:sales:qk"}]},
           "panes": [{"mark": "Automatic", "encodings": [
               {"channel": "color", "field": {"datasource": "d", "name": "none:state:nk"}}]}]}
    spec = build.chart_spec(inv, {"columns": COLS, "map": None}, "src")
    dots, = spec["layers"]
    assert spec["kind"] == "viz" and (dots["mark"], dots["symbol"], dots["split"]) == ("Shape", "circle-open", ["state"])
    assert (spec["xs"][0][0]["col"]["name"], spec["ys"][0][0]["col"]["name"], dots["color"]["name"]) \
        == ("sales", "profit", "state")
    rows = build.chart_spec(dict(inv, rows={"fields": []}), {"columns": COLS[:2], "map": None,
                                                             "rows_only": True}, "src")
    assert [x["mark"] for x in rows["layers"]] == ["Circle"]        # a mark for each row


# --- ZIP codes, counties, layers and small maps ---------------------------------------------

@pytest.mark.parametrize("name,state,want", [
    ("Los Angeles", "CA", "06037"), ("Los Angeles County", "CA", "06037"), ("Washington", None, None),
    ("Washington", "OR", "41067"), ("Baltimore", "MD", "24005"), ("Baltimore City", "MD", "24510"),
    ("Orleans Parish", "LA", "22071"), (6037, None, "06037"), ("St. Louis", "TX", None), ("Mohave", None, "04015"),
])
def test_county_names(name, state, want):
    assert geo.county(name, state) == want


def test_zip_codes_as_numbers_and_with_four_more_digits():
    assert geo.match("zip", [2139, "02139", "10001-1234", "90210.0", "ABC"]) == (
        {2139: "02139", "02139": "02139", "10001-1234": "10001", "90210.0": "90210"}, ["ABC"])


def test_the_check_of_a_zip_map_says_which_zip_codes_the_page_needs():
    plan = {"controls": [{"blank": "map:W:z", "map": {"worksheet": "W", "alias": "z", "level": "zip"}, "values_sql": ""}]}
    assert checks.judge_maps(plan, {"map:W:z": answer(["2139", "10001"])}) == {"W": {"unmatched": [], "zips": ["0", "1"]}}
    assert set(k[0] for k in geo.zip_subset(["0", "1"])["places"]) == {"0", "1"}


def test_layers_are_drawn_one_over_the_other_with_their_own_marks():
    one = lambda mark, *enc: ws(mark, enc)["panes"][0]
    sheet = ws("Automatic", []) | {"panes": [one("Automatic"), one("Multipolygon", ("lod", "none:state:nk"), ("color", "sum:sales:qk")),
                                             one("Pie", ("lod", "none:state:nk"), ("color", "none:kind:nk"), ("wedge-size", "sum:profit:qk"))]}
    kind = {"alias": "kind", "field": "none:kind:nk", "role": "dimension", "type": "string", "label": "Kind"}
    spec = map_spec(sheet, {"columns": [*COLS, kind], "map": MAP | {"mark": "Multipolygon", "pane": 1,
                                                                    "over": [MAP | {"mark": "Pie", "pane": 2}]}})
    assert (spec["style"], spec["split"], spec["merge"]) == ("filled", ["state"], [["sales", "sum"]])
    pie, = spec["over"]
    assert (pie["style"], pie["angle"], pie["color"]) == ("pie", "profit", "kind") and "merge" not in pie


def test_a_filled_zip_map_says_it_has_dots():
    q = {"columns": COLS, "map": MAP | {"level": "zip", "mark": "Multipolygon", "geo": [{"alias": "state", "level": "zip"}]}}
    spec = map_spec(ws("Multipolygon", [("color", "sum:sales:qk")]), q)
    assert spec["style"] == "points" and "ZIP" in mapdraw.notes_of(spec)[0]
