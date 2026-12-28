"""Per-query billing: each query runs and bills in its own BigQuery project,
by default the one that holds its data source's tables. Made-up workbook,
projects and numbers only."""

import copy
import json

import pytest

import check_sql
from exitkit import build, catalogue, checks, loader, parse, query, report, verify
from exitkit.errors import StopError

from conftest import ROOT

EU = "demo-eu-data"


@pytest.fixture
def demo():
    inv = parse.build_inventory(loader.load(ROOT / "tests" / "workbooks" / "demo_sales.twb"))
    schema = json.loads((ROOT / "tests" / "schemas" / "demo_sales.schema.json").read_text())
    cat = catalogue.build_catalogue(inv, schema)
    return inv, cat, query.build_queries(inv, cat)


def two_sources(inv: dict, sheet: str = "Customers") -> dict:
    """The demo workbook with a second data source, the same table in another
    project, and one sheet moved onto it."""
    inv = copy.deepcopy(inv)
    ds = copy.deepcopy(inv["datasources"][0])
    ds["name"], ds["caption"] = "federated.demo0002", "orders (EU)"
    for c in ds["connection"]["connections"]:
        c["project"], c["billing_project"] = EU, None
    ds["connection"]["relation"]["table_parts"] = [f"{EU}.sales", "orders"]
    inv["datasources"].append(ds)
    ws = next(w for w in inv["worksheets"] if w["name"] == sheet)
    ws["datasources"] = [ds["name"]]
    return inv


def answers(plan: dict, n_bytes: int) -> dict:
    out = {}
    for w in plan["worksheets"]:
        if w["status"] == "to_check":
            fields = [{"name": c, "type": "STRING"} for c in w["columns"]]
            out[w["name"]] = {
                "dry_run": {"schema": {"fields": fields}, "jobComplete": True,
                            "totalBytesProcessed": str(n_bytes)},
                "trial_run": {"schema": {"fields": fields}, "jobComplete": True, "totalRows": "3"}}
    return out


# --- which project ------------------------------------------------------------------

def test_default_is_the_project_that_holds_the_data(demo):
    inv, _, _ = demo
    [b] = checks.billing(inv)
    assert (b["billing_project"], b["from"]) == ("demo-project", "data")
    assert b["data_projects"] == ["demo-project"]
    assert b["workbook_billing_project"] == "demo-billing"
    assert "Customers" in b["worksheets"]


def test_choice_by_caption_or_name_wins_then_one_for_all(demo):
    inv, _, _ = demo
    inv = two_sources(inv)
    by = {b["caption"]: b for b in checks.billing(inv, bill={"orders (EU)": "demo-eu-billing"})}
    assert by["orders (EU)"]["billing_project"] == "demo-eu-billing"
    assert by["orders (EU)"]["from"] == "chosen"
    assert by["orders (demo-project.sales)"]["billing_project"] == "demo-project"
    by = {b["datasource"]: b for b in checks.billing(inv, "one-for-all", {"federated.demo0002": "x-1"})}
    assert by["federated.demo0002"]["billing_project"] == "x-1"
    assert by[inv["datasources"][0]["name"]]["billing_project"] == "one-for-all"


def test_several_data_projects_fall_back_to_the_workbooks_billing_project(demo):
    inv, _, _ = demo
    inv = copy.deepcopy(inv)
    inv["datasources"][0]["connection"]["relation"]["table_parts"] = ["other-project.sales", "orders"]
    [b] = checks.billing(inv)
    assert b["data_projects"] == ["demo-project", "other-project"]
    assert (b["billing_project"], b["from"]) == ("demo-billing", "workbook")


def test_public_data_never_bills_to_its_own_project(demo):
    """Nobody can run a query in Google's project: the user is asked."""
    inv = copy.deepcopy(demo[0])
    inv["datasources"][0]["connection"]["relation"]["table_parts"] = ["bigquery-public-data.samples", "orders"]
    for c in inv["datasources"][0]["connection"]["connections"]:
        c["project"] = c["billing_project"] = "bigquery-public-data"
    [b] = checks.billing(inv)
    assert (b["data_projects"], b["billing_project"]) == (["bigquery-public-data"], None)


def test_no_project_to_bill_stops_and_asks(demo):
    inv, cat, q = demo
    inv = copy.deepcopy(inv)
    inv["datasources"][0]["connection"]["relation"]["table_parts"] = ["other-project.sales", "orders"]
    for c in inv["datasources"][0]["connection"]["connections"]:
        c["billing_project"] = None
    assert checks.billing(inv)[0]["billing_project"] is None
    with pytest.raises(StopError) as e:
        checks.plan(inv, cat, q)
    assert e.value.code == "TEK-S011"
    # Answered: the plan goes on.
    assert checks.plan(inv, cat, q, bill={"orders (demo-project.sales)": "answered-1"})["worksheets"]


@pytest.mark.parametrize("kw,code", [
    ({"bill": {"no such source": "p-1"}}, "TEK-S012"),
    ({"bill": {"orders (demo-project.sales)": "bad project; DROP"}}, "TEK-S011"),
    ({"project": "bad project"}, "TEK-S011"),
])
def test_wrong_billing_input_stops(demo, kw, code):
    inv, _, _ = demo
    with pytest.raises(StopError) as e:
        checks.billing(inv, **kw)
    assert e.value.code == code


# --- through the stages -------------------------------------------------------------

def test_each_query_bills_to_its_own_project(demo):
    inv, cat, q = demo
    inv = two_sources(inv)
    plan = checks.plan(inv, cat, q)
    by = {w["name"]: w for w in plan["worksheets"] if w["status"] == "to_check"}
    assert by["Customers"]["billing_project"] == EU
    assert {w["billing_project"] for n, w in by.items() if n != "Customers"} == {"demo-project"}
    for c in plan["controls"]:
        assert c["billing_project"] in (EU, "demo-project")

    judged = checks.judge(plan, answers(plan, 2 * 10**9))
    passed = [w for w in judged["worksheets"] if w["status"] == "passed"]
    assert all(w["cost_usd"] == round(2 * 10**9 / 2**40 * 6.25, 4) for w in passed)
    cost = judged["cost_per_open"]
    assert [p["project"] for p in cost["projects"]] == ["demo-eu-data", "demo-project"]
    assert cost["bytes"] == 2 * 10**9 * len(passed)
    assert next(p for p in cost["projects"] if p["project"] == EU)["worksheets"] == ["Customers"]

    out = build.build(inv, q, judged, cat=cat)
    ds = {d["title"]: d["source"]["args"]["projectId"]
          for p, d in out["documents"].items() if p.startswith("datasets/")}
    assert ds["Customers"] == EU and {v for k, v in ds.items() if k != "Customers"} == {"demo-project"}
    page = out["documents"]["files/index.html"]["text"]
    assert "Bills to demo-eu-data. One run scans 2.0 GB" in page
    assert "By project: demo-eu-data 2.0 GB scanned, 2.0 GB billed" in page
    assert out["billing"]["Customers"] == EU

    vplan = verify.plan(out, judged)
    assert {r["worksheet"]: r["billing_project"] for r in vplan["run"]}["Customers"] == EU

    md = report.render(inv, cat, q, judged, out)
    assert "## Billing" in md
    assert "| Customers | `demo-eu-data` | 2.0 GB | 2.0 GB | about $0.01 |" in md
    assert "- orders (EU): `demo-eu-data`, the project that holds its data." in md


def test_dry_run_over_the_cap_is_not_billed_and_not_counted(demo):
    inv, cat, q = demo
    plan = checks.plan(inv, cat, q)
    judged = checks.judge(plan, answers(plan, 200 * 10**9))
    assert all(w["status"] != "passed" for w in judged["worksheets"])
    assert judged["cost_per_open"]["projects"] == [] and judged["cost_per_open"]["bytes"] == 0


@pytest.mark.parametrize("scanned,tables,billed", [
    (None, ["a"], None),
    (16_000, ["a"], 10 * 2**20),                    # a small table: the minimum of a query
    (16_000, ["a", "b", "c"], 30 * 2**20),          # and of each table it reads
    (25 * 2**20, ["a", "b", "c"], 30 * 2**20),
    (2 * 10**9, ["a", "b"], 2 * 10**9),             # past the minimum: what is scanned
    (0, [], 10 * 2**20),
])
def test_what_is_billed_is_at_least_bigquerys_minimum(scanned, tables, billed):
    assert checks.billed_bytes(scanned, tables) == billed


