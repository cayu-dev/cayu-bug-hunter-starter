"""A hunt from end to end: a scripted model, a fake GitHub, and `tests/repository/` as its code."""

import asyncio
import contextlib
import copy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from html import unescape

import pytest
from cayu import CayuApp
from cayu.approvals import ToolApprovalDecision
from cayu.budgets import BudgetLimit, default_price_book
from cayu.connectors.github.testing import FakeGitHub
from cayu.evals import scripted_structured_output
from cayu.providers import ModelStreamEvent
from cayu.sessions import InMemorySessionStore, RunOnceSessionNotFinished, SessionStatus, run_once
from cayu.sessions.display import SessionTitleQuery
from cayu.tasks import InMemoryTaskStore, TaskCreate, TaskQuery

from domain import code
from domain.claims import bug_id
from domain.code import blob_id
from domain.hunts import has_no_source, new_report
from integrations.github import GitHubSource, NotReadable
from operations.approvals import Proposal, latest, proposals, this_budget
from operations.hunt import Hunt
from operations.tasks import HUNT, ensure_schedule, last_result
from operations.workers import hunt_now
from planted import bug as planted, false_alarm, files
from run import summary
from sample.source import SampleSource
from tools.bug_issue import OpenBugIssue

REPOSITORY = "example/app"
pytestmark = pytest.mark.usefixtures("project")


def found(*claims):
    return {"claims": [copy.deepcopy(claim) for claim in claims], "read": "All of it."}


def verdict(answer="real", claim=None, **changes):
    proof = {key: claim[key] for key in ("path", "reproduction")} if claim else {"path": [], "reproduction": ""}
    return {"verdict": answer, "reason": "I tried.", **proof, **changes}


NOTHING = {"claims": [], "read": "All of it."}


@pytest.fixture
def github():
    fake = FakeGitHub()
    fake.add_repository(REPOSITORY)
    fake.add_commit(REPOSITORY, "a" * 40, branch="main")
    for path, data in files().items():
        fake.set_file(REPOSITORY, path, data, ref="main")
    return fake


@pytest.fixture
def source(github, tmp_path):
    return lambda: GitHubSource(REPOSITORY, github.client(), tmp_path / "blobs")


def push(github, sha, path, data):
    github.add_commit(REPOSITORY, sha * 40, branch="main")
    for name, content in {**files(), path: data}.items():
        github.set_file(REPOSITORY, name, content, ref="main")


def question(session_id, status, refusal=None, abandoned=False, never_asked=False):
    return Proposal(session_id, status, None, None, refusal, abandoned, never_asked, None, "one", {})


def asked(provider, number):
    """What the model was told in one of its sessions."""

    return "".join(getattr(part, "text", "") for part in provider.requests[number].messages[-1].content)


def test_a_bug_that_survives_waits_for_a_person_and_is_filed_once_approved(make_app, github, source, here, answer):
    bug = planted()
    app, provider = make_app([found(bug), verdict(claim=bug)], github)

    async def exercise():
        async with app:
            report = await Hunt(app, source(), "one", here).run(None)
            assert not github.repository(REPOSITORY).issues
            [claim] = report["claims"]
            await answer(app, claim["session_id"], ToolApprovalDecision.APPROVE)
            return report, (await proposals(app, REPOSITORY))[claim["bug"]]

    report, proposal = asyncio.run(exercise())
    [claim] = report["claims"]
    assert (report["folder"], claim["status"], report["waiting"]) == (
        "api",
        "proposed",
        ["billing", "shipping", "stock"],
    )
    # The proof is what the script printed when it ran here, not what the model says it printed.
    assert claim["proof"]["output"] == "BUG: page 1 of a, b, c in twos is ['c']"
    [issue] = github.repository(REPOSITORY).issues.values()
    assert proposal.status == "completed" and proposal.issue.endswith(f"/issues/{issue.number}")
    assert issue.title == bug["title"] and claim["proof"]["output"] in issue.body
    # The model is never offered the tool that opens issues.
    for request in provider.requests:
        offered = {tool["name"] for tool in request.tools}
        assert {"read_code", "search_code", "run_code"} <= offered and "open_bug_issue" not in offered


def test_a_person_sees_the_exact_issue_before_deciding(make_app, github, source, here, shown):
    bug = planted()
    app, _ = make_app([found(bug), verdict(claim=bug)], github)

    async def exercise():
        async with app:
            [claim] = (await Hunt(app, source(), "one", here).run(None))["claims"]
            view = await shown(app, claim["session_id"])
            titles = await app.session_store.read_session_titles(SessionTitleQuery(session_ids=(claim["session_id"],)))
            return claim, unescape(" ".join(field.text for field in view.fields)), titles.sessions[0].title

    claim, text, title = asyncio.run(exercise())
    assert title == bug["title"]
    assert REPOSITORY in text and bug["title"] in text and claim["proof"]["output"] in text


