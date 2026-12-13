"""Parser fuzzing (DESIGN.md section 15).

Whatever is done to a workbook, the parser either returns an inventory that
passes its own checks or stops with a catalogue code. It never crashes, and
it never reports a bug. The seeds are fixed, so a failure can be repeated.
"""

import random
import xml.etree.ElementTree as ET

import pytest

from exitkit import loader, parse
from exitkit.errors import StopError

from conftest import WORKBOOKS

SOURCES = ["demo_sales.twb", "demo_mixed.twb"]
JUNK = ["", " ", "]", "[", "[a].[b", "]]", "'", '"', "<", "0", "-1", "true",
        "%null%", "#", "المبيعات", "a" * 300,
        "[Parameters].[x]", "{ FIXED : SUM(", "//", "/*"]


def outcome(path):
    try:
        inv = parse.build_inventory(loader.load(path))
    except StopError:
        return "stop"
    parse.validate_inventory(inv)
    return "ok"


def mutate_tree(root, rng):
    """A change that keeps the XML well-formed, so the parser itself is tested."""
    elements = list(root.iter())
    parents = {child: parent for parent in elements for child in parent}
    for _ in range(rng.randint(1, 6)):
        el = rng.choice(elements)
        action = rng.choice(["drop", "drop_attr", "set_attr", "rename", "copy",
                             "text", "new_attr", "swap"])
        if action == "drop" and el in parents and el in list(parents[el]):
            parents[el].remove(el)
        elif action == "drop_attr" and el.attrib:
            del el.attrib[rng.choice(sorted(el.attrib))]
        elif action == "set_attr" and el.attrib:
            el.set(rng.choice(sorted(el.attrib)), rng.choice(JUNK))
        elif action == "rename":
            el.tag = rng.choice(["zone", "filter", "column", "relation", "mystery",
                                 "groupfilter", "worksheet", "datasource", "pane"])
        elif action == "copy" and el in parents and el in list(parents[el]):
            parents[el].append(el)
        elif action == "text":
            el.text = rng.choice(JUNK)
        elif action == "new_attr":
            el.set(rng.choice(["class", "name", "column", "type", "function", "mystery"]),
                   rng.choice(JUNK))
        elif action == "swap":
            other = rng.choice(elements)
            el.attrib, other.attrib = other.attrib, el.attrib


@pytest.mark.parametrize("source", SOURCES)
def test_well_formed_mutations(source, tmp_path):
    original = (WORKBOOKS / source).read_bytes()
    seen = set()
    for seed in range(400):
        rng = random.Random(f"{source}-tree-{seed}")
        root = ET.fromstring(original)
        mutate_tree(root, rng)
        path = tmp_path / "m.twb"
        path.write_bytes(ET.tostring(root, encoding="utf-8"))
        seen.add(outcome(path))
    assert "ok" in seen      # the mutations are not all rejected at the door


@pytest.mark.parametrize("source", SOURCES)
def test_byte_damage(source, tmp_path):
    original = (WORKBOOKS / source).read_bytes()
    for seed in range(300):
        rng = random.Random(f"{source}-bytes-{seed}")
        data = bytearray(original)
        kind = rng.choice(["cut", "flip", "delete", "insert"])
        if kind == "cut":
            data = data[: rng.randrange(len(data))]
        elif kind == "flip":
            for _ in range(rng.randint(1, 8)):
                data[rng.randrange(len(data))] = rng.randrange(256)
        elif kind == "delete":
            start = rng.randrange(len(data))
            del data[start: start + rng.randint(1, 200)]
        else:
            start = rng.randrange(len(data))
            data[start:start] = bytes(rng.randrange(256) for _ in range(rng.randint(1, 50)))
        path = tmp_path / "b.twb"
        path.write_bytes(bytes(data))
        outcome(path)
