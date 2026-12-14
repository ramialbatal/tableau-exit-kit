import json

import census as cli

from conftest import WORKBOOKS


def test_census_counts(tmp_path, capsys):
    (tmp_path / "broken.twb").write_text("<workbook><worksheets>")
    assert cli.main([str(WORKBOOKS), str(tmp_path / "broken.twb"), "--out", str(tmp_path)]) == 0
    capsys.readouterr()
    c = json.loads((tmp_path / "census.json").read_text())
    assert c["workbooks"] == {"total": 3, "read": 2, "stopped": 1}
    assert c["stops"] == {"TEK-S005": 1}
    assert c["worksheets"] == {"flagged": 7, "ok": 6, "empty": 1}
    # One code alone keeps each of these sheets from migrating.
    assert c["sole_blocker"]["TEK-F020"] == 2     # Running Total, and Top Countries now that its Top 5 migrates
    assert c["sole_blocker"]["TEK-F001"] == 1
    assert c["details"]["TEK-F001 feature-from-the-future"] == 1
    assert c["datasource_traits"]["published"] == 1
    assert c["datasource_traits"]["relationships"] == 1


def test_census_holds_no_names(tmp_path, capsys):
    cli.main([str(WORKBOOKS), "--out", str(tmp_path)])
    capsys.readouterr()
    text = (tmp_path / "census.json").read_text()
    for name in ("Sales by Region", "Overview", "Calculation_1001", "demo-project",
                 "federated.demo0001", "Profit Ratio", "mystery-setting-value"):
        assert name not in text
