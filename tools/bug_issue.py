"""The agent's one effect: a GitHub issue for a bug a person approved. The model never has this tool."""

from __future__ import annotations

from typing import Any

from cayu import Tool, ToolEffect, ToolResult, ToolSpec
from cayu.connectors.github import GitHubClient, Marker, file_issue_once
from cayu.runtime import ExecutionProfileBehaviorIdentity

from integrations.github import github_client


class OpenBugIssue(Tool):
    spec = ToolSpec(
        name="open_bug_issue",
        description="Open a GitHub issue for one bug.",
        # The issue carries a hidden marker, so a repeat finds it instead of opening another.
        effect=ToolEffect.IDEMPOTENT,
        input_schema={
            "type": "object",
            "properties": {
                "repository": {"type": "string", "minLength": 1},
                "title": {"type": "string", "minLength": 1},
                "body": {"type": "string", "minLength": 1},
                "bug": {"type": "string", "minLength": 1},
                "file": {"type": "string", "minLength": 1},
                "function": {"type": "string"},
                "file_version": {"type": "string", "minLength": 1},
            },
            "required": ["repository", "title", "body", "bug", "file", "function", "file_version"],
            "additionalProperties": False,
        },
        execution_profile_identity=ExecutionProfileBehaviorIdentity(
            name="bug_hunter.open_bug_issue", behavior_version="1", implementation_version="1"
        ),
        # One line with a link; Cayu reserves at least this much for any tool.
        max_terminal_payload_bytes=65536,
    )

    def __init__(self, github: GitHubClient | None = None) -> None:
        self._github = github

    async def problem(self) -> str | None:
        """Why this can't write to GitHub now. On Cayu Cloud a client exists with nothing
        connected, so only asking who it is shows whether it works."""

        github = self._github or github_client()
        if github is None:
            return "GitHub isn't connected. Set GITHUB_TOKEN."
        try:
            await github.login()
        except Exception as error:  # Each way of connecting fails in its own way.
            return f"GitHub didn't accept the connection: {error}"
        return None

    async def run(self, ctx: Any, args: dict[str, Any]) -> ToolResult:
        github = self._github or github_client()
        if github is None:
            return ToolResult(content="GitHub isn't connected. Set GITHUB_TOKEN.", is_error=True)
        written = await file_issue_once(
            github, args["repository"], args["title"], args["body"], Marker(args["bug"]), login=await github.login()
        )
        return ToolResult(content=f"Opened {written.url}", structured={"url": written.url, "number": written.number})
