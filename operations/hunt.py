"""One hunt: take the next folder that changed, look for bugs in it, have each one checked by a
session that tries to disprove it, and ask a person about the ones that survive.

Its result is the task's result (operations/workers.py), which the web page reads and the next
hunt continues from, so the agent needs no database of its own."""

from __future__ import annotations

import hashlib
from typing import Any

from cayu import CayuApp, Message, RunRequest
from cayu.connectors.github import plain_text
from cayu.context import StructuredOutputSpec
from cayu.events import EventType
from cayu.runners import IsolatedBackendRegistry
from cayu.sessions import RunOnceSessionNotFinished, RunOutcome, run_once

import prompts.hunt as ask
from agents.agent import AGENT
from domain.claims import (
    bug_id,
    claims_schema,
    exact_path,
    in_batches,
    matches_schema,
    mentions,
    problem_with,
    shown_by,
    verdict_schema,
)
from domain.code import Code, Tree, folder_of, folders, is_source, lists_digest, looked, waiting
from domain.hunts import new_report
from domain.report import issue_body
from integrations.github import GitHubSource
from integrations.sandbox import run_script
from operations.approvals import Proposal, cant_open_issues, proposals, propose, withdraw
from sample.source import SampleSource
from tools.code import open_code

# How a claim can end. Only these two leave the folder to be hunted in again.
UNFINISHED = ("unchecked", "not_asked")


class NoAnswer(RuntimeError):
    """A session ended without an answer: no model, a spent budget, an interruption."""


