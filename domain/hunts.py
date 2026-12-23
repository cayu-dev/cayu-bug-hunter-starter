"""What a hunt saves: the page shows it, and the next hunt continues from it. No I/O."""

from __future__ import annotations

from typing import Any

from domain.claims import claims_schema
from domain.code import looked


def new_report(repository: str, commit: str, sample: bool) -> dict[str, Any]:
    """Everything a hunt saves, before it found anything."""

    return {
        "repository": repository, "commit": commit, "sample": sample, "folder": None, "read": None, "problem": None,
        "claims": [], "left_out": [], "waiting": [], "looked_at": {}, "let_go": {}, "not_asked_again": None,
    }  # fmt: skip


def has_no_source(report: dict[str, Any]) -> bool:
    """Whether the hunt found no file to hunt in. Otherwise it looked at a folder, or remembers those it looked at."""

    return report["folder"] is None and not report["looked_at"]


def is_readable(saved: dict[str, Any]) -> bool:
    """Whether this version of the agent saved it. One saved before `new_report` or a claim got another field counts
    as no hunt at all, so nothing has to be converted: the next hunt starts from the beginning."""

    for name, empty in new_report("", "", False).items():
        if name not in saved or (empty is not None and not isinstance(saved[name], type(empty))):
            return False
    claim = {*claims_schema()["properties"]["claims"]["items"]["properties"], "bug", "status", "reason"}
    seen = looked({}, {"a": ""}, "a", finished=True)["a"].keys()
    return all(claim <= one.keys() for one in saved["claims"]) and all(seen <= s.keys() for s in saved["looked_at"].values())