def test_a_small_scan_is_billed_and_costed_at_the_minimum(demo):
    """Found in the first live test: 109 KB scanned by seven queries is 70 MB billed."""
    inv, cat, q = demo
    plan = checks.plan(inv, cat, q)
    judged = checks.judge(plan, answers(plan, 16_000))
    passed = [w for w in judged["worksheets"] if w["status"] == "passed"]
    least = [checks.MIN_BILLED * len(w["tables"]) for w in passed]
    assert passed and [w["bytes"] for w in passed] == [16_000] * len(passed)         # the scan is told as it is
    assert [w["billed_bytes"] for w in passed] == least
    assert [w["cost_usd"] for w in passed] == [checks.cost_usd(n, plan["limits"]) for n in least]
    cost = judged["cost_per_open"]
    assert cost["bytes"] == 16_000 * len(passed) and cost["billed_bytes"] == sum(least)
    assert cost["cost_usd"] == checks.cost_usd(sum(least), plan["limits"]) > checks.cost_usd(cost["bytes"], plan["limits"])
    assert [p["billed_bytes"] for p in cost["projects"]] == [sum(least)]

    out = build.build(inv, q, judged, cat=cat)
    assert out["cost_per_open"] == cost
    page = out["documents"]["files/index.html"]["text"]
    one = passed[0]
    assert (f"One run scans 16 KB at the saved filter values and is billed as "
            f"{checks.size_words(one['billed_bytes'])}, BigQuery&#x27;s minimum") in page
    assert f"scanned at the saved filter values and {checks.size_words(sum(least))} billed" in page
    md = report.render(inv, cat, q, judged, out)
    assert "| Scanned per run | Billed per run | Estimated cost per run |" in md
    assert f"| 16 KB | {checks.size_words(one['billed_bytes'])} | under $0.01 |" in md
    assert "bills at least 10 MB for each table" in md


def test_a_scan_past_the_minimum_says_nothing_of_it(demo):
    inv, cat, q = demo
    plan = checks.plan(inv, cat, q)
    page = build.build(inv, q, checks.judge(plan, answers(plan, 2 * 10**9)), cat=cat)["documents"]["files/index.html"]["text"]
    assert "One run scans 2.0 GB at the saved filter values, about $0.01" in page and "is billed as" not in page


def test_old_checks_file_needs_a_project_to_build(demo):
    inv, cat, q = demo
    plan = checks.plan(inv, cat, q)
    judged = checks.judge(plan, answers(plan, 10))
    for w in judged["worksheets"]:
        w.pop("billing_project")
    out = build.build(inv, q, judged, "given-1", cat)
    assert {d["source"]["args"]["projectId"] for p, d in out["documents"].items()
            if p.startswith("datasets/")} == {"given-1"}


@pytest.mark.parametrize("n,words", [(None, "an unknown amount"), (512, "512 bytes"),
                                     (340 * 10**6, "340 MB"), (1_230_000_000, "1.2 GB"),
                                     (86 * 10**9, "86 GB")])
def test_size_words(n, words):
    assert checks.size_words(n) == words


def test_cost_words():
    assert checks.cost_words(0.004) == "under $0.01"
    assert checks.cost_words(0.4886) == "about $0.49"


def test_billing_command_line(tmp_path, capsys):
    inv = parse.build_inventory(loader.load(ROOT / "tests" / "workbooks" / "demo_sales.twb"))
    (tmp_path / "inventory.json").write_text(json.dumps(two_sources(inv)))
    code = check_sql.main(["--billing", "--inventory", str(tmp_path / "inventory.json"),
                           "--bill", "orders (EU)=demo-eu-billing", "--out", str(tmp_path)])
    got = json.loads(capsys.readouterr().out)
    assert code == 0, got
    assert {b["datasource"]: b["billing_project"] for b in got["billing"]} == {
        "orders (demo-project.sales)": "demo-project", "orders (EU)": "demo-eu-billing"}
    assert json.loads((tmp_path / "billing.json").read_text())["billing"]
    code = check_sql.main(["--billing", "--inventory", str(tmp_path / "inventory.json"),
                           "--bill", "no equals sign", "--out", str(tmp_path)])
    assert code == 3 and json.loads(capsys.readouterr().out)["code"] == "TEK-S011"
