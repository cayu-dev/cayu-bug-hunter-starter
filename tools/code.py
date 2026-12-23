"""The model's three tools: read the code, search it, and run a script on a copy of it."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from cayu import Tool, ToolEffect, ToolResult, ToolSpec
from cayu.runners import IsolatedBackendRegistry
from cayu.runtime import ExecutionProfileBehaviorIdentity
from cayu.tools import terminal_payload_limit

from domain.code import Code
from integrations.sandbox import run_script

# The code each running session may look at, by session id. A hunt opens it before the session
# starts, so the model can't choose another repository or commit.
_OPEN: dict[str, Code] = {}


@contextmanager
def open_code(session_id: str, code: Code) -> Iterator[None]:
    _OPEN[session_id] = code
    try:
        yield
    finally:
        _OPEN.pop(session_id, None)


def _not_open() -> ToolResult:
    return ToolResult(content="No code is open in this conversation. A hunt opens it.", is_error=True)


def _fit(lines: list[str], spec: ToolSpec) -> int:
    """How many of the lines fit in one result, counted as Cayu stores them: as JSON text."""

    # The last 4 KB are for the fields around the text and the note on what is left.
    room = terminal_payload_limit(spec.max_terminal_payload_bytes) - 4096
    for count, line in enumerate(lines):
        room -= len(json.dumps(line)) + 2
        if room < 0:
            return count
    return len(lines)


class ReadCode(Tool):
    spec = ToolSpec(
        name="read_code",
        description="Read a file with line numbers, or list the files under a folder. An empty path lists every file.",
        effect=ToolEffect.NONE,
        input_schema={
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "from_line": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Where to start. The first line if left out.",
                },
            },
            "required": ["path"],
            "additionalProperties": False,
        },
        execution_profile_identity=ExecutionProfileBehaviorIdentity(
            name="bug_hunter.read_code", behavior_version="1", implementation_version="1"
        ),
        max_terminal_payload_bytes=65536,
    )

    def __init__(self, default: Code | None = None) -> None:
        self._default = default

    async def run(self, ctx: Any, args: dict[str, Any]) -> ToolResult:
        code = _OPEN.get(ctx.session_id, self._default)
        if code is None:
            return _not_open()
        path, start = args["path"].strip("/").removeprefix("./"), args.get("from_line", 1)
        lines = code.lines(path)
        if lines is not None:
            shown = [f"{n}\t{line}" for n, line in enumerate(lines, 1)]
        elif path in code.files:
            return ToolResult(content=f"{path} isn't text.")
        else:
            folder = "" if path in ("", ".") else f"{path}/"
            shown = [name for name in sorted(code.files) if name.startswith(folder)]
            if not shown:
                return ToolResult(content=f"There is no file or folder {path}.", is_error=True)
        shown = shown[start - 1 :]
        count = _fit(shown, self.spec)
        if shown and not count:
            return ToolResult(content=f"Line {start} is too long to show. Use run_code to look at it.", is_error=True)
        more = f"\n(More follows. Read on with from_line={start + count}.)" if count < len(shown) else ""
        return ToolResult(content="\n".join(shown[:count]) + more or "(Empty.)")


class SearchCode(Tool):
    spec = ToolSpec(
        name="search_code",
        description="Find every line that contains some text, exactly as written, in all files or under one folder.",
        effect=ToolEffect.NONE,
        input_schema={
            "type": "object",
            "properties": {"text": {"type": "string", "minLength": 1}, "folder": {"type": "string"}},
            "required": ["text"],
            "additionalProperties": False,
        },
        execution_profile_identity=ExecutionProfileBehaviorIdentity(
            name="bug_hunter.search_code", behavior_version="1", implementation_version="1"
        ),
        max_terminal_payload_bytes=65536,
    )

    def __init__(self, default: Code | None = None) -> None:
        self._default = default

    async def run(self, ctx: Any, args: dict[str, Any]) -> ToolResult:
        code = _OPEN.get(ctx.session_id, self._default)
        if code is None:
            return _not_open()
        folder = args.get("folder", "").strip("/")
        found = [
            f"{path}:{n}: {line.strip()}"
            for path in sorted(code.files)
            if folder in ("", ".") or path.startswith(f"{folder}/")
            for n, line in enumerate(code.lines(path) or [], 1)
            if args["text"] in line
        ]
        if not found:
            return ToolResult(content="Nothing contains that text.")
        count = _fit(found, self.spec)
        more = (
            f"\n({len(found) - count} more matches aren't shown. Search one folder, or for longer text.)"
            if count < len(found)
            else ""
        )
        return ToolResult(content="\n".join(found[:count]) + more)


class RunCode(Tool):
    spec = ToolSpec(
        name="run_code",
        description=(
            "Run a bash script from the root of a fresh copy of the repository, in a sandbox with no network. "
            "Nothing is kept from one run to the next."
        ),
        # It changes nothing outside a sandbox that is thrown away.
        effect=ToolEffect.NONE,
        input_schema={
            "type": "object",
            "properties": {"script": {"type": "string", "minLength": 1}},
            "required": ["script"],
            "additionalProperties": False,
        },
        execution_profile_identity=ExecutionProfileBehaviorIdentity(
            name="bug_hunter.run_code", behavior_version="1", implementation_version="1"
        ),
        max_terminal_payload_bytes=65536,
    )

    def __init__(self, default: Code | None = None, sandboxes: IsolatedBackendRegistry | None = None) -> None:
        self._default = default
        self._sandboxes = sandboxes

    async def run(self, ctx: Any, args: dict[str, Any]) -> ToolResult:
        code = _OPEN.get(ctx.session_id, self._default)
        if code is None:
            return _not_open()
        done = await run_script(code.files, args["script"], self._sandboxes)
        if done.problem:
            return ToolResult(content=f"{done.problem}\nTrace the code by reading it instead.", is_error=True)
        ended = "It didn't finish." if done.exit_code is None else f"Exit code {done.exit_code}."
        lines = done.output.split("\n")
        count = _fit(lines, self.spec)
        more = "\n(The output was longer; the rest isn't shown.)" if count < len(lines) else ""
        return ToolResult(content=f"{ended}\n" + "\n".join(lines[:count]) + more)