def test_the_second_session_sees_the_claim_and_not_the_first_ones_reasoning(make_app, github, source, here):
    bug = planted()
    first = {"claims": [bug], "read": "MY OWN REASONING"}
    app, provider = make_app([first, verdict(claim=bug)], github)

    async def exercise():
        async with app:
            await Hunt(app, source(), "one", here).run(None)

    asyncio.run(exercise())
    assert bug["title"] in asked(provider, 1)
    told = [message for message in provider.requests[1].messages if message.role != "system"]
    assert "MY OWN REASONING" not in str(provider.requests[1]) and len(told) == 1


def test_a_denied_bug_is_never_raised_again_and_its_reason_reaches_later_hunts(make_app, github, source, here, answer):
    bug = planted()
    again = bug | {"title": "Listings begin at the wrong item", "function": "pages.page()"}
    app, provider = make_app([found(bug), verdict(claim=bug), NOTHING, NOTHING, NOTHING, found(again)], github)

    async def exercise():
        async with app:
            report = await Hunt(app, source(), "0", here).run(None)
            await answer(app, report["claims"][0]["session_id"], ToolApprovalDecision.DENY, "Our clients count from 0.")
            for turn in "123":
                report = await Hunt(app, source(), turn, here).run(report)
            push(github, "b", "api/pages.py", files()["api/pages.py"] + b"\n# A note.\n")
            return await Hunt(app, source(), "4", here).run(report), await proposals(app, REPOSITORY)

    report, raised = asyncio.run(exercise())
    assert "Our clients count from 0." in asked(provider, 2)
    [claim] = report["claims"]
    assert (report["folder"], claim["status"]) == ("api", "known") and "Our clients count from 0." in claim["reason"]
    assert len(provider.requests) == 6  # Nothing was spent on checking it.
    assert [p.status for p in raised.values()] == ["denied"]


def test_an_approval_whose_issue_couldnt_be_opened_is_asked_for_again(make_app, github, source, here, answer):
    bug = planted()
    app, provider = make_app([found(bug), verdict(claim=bug), NOTHING, NOTHING, NOTHING], github)

    async def exercise():
        async with app:
            report = await Hunt(app, source(), "0", here).run(None)
            name = report["claims"][0]["bug"]
            github.fail("POST", f"/repos/{REPOSITORY}/issues", status=403)
            await answer(app, name, ToolApprovalDecision.APPROVE)
            assert (await latest(app, name))[0].status == "failed"
            for turn in "1234":  # The last one finds nothing changed, and still asks.
                report = await Hunt(app, source(), turn, here).run(report)
            proposal, following = await latest(app, name)
            assert (proposal.session_id, proposal.status, following) == (f"{name}-2", "pending_approval", f"{name}-3")
            await answer(app, proposal.session_id, ToolApprovalDecision.APPROVE)
            return (await latest(app, name))[0]

    proposal = asyncio.run(exercise())
    assert proposal.status == "completed" and len(github.repository(REPOSITORY).issues) == 1
    assert len(provider.requests) == 5


def test_a_bug_in_a_folder_that_is_skipped_now_isnt_asked_about_again(make_app, github, source, here, answer, monkeypatch):
    bug = planted()
    app, _ = make_app([found(bug), verdict(claim=bug), *[NOTHING] * 4], github)

    async def exercise():
        async with app:
            report = await Hunt(app, source(), "0", here).run(None)
            [claim] = report["claims"]
            github.fail("POST", f"/repos/{REPOSITORY}/issues", status=403)
            await answer(app, claim["session_id"], ToolApprovalDecision.APPROVE)
            monkeypatch.setattr("domain.code.SKIPPED_PATHS", ("api/",))
            for turn in "12":
                report = await Hunt(app, source(), turn, here).run(report)
                assert report["let_go"] == {claim["session_id"]: "Its file isn't hunted in any more."}
            return (await latest(app, claim["bug"]))[0].session_id == claim["session_id"]

    assert asyncio.run(exercise()), "Nobody was asked again."


def test_a_closed_question_is_not_asked_again_once_its_file_changed(make_app, github, source, here):
    bug = planted()
    app, _ = make_app([found(bug), verdict(claim=bug), NOTHING], github)

    async def exercise():
        async with app:
            report = await Hunt(app, source(), "0", here).run(None)
            name = report["claims"][0]["bug"]
            await app.close_session(name, reason="Closed by mistake.")
            assert not (await latest(app, name))[0].stands
            push(github, "b", "api/pages.py", b"def page():\n    return {}\n")
            await Hunt(app, source(), "1", here).run(report)
            return await latest(app, name)

    proposal, following = asyncio.run(exercise())
    assert following == f"{proposal.session_id}-2"


