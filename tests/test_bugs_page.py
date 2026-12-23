"""What the Bugs page reads and does (integrations/http/hunts.py)."""

import asyncio
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from cayu.approvals import ToolApprovalDecision
from cayu.connectors.github.testing import FakeGitHub
from cayu.server import AuthenticatedAccess, OpenAccess, ServerConfig, create_server
from cayu.server.auth import AuthContext
from cayu.tasks import TaskCreate, TaskQuery, TaskStatus
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from domain import code
from domain.hunts import new_report
from integrations.http import build_router
from integrations.http.hunts import SHOWN
from operations.approvals import followed, propose
from operations.hunt import Hunt
from operations.tasks import HUNT, ensure_schedule, last_result, new_hunt
from operations.workers import hunt_handler, hunt_now
from planted import bug as planted
from sample.source import SampleSource
from test_agent import NOTHING

pytestmark = pytest.mark.usefixtures("project")


def client_of(app, role="admin"):
    async def auth(request: Request) -> AuthContext:
        return AuthContext(subject="ada", claims={"role": role})

    server = FastAPI()
    server.include_router(build_router(app, development=False, auth=auth))
    return TestClient(server)


def test_the_page_shows_the_example_apart_from_the_hunt(make_app):
    app, _ = make_app([])
    with client_of(app) as client:
        assert client.get("/app/hunts").json() == {
            "hunts": [], "older": None, "hunting": False, "sample": True, "waiting": 0, "last": None, "problem": None,
        }  # fmt: skip
        client.portal.call(hunt_now, app)
        [hunt] = client.get("/app/hunts").json()["hunts"]
    assert hunt["sample"] and hunt["claims"] == [] and hunt["problem"]
    assert "No model wrote it" in hunt["example"]["how"] and "looked_at" not in hunt


def test_the_page_tells_no_source_files_from_nothing_changed(make_app, monkeypatch):
    app, _ = make_app([NOTHING] * 4)
    with_python = code.SOURCE_SUFFIXES
    monkeypatch.setattr(code, "SOURCE_SUFFIXES", frozenset({".zig"}))
    with client_of(app) as client:
        client.portal.call(hunt_now, app)
        [hunt] = client.get("/app/hunts").json()["hunts"]
        assert hunt["folder"] is None and hunt["no_source"]
        monkeypatch.setattr(code, "SOURCE_SUFFIXES", with_python)
        for _ in range(5):
            client.portal.call(hunt_now, app)
        latest = client.get("/app/hunts").json()["hunts"][0]
    assert latest["folder"] is None and not latest["no_source"]


def test_hunting_now_queues_one_hunt_and_shows_it_until_it_ends(make_app):
    app, _ = make_app([])
    with client_of(app) as client:
        soon = datetime.now(UTC) + timedelta(seconds=1)
        later = TaskCreate(type=HUNT, task_id="scheduled", available_at=soon)
        # The next scheduled hunt, which waits in the queue all day, isn't one being done now.
        client.portal.call(app.task_store.create_task, later)
        assert not client.get("/app/hunts").json()["hunting"]
        time.sleep(1.1)  # Now it is due, and the worker does it next, so a second one isn't queued.
        assert client.get("/app/hunts").json()["hunting"]
        assert client.post("/app/hunts/start").json() == {"task_id": "scheduled"}
        client.portal.call(app.task_store.claim_task, "worker", TaskQuery(type=HUNT))
        assert client.get("/app/hunts").json()["hunting"]  # Claimed, not running yet.
        assert client.post("/app/hunts/start").json() == {"task_id": "scheduled"}
    app, _ = make_app([])
    with client_of(app) as client:
        first = client.post("/app/hunts/start").json()
        assert first == client.post("/app/hunts/start").json() and client.get("/app/hunts").json()["hunting"]


def test_the_page_says_so_only_while_it_shows_made_up_code(make_app, monkeypatch):
    monkeypatch.setenv("BUG_HUNTER_REPOSITORY", "example/shop")
    app, _ = make_app([])
    with client_of(app) as client:
        assert client.get("/app/hunts").json()["sample"] is False


