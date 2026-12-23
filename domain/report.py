"""The text of a proposed issue. No I/O."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

from cayu.connectors.github import plain_text

from domain.code import Code


def fenced(text: str, language: str = "") -> str:
    """A code block that the text can't close, or hide a comment in."""

    text = text.replace("<!--", "<! --")
    longest = max((len(run) for run in re.findall(r"`{3,}", text)), default=2)
    fence = "`" * max(3, longest + 1)
    return f"{fence}{language}\n{text.rstrip()}\n{fence}"


def issue_body(claim: dict[str, Any], code: Code) -> str:
    """A claim that survived, for the people who own the code."""

    def place(file: str, line: int) -> str:
        return f"[`{file}:{line}`](https://github.com/{code.repository}/blob/{code.commit}/{quote(file)}#L{line})"

    # The model wrote these after reading strangers' code, so they must not mention anyone.
    happens, expected, reason = (plain_text(claim[name]) for name in ("happens", "expected", "reason"))
    proof = claim["proof"]
    parts = [
        f"**What happens.** {happens}",
        f"**What should happen.** {expected}",
        f"**Where.** {place(claim['file'], claim['line'])}",
    ]
    if proof["path"]:
        steps = []
        for number, step in enumerate(proof["path"], 1):
            what = plain_text(f"`{step['code']}`: {step['what']}")
            steps.append(f"{number}. {place(step['file'], step['line'])} {what}")
        parts.append("**The path through the code**\n\n" + "\n".join(steps))
    if proof["ran"]:
        parts.append("**To reproduce**, from the repository's root:\n\n" + fenced(proof["script"], "bash"))
        parts.append("It printed:\n\n" + fenced(proof["output"]))
    else:
        parts.append(f"Nobody has run this: {plain_text(proof['not_run'])}")
    parts.append(f"**A second look.** {reason}")
    parts.append(
        f"_Found by an automated bug hunt at commit {code.commit[:12]}, checked by a second session that tried "
        "to disprove it, and approved by a person._"
    )
    return "\n\n".join(parts)