@pytest.mark.parametrize(
    ("answered", "status", "says"),
    [
        (verdict("not_real"), "disproved", "I tried."),
        (verdict("unsure"), "unsure", "I tried."),
        (verdict(reproduction="echo all is well", path=[]), "disproved", "didn't show the bug"),
    ],
)
def test_a_claim_that_doesnt_survive_is_proposed_to_nobody(make_app, github, source, here, answered, status, says):
    app, _ = make_app([found(planted()), answered], github)

    async def exercise():
        async with app:
            return await Hunt(app, source(), "one", here).run(None), await proposals(app, REPOSITORY)

    report, raised = asyncio.run(exercise())
    [claim] = report["claims"]
    assert claim["status"] == status and says in claim["reason"] and not raised
    assert "api" not in report["waiting"]


def test_without_a_run_only_an_exact_path_is_enough(make_app, github, source, here):
    real = planted() | {"reproduction": ""}
    vague = false_alarm() | {
        "reproduction": "",
        "path": [{"file": "api/pages.py", "line": 1, "code": "x = 1", "what": ""}],
    }
    app, _ = make_app([found(real, vague), verdict(), verdict()], github)

    async def exercise():
        async with app:
            return await Hunt(app, source(), "one", here).run(None)

    traced, unproven = asyncio.run(exercise())["claims"]
    assert (traced["status"], traced["proof"]["ran"]) == ("proposed", False)
    assert unproven["status"] == "unproven" and "`x = 1`" in unproven["reason"]


def test_a_script_that_crashes_neither_shows_a_bug_nor_disproves_it(make_app, github, source, here):
    bug = planted()
    crash = "python3 -c 'import a_package_that_isnt_here'"
    app, _ = make_app([found(bug), verdict(reproduction=crash, path=bug["path"])], github)

    async def exercise():
        async with app:
            return await Hunt(app, source(), "one", here).run(None)

    [claim] = asyncio.run(exercise())["claims"]
    assert claim["status"] == "proposed" and claim["proof"]["ran"] is False
    assert "failed before it could show anything" in claim["proof"]["not_run"]


def test_a_bug_someone_already_reported_isnt_proposed(make_app, github, source, here):
    github.add_issue(
        REPOSITORY, title="First page of the list is missing", body="See page() in pages.py", state="closed"
    )
    github.add_issue(REPOSITORY, title="Dark mode", body="A LONG STORY")
    github.add_pull(REPOSITORY, title="A pull request about page()")
    bug = planted()
    app, provider = make_app([found(bug), verdict(claim=bug), {"matches": [{"claim": 1, "known": "#1"}]}], github)

    async def exercise():
        async with app:
            return await Hunt(app, source(), "one", here).run(None), await proposals(app, REPOSITORY)

    report, raised = asyncio.run(exercise())
    assert (report["claims"][0]["status"], report["claims"][0]["reason"]) == ("duplicate", "The same bug as #1.")
    assert not raised
    told = asked(provider, 2)
    assert "See page() in pages.py" in told and "Dark mode" in told
    assert "A LONG STORY" not in told and "A pull request" not in told


def test_when_duplicates_cant_be_ruled_out_nothing_is_proposed_and_the_folder_waits(make_app, github, source, here):
    bug = planted()
    app, _ = make_app([found(bug), verdict(claim=bug)], github)
    github.fail("GET", f"/repos/{REPOSITORY}/issues", status=403)

    async def exercise():
        async with app:
            return await Hunt(app, source(), "one", here).run(None), await proposals(app, REPOSITORY)

    report, raised = asyncio.run(exercise())
    assert report["claims"][0]["status"] == "not_asked" and not raised and report["waiting"][-1] == "api"


def test_nobody_is_asked_while_an_approval_couldnt_be_carried_out(make_app, github, source, here, monkeypatch):
    bug = planted()
    app, provider = make_app([found(bug), verdict(claim=bug)], github)

    async def refused(self):
        raise PermissionError("Bad credentials")

    monkeypatch.setattr("cayu.connectors.github.GitHubClient.login", refused)

    async def exercise():
        async with app:
            return await Hunt(app, source(), "one", here).run(None), await proposals(app, REPOSITORY)

    report, raised = asyncio.run(exercise())
    [claim] = report["claims"]
    assert claim["status"] == "not_asked" and "Bad credentials" in claim["reason"]
    assert not raised and report["waiting"][-1] == "api" and len(provider.requests) == 2


