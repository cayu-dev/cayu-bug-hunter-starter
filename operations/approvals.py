"""Asking a person about a bug, once. Cayu's own record of the question is the only record kept."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from cayu import CayuApp
from cayu.approvals import ToolCallProposalStatus
from cayu.session_metadata import MAX_SESSION_TITLE_LENGTH
from cayu.sessions import Session, SessionQuery, SessionStatus

from agents.agent import AGENT
from configuration.bug_hunter import monthly_budget
from tools.bug_issue import OpenBugIssue

# How each proposal that stands is told: it waits for a person, is being carried out, or was
# answered. One that ended in any other way (it failed, expired, was blocked or closed) was never
# answered, so it is made again under the next id.
STANDS = {
    "pending_approval": "waiting for an answer",
    "unsettled": "approved, being opened",
    "completed": "approved",
    "denied": "denied",
}


@dataclass(frozen=True)
class Proposal:
    """The latest time a person was asked about one bug."""

    session_id: str
    status: str
    reason: str | None
    issue: str | None
    # Why approving it would be refused now, such as after the tool changed. Denying still works.
    refusal: str | None
    # It was approved, but its session ended before the issue was confirmed and won't go on.
    abandoned: bool
    # Cayu stopped before it asked anyone, as it does once the budget is spent.
    never_asked: bool
    # The day and the budget it was asked under. None if an older version asked, which didn't note it.
    budget: str | None
    # The hunt that asked.
    hunt: str
    # What `open_bug_issue` was, or will be, called with.
    arguments: dict[str, Any]

    @property
    def stands(self) -> bool:
        # One that this version can't carry out could only be declined, and that would bury the bug.
        # One whose process ended half-way never finishes; the issue's marker keeps a repeat single.
        ended = self.refusal is not None or self.abandoned or self.never_asked
        return self.status in STANDS and not ended

    @property
    def ask_again(self) -> bool:
        """Whether to ask once more: not what the budget stopped, until it or the day changes.
        Each try is a session, and one under the same spent budget is only refused again."""

        return not self.stands and not (self.never_asked and self.budget == this_budget())

    @property
    def said(self) -> str:
        """The answer and its reason, for a proposal that stands."""

        return f"{STANDS[self.status]}: {self.reason}" if self.reason else STANDS[self.status]


def this_budget() -> str:
    return f"{datetime.now(UTC).date()} {monthly_budget()}"


async def _read(app: CayuApp, session_id: str) -> Proposal | None:
    outcome = await app.read_tool_call_proposal(session_id)
    if outcome is None:
        return None
    session = await app.session_store.load(session_id)
    assert session is not None  # Its outcome was just read.
    issue = outcome.result.structured if outcome.result is not None else None
    unsettled = outcome.status is ToolCallProposalStatus.UNSETTLED
    return Proposal(
        session_id=session_id,
        status=outcome.status.value,
        reason=outcome.reason,
        issue=(issue or {}).get("url"),
        refusal=outcome.approval_refusal,
        abandoned=unsettled and outcome.abandoned,
        never_asked=unsettled and outcome.approval_id is None,
        budget=session.metadata.get("budget"),
        hunt=session.metadata["hunt"],
        arguments=session.metadata["asked"],
    )


async def latest(app: CayuApp, bug: str, besides: str | None = None) -> tuple[Proposal | None, str]:
    """The last proposal for a bug, leaving out those of one hunt, and the id the next one would have."""

    found, session_id, attempt = None, bug, 1
    while (proposal := await _read(app, session_id)) is not None:
        found, attempt = found if proposal.hunt == besides else proposal, attempt + 1
        session_id = f"{bug}-{attempt}"
    return found, session_id


def _text(proposal: Proposal) -> tuple[str, str]:
    """What makes two questions the same, even when what else a yes does was decided anew."""

    return proposal.arguments["title"], proposal.arguments["body"]


async def followed(app: CayuApp, bug: str, session_id: str) -> tuple[Proposal | None, bool]:
    """One question, or the last time the same one was asked again, and whether another question
    about that function came after it. A bug's id names a function, which can have had two."""

    found, later = None, False
    current, attempt = bug, 1
    while (proposal := await _read(app, current)) is not None:
        if current == session_id or (found is not None and _text(proposal) == _text(found)):
            found, later = proposal, False
        else:
            later = found is not None
        attempt += 1
        current = f"{bug}-{attempt}"
    return found, later


async def _asked(app: CayuApp, repository: str, **only: Any) -> AsyncIterator[Session]:
    """The session of every question about a repository, newest first."""

    # Cayu runs each proposed call as a session under this provider name (`SessionQuery`).
    query = SessionQuery(agent_name=AGENT.name, provider_name="cayu-tool-proposal", limit=1000, **only)
    while True:
        page = await app.session_store.list_sessions(query)
        for session in page.sessions:
            if session.metadata["asked"]["repository"].lower() == repository.lower():
                yield session
        if page.next_cursor is None:
            return
        query = query.model_copy(update={"cursor": page.next_cursor})


async def proposals(app: CayuApp, repository: str, besides: str | None = None) -> dict[str, Proposal]:
    """The latest proposal for every bug raised in a repository, newest first, by bug."""

    bugs = {session.metadata["asked"]["bug"]: None async for session in _asked(app, repository)}
    found = {bug: (await latest(app, bug, besides))[0] for bug in bugs}
    return {bug: proposal for bug, proposal in found.items() if proposal is not None}


async def waiting_for_a_person(app: CayuApp, repository: str) -> list[Proposal]:
    """The bugs that wait for an answer now, whichever hunt asked. It reads only the sessions that
    are paused, since the page asks this again and again."""

    paused = [session async for session in _asked(app, repository, status=SessionStatus.INTERRUPTED)]
    read = [await _read(app, session.id) for session in paused]
    return [p for p in read if p is not None and p.status == "pending_approval" and p.stands]


async def cant_open_issues(app: CayuApp) -> str | None:
    """Why an approved issue couldn't be opened now, asked of the tool that would open it."""

    tool = app.get_agent(AGENT.name).tools[OpenBugIssue.spec.name].tool
    assert isinstance(tool, OpenBugIssue)
    return await tool.problem()


async def withdraw(app: CayuApp, proposal: Proposal) -> None:
    """Take a question out of the Inbox if this version can't carry it out any more."""

    if proposal.refusal is not None:
        await app.close_session(proposal.session_id, reason=f"It couldn't be approved any more: {proposal.refusal}")


async def propose(app: CayuApp, arguments: dict[str, Any], hunt: str) -> Proposal:
    """Ask a person, unless they were asked and the question still stands or was answered."""

    found, session_id = await latest(app, arguments["bug"])
    if found is not None and found.stands:
        return found
    if found is not None:
        await withdraw(app, found)
    await app.propose_tool_call(
        AGENT.name,
        OpenBugIssue.spec.name,
        arguments,
        session_id=session_id,
        title=arguments["title"][:MAX_SESSION_TITLE_LENGTH],
        metadata={"hunt": hunt, "asked": arguments, "budget": this_budget()},
    )
    proposal = await _read(app, session_id)
    assert proposal is not None  # It was just made.
    return proposal