class Hunt:
    """What one hunt works with."""

    def __init__(
        self, app: CayuApp, source: GitHubSource | SampleSource, run_id: str,
        sandboxes: IsolatedBackendRegistry | None = None, restarts: int = 0,
    ) -> None:  # fmt: skip
        self.app, self.source, self.run_id, self.sandboxes = app, source, run_id, sandboxes
        self.restarts = restarts  # How often this hunt lost its worker and was started again.

    async def run(self, previous: dict[str, Any] | None) -> dict[str, Any]:
        """One hunt, continuing from the last one's result. After a restart it finds the sessions
        and proposals it already made, so nothing is paid for or asked twice."""

        source = self.source
        # `last_result` gives only this repository's. This is for any other caller.
        if previous is not None and previous["repository"] != source.repository:
            previous = None
        looked_at = previous["looked_at"] if previous else {}
        commit = await source.commit()
        # Without this hunt's own, which are there after a restart: they would change what the
        # finder is told, and so pay for a new answer.
        raised = await proposals(self.app, source.repository, besides=self.run_id)
        # Questions that ended without an answer, but for the ones an earlier hunt let go for good.
        let_go = previous["let_go"] if previous else {}
        let_go = {p.session_id: let_go[p.session_id] for p in raised.values() if p.session_id in let_go}
        unanswered = [p for p in raised.values() if p.ask_again and p.session_id not in let_go]
        report = new_report(source.repository, commit, source.is_sample) | {"looked_at": looked_at, "let_go": let_go}
        # Not in `new_report`: a hunt saved without it can still be read, and then the files are only listed once more.
        report["lists"] = lists_digest()
        same_code = previous and previous["commit"] == commit and previous.get("lists") == report["lists"]
        if same_code and not previous["waiting"] and not unanswered:
            return report | {"left_out": previous["left_out"]}

        tree = await source.tree(commit)
        report["left_out"] = list(tree.left_out)
        same, changed = [], []
        for proposal in unanswered:
            asked = proposal.arguments
            if not is_source(asked["file"]):
                let_go[proposal.session_id] = "Its file isn't hunted in any more."
                await withdraw(self.app, proposal)
                continue
            (same if tree.blobs.get(asked["file"]) == asked["file_version"] else changed).append(proposal)
        if same:
            duplicates, report["not_asked_again"] = await self._ask_again(same, commit, raised)
            let_go |= duplicates
        found = folders(tree)
        queue = waiting(found, looked_at)
        if not queue:
            let_go |= await self._let_go(changed, [])
            return report | {"looked_at": {f: seen for f, seen in looked_at.items() if f in found}}
        folder = queue[0]
        code = await source.code(tree)
        files = [path for path in sorted(code.files) if is_source(path) and folder_of(path) == folder]
        try:
            answer = await self._answer("hunt", ask.hunt(folder, files, _known(raised)), claims_schema(), code)
            report["read"] = answer["read"]
            report["claims"] = await self._settle(answer["claims"], code, tree, raised)
        except NoAnswer as error:
            report["problem"] = str(error)
        finished = report["problem"] is None and all(c["status"] not in UNFINISHED for c in report["claims"])
        looked_at = looked(looked_at, found, folder, finished=finished)
        queue = waiting(found, looked_at)
        let_go |= await self._let_go(changed, queue)
        return report | {"folder": folder, "looked_at": looked_at, "waiting": queue}

    async def _ask_again(
        self, unanswered: list[Proposal], commit: str, raised: dict[str, Proposal]
    ) -> tuple[dict[str, str], str | None]:
        """Ask about these bugs again, except the ones someone has reported since. Returns those,
        by question, or why nothing was asked; then the next hunt tries again."""

        bugs = [{**p.arguments, "happens": p.arguments["body"]} for p in unanswered]
        try:
            problem = await self.source.takes_issues() or await cant_open_issues(self.app)
            known = {} if problem else await self._already_known(bugs, commit, raised, asked_before=True)
        except Exception as error:  # GitHub or the model.
            problem = f"They couldn't be compared with known bugs: {error}"
        if problem:
            return {}, problem
        duplicates = {}
        for number, proposal in enumerate(unanswered, 1):
            if number in known:
                duplicates[proposal.session_id] = f"The same bug as {known[number]}."
                await withdraw(self.app, proposal)
            else:
                await propose(self.app, proposal.arguments, self.run_id)
        return duplicates, None

    async def _let_go(self, changed: list[Proposal], queue: list[str]) -> dict[str, str]:
        """Questions about a file that has changed, once its folder was hunted in again: if the
        bug is still there, that hunt raised it."""

        gone = [p for p in changed if folder_of(p.arguments["file"]) not in queue]
        for proposal in gone:
            await withdraw(self.app, proposal)
        return {p.session_id: "Its file changed, and its folder was looked at again." for p in gone}

    async def _answer(self, job: str, message: str, schema: dict[str, Any], code: Code) -> dict[str, Any]:
        """A new session's answer. Its id names everything it was given, so a restarted hunt finds
        the answer, and a changed question is never given an old one."""

        given = "\0".join((self.run_id, code.commit, job, message))
        base = f"{job}-{hashlib.sha256(given.encode()).hexdigest()[:24]}"
        outcome: RunOutcome | None = None
        for restart in range(self.restarts + 1):
            session_id = base if restart == 0 else f"{base}-{restart + 1}"
            request = RunRequest(
                agent_name=AGENT.name,
                session_id=session_id,
                messages=[Message.text("user", message)],
                structured_output=StructuredOutputSpec(name=job, json_schema=schema),
            )
            # What it can go on past: a session from before the restart. A new one is asked only once.
            earlier = restart < self.restarts and await self.app.session_store.load(session_id) is not None
            try:
                with open_code(session_id, code):
                    outcome = await run_once(self.app, request)
            except RunOnceSessionNotFinished:
                continue  # The worker was lost in the middle of it; ask again under the next name.
            if outcome.ok or not earlier:
                break
        if outcome is None:
            raise NoAnswer("The session was interrupted before it answered. The next hunt starts it again.")
        if not outcome.ok or outcome.structured_output is None:
            # A reached budget says so in its own event.
            limits = [e.payload.get("message") for e in outcome.events if e.type == EventType.SESSION_LIMIT_REACHED]
            why = outcome.error or (limits[-1] if limits else None)
            raise NoAnswer(why or f"The model gave no answer ({outcome.status.value}).")
        return outcome.structured_output.output

    async def _settle(
        self, claims: list[dict[str, Any]], code: Code, tree: Tree, raised: dict[str, Proposal]
    ) -> list[dict[str, Any]]:
        """Each claim with how it ended and why."""

        seen: set[str] = set()
        for claim in claims:
            claim["bug"] = bug_id(code.repository, claim)
            earlier = raised.get(claim["bug"])
            if problem := problem_with(claim, code):
                claim |= {"status": "invalid", "reason": problem}
            elif claim["bug"] in seen:
                claim |= {"status": "known", "reason": "This hunt already claims a bug in this function."}
            elif earlier is not None and earlier.stands:
                claim |= {
                    "status": "known",
                    "reason": f"A person was already asked about this function: {earlier.said}",
                }
            else:
                await self._check(claim, code)
            if claim["status"] == "survived":
                seen.add(claim["bug"])
        survived = [claim for claim in claims if claim["status"] == "survived"]
        if survived:
            await self._propose(survived, code, tree, raised)
        return claims

    async def _check(self, claim: dict[str, Any], code: Code) -> None:
        """Have a new session try to disprove a claim, then test its proof here, in code."""

        try:
            verdict = await self._answer("check", ask.check(claim), verdict_schema(), code)
        except NoAnswer as error:
            claim |= {"status": "unchecked", "reason": str(error)}
            return
        claim["reason"] = verdict["reason"]
        if verdict["verdict"] != "real":
            claim["status"] = "disproved" if verdict["verdict"] == "not_real" else "unsure"
            return
        script = verdict["reproduction"].strip() or claim["reproduction"].strip()
        path, no_path = exact_path(verdict["path"] or claim["path"], code)
        not_run = "its code can't run in the sandbox, so the path above was traced by reading."
        if script:
            done = await run_script(code.files, script, self.sandboxes)
            shown = shown_by(done.output)
            if shown is not None:
                claim |= {"status": "survived", "proof": {"ran": True, "script": script, "output": shown, "path": path}}
                return
            if done.finished:
                claim |= {"status": "disproved", "reason": "Its script was run again and didn't show the bug."}
                return
            why = done.problem or (
                "Its script printed more than is kept, and not that it saw the bug"
                if done.cut
                else "Its script failed before it could show anything"
            )
            not_run = f"{why}. The path above was traced by reading."
        if no_path:
            claim |= {
                "status": "unproven",
                "reason": f"Nothing shows it. {no_path}" + (f" {not_run}" if script else ""),
            }
        else:
            claim |= {"status": "survived", "proof": {"ran": False, "not_run": not_run, "path": path}}

    async def _propose(
        self, survived: list[dict[str, Any]], code: Code, tree: Tree, raised: dict[str, Proposal]
    ) -> None:
        """Leave out what someone already reported, then ask a person about each of the rest."""

        try:
            if why_not := await self.source.takes_issues():
                for claim in survived:
                    claim["not_proposed"] = why_not
                return
            problem = await cant_open_issues(self.app)
            known = {} if problem else await self._already_known(survived, code.commit, raised)
        except Exception as error:  # GitHub or the model. Asking anyway could repeat someone's issue.
            problem = f"It couldn't be compared with known bugs: {error}"
        if problem:
            for claim in survived:
                claim |= {"status": "not_asked", "reason": problem}
            return
        for number, claim in enumerate(survived, 1):
            if number in known:
                claim |= {"status": "duplicate", "reason": f"The same bug as {known[number]}."}
                continue
            arguments = {
                "repository": code.repository,
                "title": plain_text(claim["title"]),
                "body": issue_body(claim, code),
                "bug": claim["bug"],
                "file": claim["file"],
                "function": claim["function"],
                "file_version": tree.blobs[claim["file"]],
            }
            proposal = await propose(self.app, arguments, self.run_id)
            claim["session_id"] = proposal.session_id
            if proposal.stands:
                claim["status"] = "proposed"
            else:
                # It is on record, so a later hunt asks without looking for it again.
                claim["not_proposed"] = (
                    "Nobody could be asked yet, as when the budget is spent. "
                    "A hunt asks once the budget or the day changes."
                )

    async def _already_known(
        self, survived: list[dict[str, Any]], commit: str, raised: dict[str, Proposal], asked_before: bool = False
    ) -> dict[int, str]:
        """For each claim that is a known bug, the issue or earlier question it repeats. For one that was
        `asked_before`, an issue with its id is this agent's own, opened before it could say so: nobody's report."""

        # Every title, and the text of the issues that name a claim's file or function.
        known = [
            {
                k: v
                for k, v in issue.items()
                if k != "text" or any(mentions(c, issue["title"] + "\n" + v) for c in survived)
            }
            for issue in await self.source.issues()
            if not (asked_before and any(claim["bug"] in issue["text"] for claim in survived))
        ] + [
            {"id": bug, "title": p.arguments["title"], "text": p.arguments["body"], "answer": p.said}
            for bug, p in raised.items()
            if p.stands
        ]
        nothing = Code(self.source.repository, commit, {})  # It has all it needs in the question.
        same: dict[int, str] = {}
        for batch in in_batches(known):
            # Only what this session was shown: an issue's text can name another one.
            names = {k["id"]: k["id"] if k["id"].startswith("#") else f"“{k['title']}”, {k['answer']}" for k in batch}
            answer = await self._answer("match", ask.match(survived, batch), matches_schema(), nothing)
            for match in answer["matches"]:
                if match["known"] not in names or not 1 <= match["claim"] <= len(survived):
                    # A match that can't be read is not the same as no match.
                    raise NoAnswer("The model named a claim or a known bug that isn't there.")
                same.setdefault(match["claim"], names[match["known"]])
        return same


def _known(raised: dict[str, Proposal]) -> list[dict[str, Any]]:
    """What the finder is told about earlier questions, in an order that never changes."""

    return [
        {**{k: p.arguments[k] for k in ("file", "function", "title")}, "answer": p.said}
        for _, p in sorted(raised.items())
        if p.stands
    ]