@pytest.mark.parametrize(
    ("status", "stands"),
    [("pending_approval", True), ("unsettled", True), ("completed", True), ("denied", True)]
    + [(ended, False) for ended in ("failed", "expired", "closed", "blocked")],
)
def test_only_a_question_that_ended_unanswered_is_asked_again(status, stands):
    assert question("bug-1", status).stands is stands


def test_a_question_that_can_never_be_carried_out_doesnt_stand():
    assert not question("bug-1", "pending_approval", refusal="The tool changed.").stands
    assert not question("bug-1", "unsettled", abandoned=True).stands
    assert not question("bug-1", "unsettled", never_asked=True).stands


def test_a_hunt_that_starts_over_pays_for_nothing_twice(make_app, github, source, here):
    bug = planted()
    app, provider = make_app([found(bug), verdict(claim=bug)], github)

    async def exercise():
        async with app:
            first = await Hunt(app, source(), "one", here).run(None)
            return first, await Hunt(app, source(), "one", here).run(None), await proposals(app, REPOSITORY)

    first, second, raised = asyncio.run(exercise())
    assert first == second and len(provider.requests) == 2 and len(raised) == 1


def test_a_restarted_hunt_asks_again_what_its_lost_worker_left_open(make_app, github, source, here, monkeypatch):
    bug, asked = planted(), []

    async def lost_the_first_time(app, request):
        asked.append(request.session_id)
        if len(asked) == 1:
            raise RunOnceSessionNotFinished(request.session_id, SessionStatus.RUNNING)
        return await run_once(app, request)

    monkeypatch.setattr("operations.hunt.run_once", lost_the_first_time)
    app, _ = make_app([found(bug), verdict(claim=bug)], github)

    async def exercise():
        async with app:
            return await Hunt(app, source(), "one", here, restarts=1).run(None), await proposals(app, REPOSITORY)

    report, raised = asyncio.run(exercise())
    assert asked[1] == f"{asked[0]}-2" and report["problem"] is None and len(raised) == 1


def test_a_restarted_hunt_asks_a_new_question_only_once(make_app, github, source, here, monkeypatch):
    asked = []

    async def noted(app, request):
        asked.append(request.session_id)
        return await run_once(app, request)

    monkeypatch.setattr("operations.hunt.run_once", noted)
    app, _ = make_app([], github, provider_name="openai")  # It has no answer, so the session fails.

    async def exercise():
        async with app:
            return [await Hunt(app, source(), "one", here, restarts=restarts).run(None) for restarts in (2, 2)]

    first, second = asyncio.run(exercise())
    assert first["problem"] and asked == [asked[0], asked[0], f"{asked[0]}-2"], "Only what failed before is asked again."
    assert second["problem"]


def test_when_nothing_changed_nothing_is_read_or_asked(make_app, github, source, here):
    app, provider = make_app([NOTHING] * 4, github)

    async def exercise():
        async with app:
            report = None
            for turn in "0123":
                report = await Hunt(app, source(), turn, here).run(report)
            before = len(github.requests)
            idle = await Hunt(app, source(), "4", here).run(report)
            calls = github.requests[before:]
            del report["lists"]  # As an earlier version saved it: nothing is hunted in again.
            assert (await Hunt(app, source(), "5", here).run(report))["folder"] is None
            return report, idle, calls

    report, idle, calls = asyncio.run(exercise())
    assert report["waiting"] == [] and idle["folder"] is None and idle["looked_at"] == report["looked_at"]
    assert len(provider.requests) == 4 and len(calls) == 2  # The default branch and its newest commit.


def test_when_no_file_counts_as_source_it_says_so_until_the_lists_are_changed(
    make_app, github, source, here, monkeypatch
):
    app, _ = make_app([NOTHING], github)
    with_python = code.SOURCE_SUFFIXES
    monkeypatch.setattr(code, "SOURCE_SUFFIXES", frozenset({".zig"}))

    async def exercise():
        async with app:
            empty = await Hunt(app, source(), "0", here).run(None)
            monkeypatch.setattr(code, "SOURCE_SUFFIXES", with_python)
            return empty, await Hunt(app, source(), "1", here).run(empty)  # At the same commit.

    empty, then = asyncio.run(exercise())
    assert has_no_source(empty) and "No source files found" in summary(empty)
    assert then["folder"] == "api" and not has_no_source(then)


