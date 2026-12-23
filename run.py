"""One hunt now, in this process: `uv run python run.py`. See README.md."""

from __future__ import annotations

import asyncio
import sys

from app import build_app
from domain.hunts import has_no_source
from operations.workers import hunt_now


def summary(report: dict) -> str:
    lines = [
        f"{report['repository']} at {report['commit'][:12]}" + (" (the made-up sample)" if report["sample"] else "")
    ]
    if report["not_asked_again"]:
        lines.append(f"Some bugs wait to be asked about again: {report['not_asked_again']}")
    if report["left_out"]:
        lines.append(f"Never looked at (links, submodules or too large to read): {', '.join(report['left_out'])}")
    if report["folder"] is None:
        nothing = "Nothing changed since the last hunt, so there was nothing to do."
        if has_no_source(report):
            nothing = "No source files found, so nothing was hunted in. The lists in domain/code.py say which files count."
        return "\n".join([*lines, nothing])
    lines.append(f"Hunted in: {report['folder']}")
    claims = report["claims"]
    if report["problem"]:
        lines.append(f"No result: {report['problem']}")
    if example := report.get("example"):
        lines.append(f"\nAN EXAMPLE, not a result of this hunt. {example['how']}\nHunted in: {example['folder']}")
        claims = example["claims"]
    lines += [
        f"- {claim['status']}: {claim['title']} ({claim['file']}:{claim['line']})\n  {claim['reason']}"
        for claim in claims
    ]
    if not claims and not report["problem"]:
        lines.append("No bug claimed.")
    lines.append(f"\nFolders still to look at: {len(report['waiting'])}. See it all with `uv run cayu serve --identity-proxy`.")
    return "\n".join(lines)


async def main() -> int:
    async with build_app() as app:
        print(summary(await hunt_now(app)))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