def test_someone_who_may_only_look_cant_start_a_hunt(make_app):
    app, _ = make_app([])
    with client_of(app, "member") as client:
        assert client.get("/app/hunts").status_code == 200
        assert client.post("/app/hunts/start").status_code == 403


class Proposing(SampleSource):
    """The sample, as if it were a repository that takes issues."""

    async def takes_issues(self):
        return None


@pytest.mark.parametrize("decision", [ToolApprovalDecision.APPROVE, ToolApprovalDecision.DENY])
def test_a_claim_shows_the_answer_given_since(make_app, here, answer, decision):
    bug = planted()
    verdict = {"verdict": "real", "reason": "Yes.", "path": bug["path"], "reproduction": bug["reproduction"]}
    github = FakeGitHub()
    github.add_repository(SampleSource.repository)
    app, _ = make_app([{"claims": [bug], "read": "All."}, verdict], github)

    async def hunt():
        task = await app.task_store.create_task(TaskCreate(type=HUNT))
        claimed = await app.task_store.claim_task("worker", TaskQuery(type=HUNT))
        report = await Hunt(app, Proposing(), task.id, here).run(None)
        await app.task_store.complete_task(
            task.id, report, worker_id="worker", claim_generation=claimed.claim_generation
        )

    with client_of(app) as client:
        client.portal.call(hunt)
        [claim] = client.get("/app/hunts").json()["hunts"][0]["claims"]
        assert claim["answer"]["status"] == "pending_approval" and claim["answer"]["refusal"] is None
        assert client.get("/app/hunts").json()["waiting"] == 1
        client.portal.call(answer, app, claim["session_id"], decision)
        page = client.get("/app/hunts").json()
        [claim] = page["hunts"][0]["claims"]
    approved = decision is ToolApprovalDecision.APPROVE
    assert claim["answer"]["status"] == ("completed" if approved else "denied")
    assert bool(claim["answer"]["issue"]) is approved
    assert page["waiting"] == 0


def test_a_question_that_was_let_go_says_why(make_app, here):
    bug = planted()
    verdict = {"verdict": "real", "reason": "Yes.", "path": bug["path"], "reproduction": bug["reproduction"]}
    github = FakeGitHub()
    github.add_repository(SampleSource.repository)
    app, _ = make_app([{"claims": [bug], "read": "All."}, verdict], github)
    reports = []

    async def finish(changes):
        task = await app.task_store.create_task(TaskCreate(type=HUNT))
        claimed = await app.task_store.claim_task("worker", TaskQuery(type=HUNT))
        if not reports:
            reports.append(await Hunt(app, Proposing(), "one", here).run(None))
        result = changes if "series_paused" in changes else reports[0] | changes
        await app.task_store.complete_task(
            task.id, result, worker_id="worker", claim_generation=claimed.claim_generation
        )

    async def close(session_id):
        await app.close_session(session_id, reason="By mistake.")

    def answers():
        hunts = client.get("/app/hunts").json()["hunts"]
        assert all("let_go" not in hunt for hunt in hunts)
        return [(hunt["claims"][0]["answer"]["status"], hunt["claims"][0]["answer"]["reason"]) for hunt in hunts]

    with client_of(app) as client:
        client.portal.call(finish, {})
        session_id = reports[0]["claims"][0]["session_id"]
        client.portal.call(close, session_id)
        assert answers() == [("closed", "By mistake.")]
        client.portal.call(finish, {"let_go": {session_id: "The same bug as #1."}})
        client.portal.call(finish, {"series_paused": True})  # No hunt, so not on the page.
        assert answers() == [("let_go", "The same bug as #1.")] * 2


def test_two_people_asking_at_once_get_one_hunt(make_app, monkeypatch):
    app, _ = make_app([])
    create, together = app.create_task, []

    async def slow(task):
        together.append(task.task_id)
        while len(together) < 2:
            await asyncio.sleep(0.01)
        return await create(task)

    with client_of(app) as client:
        client.portal.call(hunt_now, app)
        monkeypatch.setattr(app, "create_task", slow)
        with ThreadPoolExecutor() as pool:
            answers = list(pool.map(lambda _: client.post("/app/hunts/start"), range(2)))
        assert [answer.status_code for answer in answers] == [200, 200] and len(together) == 2
        assert answers[0].json() == answers[1].json()
        # Once it ended, the next one is a new hunt.
        client.portal.call(hunt_now, app)
        assert client.post("/app/hunts/start").json() != answers[0].json()


