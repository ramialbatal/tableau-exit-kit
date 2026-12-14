from exitkit import formula
from exitkit.parse import attrs, bracket_parts, field_ref, kids, member, shelf, tag

import xml.etree.ElementTree as ET


def test_functions_and_fields():
    s = formula.scan("COUNTD(IF [Last Login] >= DATEADD('day', -30, TODAY()) THEN [User Id] END)")
    assert s.functions == ("COUNTD", "DATEADD", "TODAY")
    assert s.fields == ((None, "Last Login"), (None, "User Id"))
    assert s.lod == ()


def test_keywords_are_not_functions():
    assert formula.scan("IF [a] > 1 THEN 2 ELSE 3 END").functions == ()
    assert formula.scan("IF ([a] > 1) THEN 2 END").functions == ("IF",)   # written with a bracket


def test_qualified_reference():
    s = formula.scan("[sales] >= [Parameters].[Parameter 1]")
    assert s.fields == ((None, "sales"), ("Parameters", "Parameter 1"))


def test_strings_and_comments_hide_their_contents():
    s = formula.scan("// USERNAME() here\n'RANK([x])' + \"[y]\" /* TOTAL( */ + [z]")
    assert s.functions == ()
    assert s.fields == ((None, "z"),)


def test_bracket_escape():
    assert formula.scan("[odd]]name] + 1").fields == ((None, "odd]name"),)


def test_level_of_detail():
    assert formula.scan("{ FIXED [c] : SUM([s]) }").lod == ("FIXED",)
    assert formula.scan("{INCLUDE [c]: SUM([s])}").lod == ("INCLUDE",)
    assert formula.scan("{ exclude [c] : SUM([s]) }").lod == ("EXCLUDE",)
    assert formula.scan("{ SUM([s]) }").lod == ("FIXED",)


def test_scanner_never_fails():
    for text in ["", "[", "'", '"', "#", "{", "/*", "[a].", "\x00", "((((", "]]]]"]:
        formula.scan(text)


# --- small readers in the parser -------------------------------------------------

def test_bracket_parts():
    assert bracket_parts("[demo-project.sales].[orders]") == ["demo-project.sales", "orders"]
    assert bracket_parts("[a]]b].[c]") == ["a]b", "c"]
    assert bracket_parts("") == [] and bracket_parts(None) == []


def test_field_ref():
    assert field_ref("[ds].[none:region:nk]") == {"datasource": "ds", "name": "none:region:nk"}
    assert field_ref("[region]") == {"datasource": None, "name": "region"}
    assert field_ref("") is None


def test_shelf():
    s = shelf("([ds].[none:a:nk] / ([ds].[sum:b:qk] + [ds].[sum:c:qk]))")
    assert [f["name"] for f in s["fields"]] == ["none:a:nk", "sum:b:qk", "sum:c:qk"]
    assert all(f["datasource"] == "ds" for f in s["fields"])
    assert s["operators"] == ["+", "/"]
    assert shelf("")["fields"] == []
    assert shelf("[ds].[:Measure Names]")["fields"] == [{"datasource": "ds", "name": ":Measure Names"}]
    assert shelf("[alone]")["fields"] == [{"datasource": None, "name": "alone"}]


def test_shelf_operator_inside_a_name_is_not_an_operator():
    s = shelf("[ds].[none:a/b+c:nk]")
    assert s["operators"] == []
    assert s["fields"] == [{"datasource": "ds", "name": "none:a/b+c:nk"}]


def test_member_values():
    assert member('"East"') == {"raw": '"East"', "type": "string", "value": "East"}
    assert member("%null%")["type"] == "null"
    assert member("#2025-01-01#")["value"] == "2025-01-01"
    # Numbers stay text, so no digit is lost.
    assert member("12345678901234567890")["value"] == "12345678901234567890"
    assert member("true")["value"] is True
    assert member("weird")["type"] == "unknown"
    # Tableau saves a whole real number with a bare point, as in value='3.'.
    assert member("3.") == {"raw": "3.", "type": "number", "value": "3.0"}
    assert member("2.e3")["value"] == "2.0e3"


def test_feature_prefixed_names():
    el = ET.fromstring(
        "<p>"
        "<_.fcp.Feat.false...relation v='old'/>"
        "<_.fcp.Feat.true...relation v='new'/>"
        "<_.fcp.Other.false...thing v='only'/>"
        "<plain _.fcp.Feat.true...type='new' _.fcp.Feat.false...type='old' other='x'/>"
        "</p>")
    children = kids(el)
    assert [(t, c.get("v")) for t, c in children[:2]] == [("relation", "new"), ("thing", "only")]
    assert tag(children[0][1]) == "relation"
    assert attrs(children[2][1]) == {"type": "new", "other": "x"}
