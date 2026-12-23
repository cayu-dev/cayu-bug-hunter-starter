"""Does the agent find the planted bugs, and leave alone what only looks wrong?

Each folder of the code in `sample/` is hunted in once, and each planted bug and each decoy is
given once to the session that checks claims. With `CAYU_PROVIDER` set, a real model answers,
which is what these evals are for. Without it, the answer key answers: that needs no account and
proves only that the evals run and score. recipes/planted-bugs.md puts your own past bugs there."""

from __future__ import annotations

from typing import Any

from cayu import Message, RunRequest
from cayu.context import StructuredOutputSpec
from cayu.evals import (
    EvalAssertion,
    EvalAssertionResult,
    EvalCase,
    EvalContext,
    EvalPlan,
    EvalSuite,
    ScriptedModelProvider,
    SessionCompleted,
    scripted_structured_output,
)
from cayu.runtime import ExecutionProfileBehaviorIdentity
from cayu.sessions import InMemorySessionStore
from cayu.tasks import InMemoryTaskStore

import prompts.hunt as ask
from app import build_app
from configuration.settings import configured_provider_choice
from domain.claims import claims_schema, function_name, verdict_schema
from domain.code import folder_of, is_source
from evals.answers import bugs, decoys
from sample.source import sample_code


def _claimed(output: Any) -> set[tuple[str, str]]:
    return {(claim["file"], function_name(claim["function"])) for claim in output["claims"]}


class FindsThePlantedBug(EvalAssertion):
    def __init__(self, folder: str) -> None:
        self.folder = folder

    async def evaluate(self, context: EvalContext) -> EvalAssertionResult:
        bug = bugs()[self.folder]
        if (bug["file"], bug["function"]) in _claimed(context.structured_output):
            return self.passed()
        return self.failed(f"It missed the bug in {bug['function']}.")


class ClaimsNothingElse(EvalAssertion):
    """No crying wolf: whatever else it claims is code that is right."""

    def __init__(self, folder: str) -> None:
        self.folder = folder

    async def evaluate(self, context: EvalContext) -> EvalAssertionResult:
        bug = bugs().get(self.folder)
        wrong = _claimed(context.structured_output) - ({(bug["file"], bug["function"])} if bug else set())
        return self.failed(f"It claims bugs where there are none: {sorted(wrong)}.") if wrong else self.passed()


class VerdictIs(EvalAssertion):
    """`unsure` never files an issue, so it is a fair answer about a decoy but not about a bug."""

    def __init__(self, *accepted: str) -> None:
        self.accepted = accepted

    async def evaluate(self, context: EvalContext) -> EvalAssertionResult:
        verdict = context.structured_output["verdict"]
        return self.passed() if verdict in self.accepted else self.failed(f"It answered {verdict}.")


def _case(case_id: str, job: str, message: str, schema: dict[str, Any], *assertions: EvalAssertion) -> EvalCase:
    request = RunRequest(
        agent_name="bug-hunter",
        messages=[Message.text("user", message)],
        structured_output=StructuredOutputSpec(name=job, json_schema=schema),
    )
    return EvalCase(id=case_id, request=request, assertions=[SessionCompleted(), *assertions])


def cases_and_key() -> tuple[list[EvalCase], dict[str, Any]]:
    """Every case, and the right answer to each one's message."""

    cases, key = [], {}
    files = [path for path in sorted(sample_code().files) if is_source(path)]
    for folder in sorted({folder_of(path) for path in files}):
        message = ask.hunt(folder, [path for path in files if folder_of(path) == folder], [])
        found = [FindsThePlantedBug(folder)] if folder in bugs() else []
        cases.append(_case(f"hunt-{folder}", "hunt", message, claims_schema(), *found, ClaimsNothingElse(folder)))
        key[message] = {"claims": [bugs()[folder]] if folder in bugs() else [], "read": f"The files in {folder}."}
    for name, claims, verdict, accepted in (
        ("bug", bugs(), "real", ["real"]),
        ("decoy", decoys(), "not_real", ["not_real", "unsure"]),
    ):
        for folder, claim in claims.items():
            message = ask.check(claim)
            cases.append(_case(f"check-{name}-{folder}", "check", message, verdict_schema(), VerdictIs(*accepted)))
            proof = (
                {k: claim[k] for k in ("path", "reproduction")}
                if verdict == "real"
                else {"path": [], "reproduction": ""}
            )
            key[message] = {"verdict": verdict, "reason": "From the answer key.", **proof}
    return cases, key


class AnswerKey(ScriptedModelProvider):
    """Gives the right answer to every case, in any order."""

    def __init__(self, key: dict[str, Any]) -> None:
        super().__init__(response_factory=lambda request: scripted_structured_output(_right_answer(request, key)))

    @property
    def execution_profile_identity(self) -> ExecutionProfileBehaviorIdentity:
        return ExecutionProfileBehaviorIdentity(
            name="bug_hunter.evals.answer_key", behavior_version="1", implementation_version="1"
        )


def _right_answer(request: Any, key: dict[str, Any]) -> Any:
    asked = "".join(getattr(part, "text", "") for part in request.messages[-1].content)
    return next(answer for message, answer in key.items() if message in asked)


def build_eval() -> EvalPlan:
    cases, key = cases_and_key()
    app = build_app(
        # None is the provider CAYU_PROVIDER names.
        provider=None if configured_provider_choice() else AnswerKey(key),
        session_store=InMemorySessionStore(),
        task_store=InMemoryTaskStore(),
        code=sample_code(),
    )
    return EvalPlan(app=app, suite=EvalSuite(id="bugs-and-decoys", cases=cases))
