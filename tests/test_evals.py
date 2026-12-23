"""The evals tell a good hunter from a bad one: they fail a model that misses bugs and one that cries wolf."""

import asyncio

import pytest
from cayu.evals import run_eval_suite

import evals.agent as agent
from domain.claims import exact_path, problem_with, shown_by
from domain.code import folder_of, is_source
from integrations.sandbox import run_script


def failing(monkeypatch, change) -> set[str]:
    """The cases that fail when the answer key is changed like this."""

    cases, key = agent.cases_and_key()
    monkeypatch.setattr(agent, "cases_and_key", lambda: (cases, {m: change(answer) for m, answer in key.items()}))
    plan = agent.build_eval()

    async def exercise():
        async with plan.app:
            return await run_eval_suite(plan.app, plan.suite)

    return {result.case_id for result in asyncio.run(exercise()).cases if result.status != "passed"}


def hunted() -> set[str]:
    return {folder_of(path) for path in agent.sample_code().files if is_source(path)}


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (lambda answer: answer, set),
        # Finds nothing, believes nothing.
        (
            lambda answer: answer | ({"claims": []} if "claims" in answer else {"verdict": "not_real"}),
            lambda: {f"{kind}-{folder}" for kind in ("hunt", "check-bug") for folder in agent.bugs()},
        ),
        # Claims everything that looks odd, believes everything.
        (
            lambda answer: answer
            | ({"claims": [*answer["claims"], *agent.decoys().values()]} if "claims" in answer else {"verdict": "real"}),
            lambda: {f"hunt-{folder}" for folder in hunted()} | {f"check-decoy-{folder}" for folder in agent.decoys()},
        ),
    ],
    ids=["the answer key", "misses every bug", "cries wolf"],
)
def test_the_evals_fail_exactly_the_wrong_answers(monkeypatch, change, expected):
    assert failing(monkeypatch, change) == expected()


def test_the_answer_key_is_about_the_code_as_it_is():
    for claim in [*agent.bugs().values(), *agent.decoys().values()]:
        assert problem_with(claim, agent.sample_code()) is None
        steps, problem = exact_path(claim["path"], agent.sample_code())
        assert problem is None and [step["line"] for step in steps] == [step["line"] for step in claim["path"]]


def test_every_planted_bug_shows_itself_when_its_script_runs(here):
    for bug in agent.bugs().values():
        assert shown_by(asyncio.run(run_script(agent.sample_code().files, bug["reproduction"], here)).output), bug["title"]