def test_a_question_still_counts_after_many_quiet_hunts_and_keeps_its_own_answer(make_app, here, answer):
    bug = planted()
    verdict = {"verdict": "real", "reason": "Yes.", "path": bug["path"], "reproduction": bug["reproduction"]}
    github = FakeGitHub()
    github.add_repository(SampleSource.repository)
    app, _ = make_app([{"claims": [bug], "read": "All."}, verdict], github)

    async def finish(report):
        task = await app.task_store.create_task(TaskCreate(type=HUNT))
        claimed = await app.task_store.claim_task("worker", TaskQuery(type=HUNT))
        await app.task_store.complete_task(
            task.id, report, worker_id="worker", claim_generation=claimed.claim_generation
        )

    async def exercise():
        report = await Hunt(app, Proposing(), "one", here).run(None)
        await finish(report)
        [claim] = report["claims"]
        await app.close_session(claim["session_id"], reason="By mistake.")
        # Another bug in the same function, found later.
        asked = (await followed(app, claim["bug"], claim["session_id"]))[0].arguments
        other = await propose(app, asked | {"title": "Another bug in it"}, "two")
        await finish(report | {"claims": [claim | {"session_id": other.session_id}]})
        return other.session_id

    with client_of(app) as client:
        other = client.portal.call(exercise)
        newer, older = [hunt["claims"][0]["answer"] for hunt in client.get("/app/hunts").json()["hunts"]]
        assert newer["status"] == "pending_approval"
        assert older["status"] == "let_go" and "later hunt" in older["reason"]
        for _ in range(SHOWN):
            client.portal.call(finish, client.portal.call(last_result, app) | {"claims": [], "folder": None})
        assert client.get("/app/hunts").json()["waiting"] == 1
        client.portal.call(answer, app, other, ToolApprovalDecision.APPROVE)
        assert client.get("/app/hunts").json()["waiting"] == 0
        assert len(github.repository(SampleSource.repository).issues) == 1


def test_an_occurrence_due_while_the_schedule_is_paused_isnt_a_hunt(make_app, monkeypatch):
    monkeypatch.setattr("configuration.bug_hunter.SCHEDULE", "* * * * *")
    app, _ = make_app([])

    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(minutes=2)

    with client_of(app) as client:
        client.portal.call(ensure_schedule, app)
        assert not client.get("/app/hunts").json()["hunting"]
        monkeypatch.setattr("integrations.http.hunts.datetime", Later)
        assert client.get("/app/hunts").json()["hunting"]
        client.portal.call(app.task_store.set_task_series_paused, HUNT, True)
        assert not client.get("/app/hunts").json()["hunting"]


def test_asking_again_after_a_lost_answer_starts_no_second_hunt(make_app):
    app, _ = make_app([])
    with client_of(app) as client:
        before = client.get("/app/hunts").json()["last"]
        assert client.post("/app/hunts/start", json={"after": before}).status_code == 200
        client.portal.call(hunt_now, app)  # It ran, but the person never heard that it was queued.
        again = client.post("/app/hunts/start", json={"after": before})
        assert again.status_code == 409 and "A hunt ended" in again.json()["detail"]
        page = client.get("/app/hunts").json()
        assert not page["hunting"] and len(page["hunts"]) == 1
        assert client.post("/app/hunts/start", json={"after": page["last"]}).status_code == 200


def test_quiet_hunts_push_nothing_off_the_page_and_older_ones_can_be_read(make_app):
    app, _ = make_app([])

    async def finish(report):
        task = await app.task_store.create_task(TaskCreate(type=HUNT))
        claimed = await app.task_store.claim_task("worker", TaskQuery(type=HUNT))
        await app.task_store.complete_task(
            task.id, report, worker_id="worker", claim_generation=claimed.claim_generation
        )

    with client_of(app) as client:
        client.portal.call(hunt_now, app)
        report = client.portal.call(last_result, app)
        for number in range(SHOWN + 5):
            client.portal.call(finish, report | {"commit": f"looked-{number}"})
            client.portal.call(finish, report | {"commit": f"quiet-{number}", "folder": None})
        page = client.get("/app/hunts").json()
        older = client.get("/app/hunts", params={"skip": page["older"]}).json()
    names = [hunt["commit"] for hunt in page["hunts"]]
    assert names == ["quiet-24"] + [f"looked-{n}" for n in range(24, 5, -1)]
    assert [hunt["commit"] for hunt in older["hunts"]] == [f"looked-{n}" for n in range(5, -1, -1)] + [report["commit"]]
    assert older["older"] is None


