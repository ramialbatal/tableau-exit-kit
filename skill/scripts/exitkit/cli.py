"""What every pipeline script does the same way: one JSON object on stdout,
and an exit code that says ok, stop or bug."""

from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path

from .errors import BugError, StopError, describe

EXIT_OK = 0
EXIT_USAGE = 2      # set by argparse
EXIT_STOP = 3
EXIT_BUG = 4


def finish(work) -> int:
    """Run work(), print its result, return the exit code."""
    try:
        result, code = work(), EXIT_OK
    except StopError as e:
        result, code = {"status": "stop", **describe(e.code, e.detail)}, EXIT_STOP
    except BugError as e:
        result, code = {"status": "bug", **describe(e.code, e.detail)}, EXIT_BUG
    except Exception as e:  # noqa: BLE001 - anything unexpected is a bug in the skill
        traceback.print_exc(file=sys.stderr)
        result, code = {"status": "bug", **describe("TEK-B001", type(e).__name__)}, EXIT_BUG
    print(json.dumps(result, sort_keys=True))
    return code


def read_json(path: Path, what: str):
    """A file written by an earlier step. Missing or damaged is a stop."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as e:
        raise StopError("TEK-S010", f"{what}: {type(e).__name__}") from None