def test_after_a_rate_limit_the_next_hunt_goes_on_with_what_is_missing(make_app, github, source, here, tmp_path):
    app, _ = make_app([NOTHING], github)
    blobs = f"/repos/{REPOSITORY}/git/blobs/"
    wanted = sorted({blob_id(data) for data in files().values()})
    # Two files with the same text are fetched once and are still two. What the cache holds wrongly isn't here.
    [again, *_] = [data for data in files().values() if blob_id(data) == wanted[0]]
    github.set_file(REPOSITORY, "again.txt", again, ref="main")
    paths = [blob_id(data) for data in [*files().values(), again]]
    (tmp_path / "blobs").mkdir()
    (tmp_path / "blobs" / wanted[-1]).write_bytes(b"something else")
    github.rate_limit("GET", blobs + wanted[-1], retry_after=3600)

    async def exercise():
        async with app:
            with pytest.raises(NotReadable) as limited:
                await Hunt(app, source(), "0", here).run(None)
            kept = {path.name for path in (tmp_path / "blobs").iterdir() if blob_id(path.read_bytes()) == path.name}
            before = len(github.requests)
            report = await Hunt(app, source(), "1", here).run(None)
            return str(limited.value), kept, report, [call.path for call in github.requests[before:]]

    said, kept, report, calls = asyncio.run(exercise())
    here_now = sum(blob in kept for blob in paths)
    assert here_now > len(kept) and f"{here_now} of {len(paths)} files are here, and the next hunt goes on with the rest." in said
    assert report["folder"] == "api" and report["problem"] is None
    fetched = [path.removeprefix(blobs) for path in calls if path.startswith(blobs)]
    assert sorted(fetched) == [blob for blob in wanted if blob not in kept]


def test_where_issues_are_turned_off_it_says_so_and_asks_nobody(make_app, github, source, here, monkeypatch):
    bug = planted()
    app, _ = make_app([found(bug), verdict(claim=bug)], github)

    async def off(self):
        return "Issues are turned off."

    monkeypatch.setattr(GitHubSource, "takes_issues", off)

    async def exercise():
        async with app:
            return await Hunt(app, source(), "one", here).run(None), await proposals(app, REPOSITORY)

    report, raised = asyncio.run(exercise())
    assert report["claims"][0]["not_proposed"] == "Issues are turned off." and not raised


def test_a_spent_model_leaves_the_folder_for_later(make_app, here):
    app, _ = make_app([found(planted())])

    async def exercise():
        async with app:
            return await Hunt(app, SampleSource(), "one", here).run(None)

    report = asyncio.run(exercise())
    assert report["claims"][0]["status"] == "unchecked" and report["claims"][0]["reason"]
    assert report["waiting"][-1] == "api"


def test_the_schedule_is_saved_once_and_follows_its_setting(make_app, monkeypatch):
    app, _ = make_app([])
    monkeypatch.setattr("configuration.bug_hunter.SCHEDULE", "0 6 * * *")

    async def exercise():
        async with app:
            await ensure_schedule(app)
            first = await app.task_store.load_task_series(HUNT)
            await ensure_schedule(app)
            same = await app.task_store.load_task_series(HUNT)
            monkeypatch.setattr("configuration.bug_hunter.SCHEDULE", "0 * * * *")
            await ensure_schedule(app)
            return first, same, await app.task_store.load_task_series(HUNT)

    first, same, moved = asyncio.run(exercise())
    assert first.revision == same.revision < moved.revision and moved.series.recurrence.cron == "0 * * * *"


@pytest.mark.parametrize(
    ("name", "value"),
    [("BUG_HUNTER_MONTHLY_BUDGET_USD", v) for v in ("0", "-5", "lots", "NaN")]
    + [("BUG_HUNTER_REPOSITORY", "https://github.com/a/b")],
)
def test_a_setting_that_makes_no_sense_is_refused(make_app, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError, match=name):
        make_app([])


def fail_to_open(github):
    github.fail("POST", f"/repos/{REPOSITORY}/issues", status=403)


def test_a_bug_someone_reported_since_isnt_asked_about_again(make_app, github, source, here, answer):
    bug = planted()
    same = {"matches": [{"claim": 1, "known": "#1"}]}
    app, provider = make_app([found(bug), verdict(claim=bug), same, NOTHING, NOTHING, NOTHING], github)

    async def exercise():
        async with app:
            report = await Hunt(app, source(), "0", here).run(None)
            name = report["claims"][0]["bug"]
            fail_to_open(github)
            await answer(app, name, ToolApprovalDecision.APPROVE)
            github.add_issue(REPOSITORY, title="Page 1 of page() is empty", body="Filed by hand.")
            for turn in "123":
                report = await Hunt(app, source(), turn, here).run(report)
            before = len(github.requests)
            idle = await Hunt(app, source(), "4", here).run(report)
            return report, idle, github.requests[before:], (await latest(app, name))[1], name

    report, idle, requests, following, name = asyncio.run(exercise())
    assert following == f"{name}-2"  # It wasn't asked again.
    assert report["let_go"] == idle["let_go"] == {name: "The same bug as #1."}
    # It was compared once, and an unchanged repository is left alone again.
    assert len(provider.requests) == 6 and len(requests) == 2


