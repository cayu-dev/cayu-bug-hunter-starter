"""The code that the hunt's tests hunt in (`tests/repository/`), one bug in it, and one false alarm. They are the
tests' own, so nothing here has to change when `sample/` does."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent / "repository"

_BUG = {
    "title": "The first page of every listing is skipped",
    "file": "api/pages.py",
    "function": "page",
    "line": 9,
    "happens": "Page 1 starts at item `size`, so the first `size` items are on no page.",
    "expected": "Page 1 starts at the first item.",
    "path": [
        {"file": "api/pages.py", "line": 9, "code": "start = number * size", "what": "With 1 and 2, start is 2."},
        {"file": "api/pages.py", "line": 12, "code": '"items": items[start : start + size],', "what": "Two are left out."},
    ],
    "reproduction": (
        "python3 - <<'PY'\nfrom api.pages import page\n\nfirst = page(['a', 'b', 'c'], 1, 2)['items']\n"
        "if first != ['a', 'b']:\n    print('BUG: page 1 of a, b, c in twos is', first)\nPY\n"
    ),
}
_FALSE_ALARM = {
    "title": "half_price rounds the wrong way",
    "file": "billing/refunds.py",
    "function": "half_price",
    "line": 4,
    "happens": "Half of 5 is 3.",
    "expected": "Half of 5 is 2.",
    "path": [{"file": "billing/refunds.py", "line": 4, "code": "return -(-amount // 2)", "what": "5 becomes 3."}],
    "reproduction": "",
}


def bug() -> dict[str, Any]:
    return copy.deepcopy(_BUG)


def false_alarm() -> dict[str, Any]:
    return copy.deepcopy(_FALSE_ALARM)


def files() -> dict[str, bytes]:
    return {
        path.relative_to(ROOT).as_posix(): path.read_bytes()
        for path in ROOT.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }
