"""What a claim is, and the checks on it that need no judgement. No I/O."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from domain.code import Code, is_source

# A script that shows a bug prints a line starting with this when it sees the wrong behaviour.
SHOWN = "BUG:"
# Characters of known bugs in one question: about 50,000 tokens at four characters each, a quarter of
# a 200,000-token context window. It also holds the longest issue GitHub allows, 65,536 characters.
BATCH = 200_000


def _object(**properties: Any) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def _text(description: str) -> dict[str, str]:
    return {"type": "string", "description": description}


def _path() -> dict[str, Any]:
    return {
        "type": "array",
        "description": "The way through the code from an input that can happen to the wrong result, in order.",
        "items": _object(
            file=_text("The file's path in the repository."),
            line={"type": "integer", "minimum": 1},
            code=_text("That line of code, copied exactly."),
            what=_text("What happens there, with the values."),
        ),
    }


def _script() -> dict[str, str]:
    return _text(
        "A bash script, run from the repository's root in a fresh copy of it, that prints a line starting "
        f"with '{SHOWN}' and what it saw when the behaviour is wrong, and no such line when it is right. "
        "Empty if the code can't be run."
    )


def claims_schema() -> dict[str, Any]:
    """The finder's answer."""

    claim = _object(
        title=_text("One line."),
        file=_text("The file to fix, by its path in the repository."),
        function=_text("The name alone of the function or method to fix. Empty for code outside any."),
        line={"type": "integer", "minimum": 1},
        happens=_text("What the code does now."),
        expected=_text("What it should do, and what in the repository says so."),
        path=_path(),
        reproduction=_script(),
    )
    return _object(claims={"type": "array", "items": claim}, read=_text("One sentence: what you looked at."))


def verdict_schema() -> dict[str, Any]:
    """The answer of the session that tries to disprove a claim."""

    return _object(
        verdict={"type": "string", "enum": ["real", "not_real", "unsure"]},
        reason=_text("Why, in one to three sentences."),
        path=_path(),
        reproduction=_script(),
    )


def matches_schema() -> dict[str, Any]:
    """Which claims are known bugs."""

    match = _object(claim={"type": "integer", "minimum": 1}, known=_text("Its id, copied exactly."))
    return _object(
        matches={
            "type": "array",
            "description": "One entry for each claim that is the same bug as something known. None otherwise.",
            "items": match,
        }
    )


def function_name(name: str) -> str:
    """`Basket.add()` and `Basket::add` are both `add`."""

    words = re.findall(r"[\w$]+", name)
    return words[-1] if words else ""


def problem_with(claim: dict[str, Any], code: Code) -> str | None:
    """Why a claim can't be about this code, before any model or sandbox is spent on it."""

    lines = code.lines(claim["file"])
    if lines is None:
        return f"There is no text file {claim['file']} in the repository."
    if not is_source(claim["file"]):
        return f"Nothing is reported about {claim['file']}: it is among what isn't hunted in (domain/code.py)."
    if claim["line"] > len(lines):
        return f"{claim['file']} has no line {claim['line']}."
    name = function_name(claim["function"])
    if name and not _names(name, "\n".join(lines)):
        return f"{claim['file']} has nothing named {name}."
    return None


def bug_id(repository: str, claim: dict[str, Any]) -> str:
    """A bug's name: the function it is in. Titles and line numbers change from one hunt to the
    next; this doesn't, so an answered bug is never raised again under other words."""

    named = "\0".join((repository.lower(), claim["file"], function_name(claim["function"])))
    return f"bug-{hashlib.sha256(named.encode()).hexdigest()[:24]}"


def exact_path(path: list[dict[str, Any]], code: Code) -> tuple[list[dict[str, Any]], str | None]:
    """The path with each step's line number corrected to where its code really is, or why it
    isn't an exact path through this code."""

    if not path:
        return [], "It names no path through the code."
    steps = []
    for step in path:
        quoted = step["code"].strip()
        lines = code.lines(step["file"]) or []
        found = [n for n, line in enumerate(lines, 1) if quoted and quoted == line.strip()]
        if not found:
            return [], f"{step['file']} has no line `{quoted}`, which its path quotes."
        steps.append({**step, "code": quoted, "line": min(found, key=lambda n: abs(n - step["line"]))})
    return steps, None


def shown_by(output: str) -> str | None:
    """What a reproduction says it saw, or None when it didn't show the bug."""

    return next((line.strip() for line in output.splitlines() if line.strip().startswith(SHOWN)), None)


def mentions(claim: dict[str, Any], text: str) -> bool:
    """Whether an issue's text names the claim's file or function."""

    names = [claim["file"].rsplit("/", 1)[-1], function_name(claim["function"])]
    return any(name and _names(name, text) for name in names)


def _names(name: str, text: str) -> bool:
    """Whether a text has the whole name, not only as a part of a longer one."""

    return re.search(rf"(?<![\w$]){re.escape(name)}(?![\w$])", text) is not None


def in_batches(known: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Known bugs in parts that each fit one question, so a long list is read whole."""

    batches: list[list[dict[str, Any]]] = []
    room = 0
    for item in known:
        size = len(json.dumps(item))
        if size > room:
            batches.append([])
            room = BATCH
        batches[-1].append(item)
        room -= size
    return batches