def test_a_question_waits_while_it_cant_be_compared(make_app, github, source, here):
    bug = planted()
    app, _ = make_app([found(bug), verdict(claim=bug), NOTHING, NOTHING], github)

    async def exercise():
        async with app:
            report = await Hunt(app, source(), "0", here).run(None)
            name = report["claims"][0]["bug"]
            await app.close_session(name, reason="By mistake.")
            github.fail("GET", f"/repos/{REPOSITORY}/issues", status=403)
            failed = await Hunt(app, source(), "1", here).run(report)
            assert (await latest(app, name))[1] == f"{name}-2"
            return failed, await Hunt(app, source(), "2", here).run(failed), (await latest(app, name))[0], name

    failed, report, proposal, name = asyncio.run(exercise())
    assert "couldn't be compared" in failed["not_asked_again"] and not failed["let_go"]
    assert report["not_asked_again"] is None and proposal.session_id == f"{name}-2" and proposal.stands


def test_a_question_about_a_changed_file_is_let_go_once_its_folder_was_looked_at(make_app, github, source, here):
    bug = planted()
    app, _ = make_app([found(bug), verdict(claim=bug), *[NOTHING] * 4], github)

    async def exercise():
        async with app:
            report = await Hunt(app, source(), "0", here).run(None)
            await app.close_session(report["claims"][0]["bug"], reason="By mistake.")
            push(github, "b", "api/pages.py", b"def page():\n    return {}\n")
            seen = []
            for turn in "1234":
                report = await Hunt(app, source(), turn, here).run(report)
                seen.append((report["folder"], bool(report["let_go"])))
            before = len(github.requests)
            await Hunt(app, source(), "5", here).run(report)
            return seen, len(github.requests) - before

    seen, idle = asyncio.run(exercise())
    assert seen == [("billing", False), ("shipping", False), ("stock", False), ("api", True)] and idle == 2


def test_a_question_asked_before_the_tool_changed_is_closed_and_asked_again(
    make_app, github, source, here, monkeypatch, answer
):
    bug = planted()
    stores = {"session_store": InMemorySessionStore(), "task_store": InMemoryTaskStore()}
    before, _ = make_app([found(bug), verdict(claim=bug)], github, **stores)

    async def exercise():
        async with before:
            report = await Hunt(before, source(), "0", here).run(None)
        name = report["claims"][0]["bug"]
        identity = OpenBugIssue.spec.execution_profile_identity.model_copy(update={"behavior_version": "one-that-no-version-has"})
        changed = OpenBugIssue.spec.model_copy(update={"execution_profile_identity": identity})
        monkeypatch.setattr(OpenBugIssue, "spec", changed)
        after, _ = make_app([NOTHING], github, **stores)
        async with after:
            old, _ = await latest(after, name)
            assert old.status == "pending_approval" and old.refusal
            await Hunt(after, source(), "1", here).run(report)
            closed = (await after.read_tool_call_proposal(name)).status.value
            new, _ = await latest(after, name)
            await answer(after, new.session_id, ToolApprovalDecision.APPROVE)
            return closed, new, (await latest(after, name))[0].status

    closed, new, status = asyncio.run(exercise())
    assert closed == "closed" and new.session_id.endswith("-2") and new.stands and status == "completed"
    assert len(github.repository(REPOSITORY).issues) == 1


def test_an_approval_whose_process_ended_half_way_is_asked_again_and_opens_one_issue(
    make_app, github, source, here, monkeypatch, answer
):
    bug = planted()
    app, provider = make_app([found(bug), verdict(claim=bug), NOTHING], github)
    run = OpenBugIssue.run

    async def opens_and_dies(self, ctx, args):
        await run(self, ctx, args)
        raise asyncio.CancelledError

    async def exercise():
        async with app:
            report = await Hunt(app, source(), "0", here).run(None)
            name = report["claims"][0]["bug"]
            monkeypatch.setattr(OpenBugIssue, "run", opens_and_dies)
            with contextlib.suppress(asyncio.CancelledError):
                await answer(app, name, ToolApprovalDecision.APPROVE)
            monkeypatch.setattr(OpenBugIssue, "run", run)
            await app.close_session(name, reason="Its process is gone.")
            old, _ = await latest(app, name)
            await Hunt(app, source(), "1", here).run(report)
            new, _ = await latest(app, name)
            await answer(app, new.session_id, ToolApprovalDecision.APPROVE)
            return old, new, (await latest(app, name))[0].status

    old, new, status = asyncio.run(exercise())
    assert (old.status, old.abandoned, old.stands) == ("unsettled", True, False)
    assert new.session_id == f"{old.session_id}-2" and status == "completed"
    assert len(github.repository(REPOSITORY).issues) == 1
    # Its own issue was there by then. No model was asked whether that is someone else's report of the bug.
    assert len(provider.requests) == 3


