"""What the tests share: a stand-in for the sandbox, and an app with a scripted model."""

from __future__ import annotations

import tempfile
from contextlib import asynccontextmanager

import pytest
from cayu.approvals import HumanReviewContext, ToolApprovalRequest
from cayu.evals import ScriptedModelProvider, scripted_structured_output
from cayu.runners import IsolatedBackendRegistry, LocalRunner
from cayu.sessions import InMemorySessionStore
from cayu.tasks import InMemoryTaskStore

from app import build_app
from domain import code
from planted import ROOT
from tools.bug_issue import OpenBugIssue


@pytest.fixture(autouse=True)
def _no_settings(monkeypatch):
    """The developer's own settings never reach a test."""

    for name in (
        "BUG_HUNTER_REPOSITORY", "BUG_HUNTER_SANDBOX_IMAGE", "BUG_HUNTER_MONTHLY_BUDGET_USD", "CAYU_PROVIDER",
        "GITHUB_TOKEN", "GITHUB_APP_ID", "GITHUB_APP_PRIVATE_KEY",
    ):  # fmt: skip
        monkeypatch.delenv(name, raising=False)
    # Nor does what you skip in your own code: the tests hunt in Python files in these folders.
    monkeypatch.setattr(code, "SKIPPED_PATHS", ())
    monkeypatch.setattr(code, "SKIPPED_FOLDERS", code.SKIPPED_FOLDERS - {"api", "billing", "shipping", "stock"})
    monkeypatch.setattr(code, "SOURCE_SUFFIXES", code.SOURCE_SUFFIXES | {".py"})


@pytest.fixture
def project(monkeypatch):
    """With no repository set, the code hunted in is `tests/repository/` (planted.py) and not `sample/`."""

    monkeypatch.setattr("sample.source.ROOT", ROOT)


@pytest.fixture
def here() -> IsolatedBackendRegistry:
    """Runs scripts in a temporary folder of this machine, for the project's own sample only.
    tests/test_sandbox.py tests the real sandbox."""

    @asynccontextmanager
    async def opener(context):
        with tempfile.TemporaryDirectory() as folder:
            yield LocalRunner(folder)

    registry = IsolatedBackendRegistry()
    registry.register("docker", opener)
    return registry


@pytest.fixture
def make_app():
    """An app whose model gives these answers, one per session, in order."""

    def make(answers, github=None, **options):
        replies = answers if options.pop("raw", False) else [scripted_structured_output(a) for a in answers]
        # A provider's real name gives its calls that provider's prices.
        provider = ScriptedModelProvider(replies, name=options.pop("provider_name", "scripted"))
        app = build_app(
            provider=provider,
            session_store=options.pop("session_store", None) or InMemorySessionStore(),
            task_store=options.pop("task_store", None) or InMemoryTaskStore(),
            bug_issue=OpenBugIssue(github.client()) if github else None,
            **options,
        )
        return app, provider

    return make


@pytest.fixture
def shown():
    """What a person sees in the Inbox before they decide."""

    async def inspect(app, session_id):
        reader = HumanReviewContext(recipient="person", purpose="approvals")
        return await app.inspect_human_review(session_id, context=reader)

    return inspect


@pytest.fixture
def answer(shown):
    """A person's answer to one question."""

    async def decide(app, session_id, decision, reason=None):
        asked = await app.read_tool_call_proposal(session_id)
        names = ("session_id", "approval_id", "tool_round_id", "tool_call_id")
        request = ToolApprovalRequest(
            **{name: getattr(asked, name) for name in names},
            decision=decision,
            reason=reason,
            review_reference=(await shown(app, session_id)).reference,
        )
        async for _ in app.resolve_tool_approval(request):
            pass

    return decide
