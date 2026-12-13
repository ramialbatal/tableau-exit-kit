import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WORKBOOKS = ROOT / "tests" / "workbooks"
GOLDEN = ROOT / "tests" / "golden"

sys.path.insert(0, str(ROOT / "skill" / "scripts"))


@pytest.fixture
def demo_sales() -> Path:
    return WORKBOOKS / "demo_sales.twb"


@pytest.fixture
def demo_mixed() -> Path:
    return WORKBOOKS / "demo_mixed.twb"


@pytest.fixture
def sales_ds() -> Path:
    return WORKBOOKS / "Sales_DS.tds"


@pytest.fixture
def make_package(tmp_path):
    """Build a .twbx-style zip from {name: bytes}."""
    def make(files: dict, name: str = "book.twbx") -> Path:
        path = tmp_path / name
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
            for member, data in files.items():
                zf.writestr(member, data)
        return path
    return make