def test_a_wrong_claim_doesnt_hide_a_right_one_in_the_same_function(make_app, github, source, here):
    bug = planted()
    wrong = bug | {"title": "Not this", "line": 900}
    app, _ = make_app([found(wrong, wrong | {"line": 1}, bug, bug), verdict("not_real"), verdict(claim=bug)], github)

    async def exercise():
        async with app:
            return await Hunt(app, source(), "one", here).run(None)

    claims = asyncio.run(exercise())["claims"]
    assert [claim["status"] for claim in claims] == ["invalid", "disproved", "proposed", "known"]


@pytest.mark.parametrize("match", [{"claim": 1, "known": "1"}, {"claim": 2, "known": "#1"}])
def test_a_match_that_names_nothing_real_isnt_taken_as_no_match(make_app, github, source, here, match):
    bug = planted()
    github.add_issue(REPOSITORY, title="The first page is missing", body="")
    app, _ = make_app([found(bug), verdict(claim=bug), {"matches": [match]}], github)

    async def exercise():
        async with app:
            return await Hunt(app, source(), "one", here).run(None), await proposals(app, REPOSITORY)

    report, raised = asyncio.run(exercise())
    assert report["claims"][0]["status"] == "not_asked" and not raised


def test_every_issue_is_read_however_many_there_are(github, source, monkeypatch):
    monkeypatch.setattr("cayu.connectors.github.client.DEFAULT_PAGE_SIZE", 1)
    for number in range(60):
        github.add_issue(REPOSITORY, title=f"Issue {number}", body="")
    assert len(asyncio.run(source().issues())) == 60


def test_the_next_hunt_continues_from_the_last_one_to_finish(make_app):
    app, _ = make_app([])
    store = app.task_store

    async def finish(result):
        task = await store.claim_task("worker", TaskQuery(type=HUNT))
        await store.complete_task(task.id, result, worker_id="worker", claim_generation=task.claim_generation)

    async def exercise():
        async with app:
            assert await last_result(app) is None
            soon = datetime.now(UTC) + timedelta(seconds=1)
            await store.create_task(TaskCreate(type=HUNT, task_id="scheduled", available_at=soon))
            await store.create_task(TaskCreate(type=HUNT, task_id="now"))
            await finish(new_report(SampleSource.repository, "now", False))
            await asyncio.sleep(1.1)
            await finish(new_report(SampleSource.repository, "scheduled", False))
            # What Cayu records for an occurrence that came due while the schedule was paused.
            await store.create_task(TaskCreate(type=HUNT, task_id="paused"))
            await finish({"series_paused": True})
            return await last_result(app)

    assert asyncio.run(exercise())["commit"] == "scheduled"


def test_hunting_now_does_a_hunt_that_was_already_due_instead_of_two(make_app):
    app, _ = make_app([NOTHING, NOTHING])

    async def exercise():
        async with app:
            await app.task_store.create_task(TaskCreate(type=HUNT, task_id="due"))
            first = await hunt_now(app)
            count = len(await app.task_store.list_tasks(TaskQuery(type=HUNT)))
            return first["folder"], count, (await hunt_now(app))["folder"]

    assert asyncio.run(exercise()) == ("api", 1, "billing")


def using(tokens, answer):
    """A scripted answer that reports what it used, which a budget needs to know."""

    usage = {"input_tokens": tokens, "output_tokens": 0, "total_tokens": tokens}
    submitted, _ = scripted_structured_output(answer)
    return [submitted, ModelStreamEvent.completed({"finish_reason": "tool_calls", "usage": usage})]


@pytest.fixture
def hunt_with_a_budget(make_app, github, source, here, monkeypatch):
    stores = {"session_store": InMemorySessionStore(), "task_store": InMemoryTaskStore()}
    monkeypatch.setenv("CAYU_MODEL", "gpt-6-astra")

    async def hunt(budget, turn, previous, replies):
        monkeypatch.setenv("BUG_HUNTER_MONTHLY_BUDGET_USD", budget)
        app, provider = make_app(replies, github, provider_name="openai", raw=True, **stores)
        async with app:
            report = await Hunt(app, source(), turn, here).run(previous)
            return report, (await latest(app, bug_id(REPOSITORY, planted())))[0], len(provider.requests)

    return lambda *arguments: asyncio.run(hunt(*arguments))