def test_an_overdue_hunt_is_found_however_many_have_ended_since(make_app):
    app, _ = make_app([])

    async def fill():
        # Queued long ago, and due since a moment ago.
        due = datetime.now(UTC) + timedelta(seconds=1)
        await app.task_store.create_task(TaskCreate(type=HUNT, task_id="scheduled", available_at=due))
        for number in range(TaskQuery().limit + 1):
            await app.task_store.create_task(TaskCreate(type=HUNT, task_id=f"done-{number}"))
            await skip_one(app)
        await asyncio.sleep(1.1)

    with client_of(app) as client:
        client.portal.call(fill)
        assert client.get("/app/hunts").json()["hunting"]
        assert client.post("/app/hunts/start").json() == {"task_id": "scheduled"}


async def skip_one(app):
    """End the next hunt in the queue the way Cayu does while the schedule is paused."""

    task = await app.task_store.claim_task("worker", TaskQuery(type=HUNT))
    await app.task_store.complete_task(
        task.id, {"series_paused": True}, worker_id="worker", claim_generation=task.claim_generation
    )


def test_skipped_occurrences_hide_neither_the_last_hunt_nor_its_failure(make_app):
    app, _ = make_app([])

    async def fail_and_skip():
        await app.task_store.create_task(TaskCreate(type=HUNT))
        task = await app.task_store.claim_task("worker", TaskQuery(type=HUNT))
        await app.task_store.fail_task(
            task.id, {"message": "GitHub said no."}, worker_id="worker", claim_generation=task.claim_generation
        )
        for _ in range(TaskQuery().limit):
            await app.task_store.create_task(TaskCreate(type=HUNT))
            await skip_one(app)

    with client_of(app) as client:
        client.portal.call(hunt_now, app)
        client.portal.call(fail_and_skip)
        page = client.get("/app/hunts").json()
    assert page["problem"] == "The last hunt failed: GitHub said no."
    assert [hunt["folder"] for hunt in page["hunts"]] == ["api"] and page["older"] == TaskQuery().limit


def test_a_question_counts_before_its_hunt_has_ended(make_app, here):
    bug = planted()
    verdict = {"verdict": "real", "reason": "Yes.", "path": bug["path"], "reproduction": bug["reproduction"]}
    github = FakeGitHub()
    github.add_repository(SampleSource.repository)
    app, _ = make_app([{"claims": [bug], "read": "All."}, verdict], github)
    with client_of(app) as client:
        client.portal.call(Hunt(app, Proposing(), "one", here).run, None)  # Its task never completed.
        assert client.get("/app/hunts").json()["waiting"] == 1


@pytest.mark.parametrize("signed_in", [True, False])
def test_a_person_reads_and_approves_a_question_through_the_server_once_signed_in(make_app, here, signed_in):
    """What the Inbox does. `cayu serve --dev` signs nobody in, so nothing can be approved there."""

    bug = planted()
    verdict = {"verdict": "real", "reason": "Yes.", "path": bug["path"], "reproduction": bug["reproduction"]}
    github = FakeGitHub()
    github.add_repository(SampleSource.repository)
    app, _ = make_app([{"claims": [bug], "read": "All."}, verdict], github)

    async def auth(request: Request) -> AuthContext:
        return AuthContext(subject="ada", claims={"role": "admin"})

    access = AuthenticatedAccess(dependency=auth) if signed_in else OpenAccess(trusted_local_development=True)
    with TestClient(create_server(app, config=ServerConfig(access=access)), base_url="http://127.0.0.1") as client:
        [claim] = client.portal.call(Hunt(app, Proposing(), "one", here).run, None)["claims"]
        review = client.get(f"/api/sessions/{claim['session_id']}/human-review", params={"purpose": "approvals"})
        if not signed_in:
            assert review.status_code == 403
            return
        assert bug["title"] in str(review.json()["fields"])
        waiting = client.portal.call(app.read_tool_call_proposal, claim["session_id"])
        names = ("session_id", "approval_id", "tool_round_id", "tool_call_id")
        decision = {name: getattr(waiting, name) for name in names}
        decision |= {"decision": "approve", "review_reference": review.json()["reference"]}
        assert client.post("/api/tool-approvals/resolve", json=decision).status_code == 200
        assert client.portal.call(followed, app, claim["bug"], claim["session_id"])[0].status == "completed"
    assert len(github.repository(SampleSource.repository).issues) == 1


