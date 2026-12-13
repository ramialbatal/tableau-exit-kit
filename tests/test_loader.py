"""Damaged and hostile files produce a stop message, never a crash."""

import zipfile

import pytest

from exitkit import loader
from exitkit.errors import StopError

GOOD = b"<workbook version='18.1'><worksheets/></workbook>"


def stop_code(path, **kw):
    with pytest.raises(StopError) as e:
        loader.load(path, **kw)
    return e.value.code


def test_plain_workbook(tmp_path):
    p = tmp_path / "a.twb"
    p.write_bytes(GOOD)
    loaded = loader.load(p)
    assert loaded.kind == "workbook" and loaded.packaged is False
    assert loaded.sha256.startswith("sha256:")


def test_byte_order_mark_is_accepted(tmp_path):
    p = tmp_path / "a.twb"
    p.write_bytes(b"\xef\xbb\xbf" + GOOD)
    assert loader.load(p).kind == "workbook"


def test_missing_file(tmp_path):
    assert stop_code(tmp_path / "nope.twb") == "TEK-S001"


@pytest.mark.parametrize("data", [b"", b"hello, not xml", b"\x00\x01\x02\x03\x04", b"%PDF-1.7"])
def test_not_a_workbook(tmp_path, data):
    p = tmp_path / "a.twb"
    p.write_bytes(data)
    assert stop_code(p) == "TEK-S002"


@pytest.mark.parametrize("data", [
    b"<workbook><worksheets>",                       # cut short
    b"<workbook><a></b></workbook>",                 # tags do not match
    b"<workbook attr=novalue></workbook>",
    b"<workbook>\x00</workbook>",
])
def test_damaged_xml(tmp_path, data):
    p = tmp_path / "a.twb"
    p.write_bytes(data)
    assert stop_code(p) == "TEK-S005"


def test_other_xml_is_refused(tmp_path):
    p = tmp_path / "a.twb"
    p.write_bytes(b"<html><body/></html>")
    assert stop_code(p) == "TEK-S008"


def test_entity_expansion_is_refused(tmp_path):
    p = tmp_path / "a.twb"
    p.write_bytes(b"""<?xml version="1.0"?>
<!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;&lol;">]>
<workbook>&lol2;</workbook>""")
    assert stop_code(p) == "TEK-S006"


def test_external_entity_is_refused(tmp_path):
    p = tmp_path / "a.twb"
    p.write_bytes(b"""<?xml version="1.0"?>
<!DOCTYPE w [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>
<workbook>&xxe;</workbook>""")
    assert stop_code(p) == "TEK-S006"


def test_too_large(tmp_path):
    p = tmp_path / "a.twb"
    p.write_bytes(GOOD)
    assert stop_code(p, limits=loader.Limits(max_xml_bytes=10)) == "TEK-S007"


def test_too_deep(tmp_path):
    p = tmp_path / "a.twb"
    p.write_bytes(b"<workbook>" + b"<a>" * 50 + b"</a>" * 50 + b"</workbook>")
    assert stop_code(p, limits=loader.Limits(max_depth=20)) == "TEK-S007"


# --- packaged files -----------------------------------------------------------

def test_package(make_package):
    p = make_package({"book.twb": GOOD, "Data/Extracts/x.hyper": b"not opened",
                      "Image/logo.png": b"png"})
    loaded = loader.load(p)
    assert loaded.packaged is True
    assert loaded.embedded_files == [
        {"name": "Data/Extracts/x.hyper", "size": 10, "kind": "extract"},
        {"name": "Image/logo.png", "size": 3, "kind": "image"},
    ]


def test_package_without_a_workbook(make_package):
    assert stop_code(make_package({"readme.txt": b"hi"})) == "TEK-S004"


def test_package_with_two_workbooks(make_package):
    assert stop_code(make_package({"a.twb": GOOD, "b.twb": GOOD})) == "TEK-S004"


@pytest.mark.parametrize("member", ["../evil.twb", "/abs/evil.twb", "a/../../evil.twb"])
def test_package_with_unsafe_paths(make_package, member):
    assert stop_code(make_package({member: GOOD})) == "TEK-S003"


def test_package_xml_too_large(make_package):
    p = make_package({"book.twb": b"<workbook>" + b" " * 5000 + b"</workbook>"})
    assert stop_code(p, limits=loader.Limits(max_xml_bytes=1000)) == "TEK-S007"


def test_package_too_many_files(make_package):
    p = make_package({f"f{i}.txt": b"" for i in range(20)} | {"book.twb": GOOD})
    assert stop_code(p, limits=loader.Limits(max_zip_entries=5)) == "TEK-S007"


def test_truncated_package(make_package, tmp_path):
    whole = make_package({"book.twb": GOOD * 50}).read_bytes()
    p = tmp_path / "cut.twbx"
    p.write_bytes(whole[: len(whole) // 2])
    assert stop_code(p) == "TEK-S003"


def test_package_with_corrupt_member(make_package, tmp_path):
    raw = bytearray(make_package({"book.twb": GOOD * 200}).read_bytes())
    for i in range(40, 60):          # damage the compressed data, keep the directory
        raw[i] ^= 0xFF
    p = tmp_path / "bad.twbx"
    p.write_bytes(bytes(raw))
    assert stop_code(p) in ("TEK-S003", "TEK-S005", "TEK-S008")


def test_nothing_is_written_next_to_the_package(make_package, tmp_path):
    before = set(tmp_path.iterdir())
    p = make_package({"book.twb": GOOD, "Data/x.hyper": b"data"})
    loader.load(p)
    assert set(tmp_path.iterdir()) == before | {p}
    assert zipfile.is_zipfile(p)
