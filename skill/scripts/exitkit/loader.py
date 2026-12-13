"""Open a Tableau file safely (DESIGN.md section 11).

Accepts .twb and .tds (XML) and .twbx and .tdsx (a zip holding the XML).
Nothing is extracted to disk and nothing is executed. Embedded extracts and
images are listed by name and size only. They are never opened.
"""

from __future__ import annotations

import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from defusedxml import ElementTree as SafeET
from defusedxml.common import DefusedXmlException

from .canon import sha256_file
from .errors import StopError

ZIP_MAGIC = b"PK\x03\x04"
XML_SUFFIXES = (".twb", ".tds")


@dataclass(frozen=True)
class Limits:
    max_xml_bytes: int = 200 * 1024 * 1024
    max_zip_entries: int = 10_000
    max_depth: int = 200


@dataclass
class Loaded:
    kind: str                 # "workbook" | "datasource"
    root: object              # xml.etree Element
    file_name: str
    sha256: str
    packaged: bool
    embedded_files: list = field(default_factory=list)


def _embedded_kind(name: str) -> str:
    suffix = PurePosixPath(name).suffix.lower()
    if suffix in (".hyper", ".tde"):
        return "extract"
    if suffix in (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".svg"):
        return "image"
    return "other"


def _read_package(path: Path, limits: Limits) -> tuple[bytes, list]:
    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as e:
        raise StopError("TEK-S003", type(e).__name__) from None
    with zf:
        infos = zf.infolist()
        if len(infos) > limits.max_zip_entries:
            raise StopError("TEK-S007", "too many files in the package")
        documents, embedded = [], []
        for info in infos:
            name = info.filename
            parts = PurePosixPath(name.replace("\\", "/")).parts
            if name.startswith(("/", "\\")) or ".." in parts or (parts and ":" in parts[0]):
                raise StopError("TEK-S003", "a file in the package has an unsafe path")
            if info.is_dir():
                continue
            if name.lower().endswith(XML_SUFFIXES):
                documents.append(info)
            else:
                embedded.append({"name": name, "size": info.file_size,
                                 "kind": _embedded_kind(name)})
        if len(documents) != 1:
            raise StopError("TEK-S004", f"found {len(documents)}")
        try:
            # A bounded read, whatever size the zip header claims.
            with zf.open(documents[0]) as f:
                data = f.read(limits.max_xml_bytes + 1)
        except (zipfile.BadZipFile, zlib.error, OSError, RuntimeError, EOFError,
                ValueError, NotImplementedError) as e:
            raise StopError("TEK-S003", type(e).__name__) from None
    if len(data) > limits.max_xml_bytes:
        raise StopError("TEK-S007", "the XML inside the package is too large")
    embedded.sort(key=lambda e: e["name"])
    return data, embedded


def _depth(root) -> int:
    deepest, stack = 0, [(root, 1)]
    while stack:
        el, d = stack.pop()
        deepest = max(deepest, d)
        stack.extend((c, d + 1) for c in el)
    return deepest


def load(path: Path, limits: Limits = Limits()) -> Loaded:
    path = Path(path)
    try:
        with path.open("rb") as f:
            magic = f.read(4)
        size = path.stat().st_size
    except OSError as e:
        raise StopError("TEK-S001", type(e).__name__) from None

    packaged = magic == ZIP_MAGIC
    if packaged:
        data, embedded = _read_package(path, limits)
    else:
        if size > limits.max_xml_bytes:
            raise StopError("TEK-S007", "the file is too large")
        try:
            data = path.read_bytes()
        except OSError as e:
            raise StopError("TEK-S001", type(e).__name__) from None
        embedded = []
        if not data[:256].lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"<"):
            raise StopError("TEK-S002")

    try:
        root = SafeET.fromstring(data, forbid_dtd=True, forbid_entities=True,
                                 forbid_external=True)
    except DefusedXmlException as e:
        raise StopError("TEK-S006", type(e).__name__) from None
    except (SafeET.ParseError, ValueError, RecursionError, MemoryError) as e:
        raise StopError("TEK-S005", type(e).__name__) from None

    if _depth(root) > limits.max_depth:
        raise StopError("TEK-S007", "the XML is nested too deeply")
    if root.tag not in ("workbook", "datasource"):
        raise StopError("TEK-S008")

    return Loaded(kind=root.tag, root=root, file_name=path.name,
                  sha256=sha256_file(path), packaged=packaged,
                  embedded_files=embedded)