@pytest.mark.parametrize(
    "change",
    [
        lambda saved: saved.pop("left_out"),
        lambda saved: saved.update(waiting=3),
        lambda saved: saved["claims"][0].pop("expected"),
        lambda saved: saved["looked_at"]["api"].pop("turn"),
    ],
)
def test_a_hunt_saved_in_an_older_shape_counts_as_none_and_the_page_says_so(make_app, here, change):
    bug = planted()
    app, _ = make_app([{"claims": [bug], "read": "All."}, {"verdict": "not_real", "reason": "No.", "path": [], "reproduction": ""}])

    async def save(report):
        task = await app.task_store.create_task(TaskCreate(type=HUNT))
        claimed = await app.task_store.claim_task("worker", TaskQuery(type=HUNT))
        await app.task_store.complete_task(
            task.id, report, worker_id="worker", claim_generation=claimed.claim_generation
        )

    with client_of(app) as client:
        report = client.portal.call(Hunt(app, SampleSource(), "one", here).run, None)
        change(report)
        client.portal.call(save, report)
        page = client.get("/app/hunts").json()
        assert page["hunts"] == [] and "earlier version" in page["problem"]
        assert client.portal.call(last_result, app) is None
        # "Hunt now" still starts one, and the page is well again after it.
        assert client.post("/app/hunts/start", json={"after": page["last"]}).status_code == 200
        assert client.get("/app/hunts").json()["hunting"]
        client.portal.call(hunt_now, app)
        page = client.get("/app/hunts").json()
    assert len(page["hunts"]) == 1 and page["problem"] is None


def test_what_was_queued_on_made_up_code_isnt_the_first_real_hunt(make_app, monkeypatch):
    app, _ = make_app([])
    with client_of(app) as client:
        client.portal.call(ensure_schedule, app)
        scheduled = client.portal.call(app.task_store.load_task_series, HUNT)
        queued = client.post("/app/hunts/start").json()["task_id"]
        monkeypatch.setenv("BUG_HUNTER_REPOSITORY", "example/app")
        assert not client.get("/app/hunts").json()["hunting"]
        handler = hunt_handler()
        task = client.portal.call(app.task_store.claim_task, "worker", TaskQuery(type=HUNT))
        assert task.id == queued
        client.portal.call(handler, app, task, "worker")  # It would fail here: GitHub isn't connected.
        page = client.get("/app/hunts").json()
        assert page["hunts"] == [] and page["problem"] is None
        client.portal.call(ensure_schedule, app)
        moved = client.portal.call(app.task_store.load_task_series, HUNT)
        assert moved.revision > scheduled.revision
        new = client.post("/app/hunts/start").json()["task_id"]
        assert new != queued and client.get("/app/hunts").json()["hunting"]


def test_hunts_in_another_repository_arent_shown_and_are_there_again_when_it_is(make_app, monkeypatch):
    app, _ = make_app([{"claims": [], "read": "All."}])

    async def fail():
        with pytest.raises(SystemExit):
            await hunt_now(app)

    with client_of(app) as client:
        client.portal.call(hunt_now, app)
        assert [hunt["folder"] for hunt in client.get("/app/hunts").json()["hunts"]] == ["api"]
        monkeypatch.setenv("BUG_HUNTER_REPOSITORY", "example/app")
        page = client.get("/app/hunts").json()
        assert page["hunts"] == [] and page["problem"] is None
        client.portal.call(fail)  # GitHub isn't connected.
        assert "GitHub isn't connected" in client.get("/app/hunts").json()["problem"]
        monkeypatch.delenv("BUG_HUNTER_REPOSITORY")
        page = client.get("/app/hunts").json()
        # The real repository's trouble isn't the sample's, and the next hunt continues where it was.
        assert len(page["hunts"]) == 1 and page["problem"] is None
        assert "api" not in client.portal.call(last_result, app)["waiting"]