@pytest.mark.parametrize("budget", ["", "100"])
def test_with_a_real_model_and_a_budget_people_are_still_asked(hunt_with_a_budget, budget):
    bug = planted()
    report, proposal, _ = hunt_with_a_budget(budget, "0", None, [using(9, found(bug)), using(9, verdict(claim=bug))])
    assert report["claims"][0]["status"] == "proposed" and proposal.status == "pending_approval"


def test_a_spent_budget_says_so_and_what_couldnt_be_asked_is_asked_once_there_is_room(hunt_with_a_budget, monkeypatch):
    bug = planted()
    replies = [using(9, found(bug)), using(9, verdict(claim=bug))]
    with monkeypatch.context() as patch:
        # As if other work of the agent spent the rest of the month's budget just before the question.
        patch.setattr("cayu.CayuApp.propose_tool_call", _out_of_budget(CayuApp.propose_tool_call))
        first, proposal, _ = hunt_with_a_budget("100", "0", None, replies)
    [claim] = first["claims"]
    assert claim["status"] == "survived" and "Nobody could be asked" in claim["not_proposed"]
    assert proposal.never_asked and not proposal.stands and "api" not in first["waiting"]
    # The same budget on the same day would only be refused again, so nothing is tried or read.
    with monkeypatch.context() as patch:
        patch.setattr("cayu.CayuApp.propose_tool_call", None)
        again, same, _ = hunt_with_a_budget("100", "same", first | {"waiting": []}, [])
    assert same.session_id == proposal.session_id and again["folder"] is None and not again["not_asked_again"]
    # Two answers of nine tokens cost more than this.
    second, proposal, calls = hunt_with_a_budget("0.0000001", "1", first, [])
    assert "Budget reached" in second["problem"] and calls == 0 and proposal.never_asked
    third, proposal, _ = hunt_with_a_budget("1000", "2", second, [using(9, NOTHING)])
    assert proposal.status == "pending_approval" and third["problem"] is None


def _out_of_budget(propose):
    async def refused(app, *arguments, **options):
        spent = BudgetLimit.usd(Decimal("0.0000001"), scope="agent", key="bug-hunter", pricing=default_price_book())
        return await propose(app, *arguments, budget_limits=(spent,), **options)

    return refused


def test_a_match_can_only_name_what_that_session_was_shown(make_app, github, source, here):
    bug = planted()
    # Too much for one session. The first is shown the newest issues, whose text names #1.
    for number in range(1, 6):
        github.add_issue(REPOSITORY, title=f"Issue {number}", body="api/pages.py, see #1. " + "x" * 60_000)
    match = {"matches": [{"claim": 1, "known": "#1"}]}
    app, provider = make_app([found(bug), verdict(claim=bug), match, match], github)

    async def exercise():
        async with app:
            return await Hunt(app, source(), "one", here).run(None), await proposals(app, REPOSITORY)

    report, raised = asyncio.run(exercise())
    assert report["claims"][0]["status"] == "not_asked" and not raised
    assert len(provider.requests) == 3 and "Issue 1" not in str(provider.requests[2].messages)


def test_what_the_budget_stopped_is_tried_again_when_the_day_changes(monkeypatch):
    stopped = Proposal("bug-1", "unsettled", None, None, None, False, True, this_budget(), "one", {})
    assert not stopped.ask_again
    monkeypatch.setattr("operations.approvals.this_budget", lambda: "tomorrow None")
    assert stopped.ask_again


def test_a_question_an_older_version_asked_can_still_be_read(make_app):
    app, _ = make_app([])
    arguments = {"repository": REPOSITORY, "title": "One", "body": "Text", "bug": "bug-1"}
    arguments |= {"file": "api/pages.py", "function": "page", "file_version": "0"}

    async def exercise():
        async with app:
            metadata = {"hunt": "one", "asked": arguments}
            await app.propose_tool_call(
                "bug-hunter", "open_bug_issue", arguments, session_id="bug-1", metadata=metadata
            )
            return (await proposals(app, REPOSITORY))["bug-1"]

    proposal = asyncio.run(exercise())
    assert proposal.budget is None and proposal.stands
    # If the budget had stopped it, on a day nobody noted, it would be tried once more.
    assert replace(proposal, status="unsettled", never_asked=True).ask_again