async def end_one(app, repository, how):
    """A hunt in this repository that ended like this."""

    report = new_report(repository, "c1", False) | {"folder": "api"}
    results = {
        "succeeded": report,
        "unreadable": {key: value for key, value in report.items() if key != "waiting"},
        "unreadable and unnamed": {"folder": "api"},
    }
    store = app.task_store
    # Queued with `cayu task create`, a hunt names no repository, so only its result does.
    named = "repository" in results.get(how, {})
    await store.create_task(TaskCreate(type=HUNT) if named else new_hunt())
    task = await store.claim_task("worker", TaskQuery(type=HUNT))
    held = {"worker_id": "worker", "claim_generation": task.claim_generation}
    if how == "failed":
        await store.fail_task(task.id, {"message": f"{repository} said no."}, **held)
    else:
        await store.complete_task(task.id, results[how], **held)


ENDED = ["none", "succeeded", "failed", "unreadable", "unreadable and unnamed"]


@pytest.mark.parametrize("now", ["example/a", "example/b"])
@pytest.mark.parametrize("newer_in_b", ENDED)
@pytest.mark.parametrize("last_in_a", [*ENDED, "for another repository", "queued"])
def test_the_page_tells_only_of_the_repository_that_is_set(make_app, monkeypatch, last_in_a, newer_in_b, now):
    app, _ = make_app([])

    def set_to(repository):
        monkeypatch.setenv("BUG_HUNTER_REPOSITORY", repository)

    with client_of(app) as client:

        def start():
            return client.post("/app/hunts/start", json={"after": client.get("/app/hunts").json()["last"]}).json()["task_id"]

        if last_in_a == "for another repository":
            for _ in range(2):  # Asked for in A, and B was set when its turn came. The second time is no different.
                set_to("example/a")
                start()
                set_to("example/b")
                task = client.portal.call(app.task_store.claim_task, "worker", TaskQuery(type=HUNT))
                client.portal.call(hunt_handler(), app, task, "worker")
        elif last_in_a not in ("none", "queued"):
            set_to("example/a")
            client.portal.call(end_one, app, "example/a", last_in_a)
        if newer_in_b != "none":
            set_to("example/b")
            client.portal.call(end_one, app, "example/b", newer_in_b)
        queued = None
        if last_in_a == "queued":
            set_to("example/a")
            queued = start()

        set_to(now)
        how = last_in_a if now == "example/a" else newer_in_b
        page = client.get("/app/hunts").json()
        assert [hunt["repository"] for hunt in page["hunts"]] == ([now] if how == "succeeded" else [])
        if how == "failed":
            assert page["problem"] == f"The last hunt failed: {now} said no."
        elif how.startswith("unreadable"):
            assert "earlier version" in page["problem"]
        else:
            assert page["problem"] is None
        assert page["hunting"] is (how == "queued")

        started = start()
        assert (started == queued) is (how == "queued")
        task = client.portal.call(app.task_store.load_task, started)
        assert task.status is TaskStatus.PENDING and task.metadata["repository"] == now
        assert client.get("/app/hunts").json()["hunting"] and start() == started  # And never two.


def test_a_paused_occurrence_doesnt_keep_hunt_now_from_starting_one(make_app):
    app, _ = make_app([])

    async def occurrence():
        await app.task_store.create_task(new_hunt())
        await skip_one(app)

    with client_of(app) as client:
        for _ in range(2):
            client.portal.call(occurrence)
            started = client.post("/app/hunts/start").json()["task_id"]
            assert client.portal.call(app.task_store.load_task, started).status is TaskStatus.PENDING
            client.portal.call(skip_one, app)  # Even if it is the one that ended without a hunt.
